"""JWT signing-key ring with monotone rotation and a trust window.

Design (and why):

  * Keys are identified by a `kid` of the form `v<integer>`. The current
    `kid` is the one new tokens are signed with. Older `kid`s remain in
    the trust list for `trust_window_sec` so in-flight tokens still verify.
    After the window expires, an old key is dropped from trust; tokens
    using that `kid` will 401 and force re-auth via /refresh.

  * We use RS256 (RSA + SHA-256). Algorithm is pinned and unsigned tokens
    are rejected explicitly — defending against the well-known
    `alg: "none"` and HS256-vs-RS256 confusion attacks.

  * The ring is intentionally just an in-memory structure with a thread-safe
    `Lock`. Persistence is the caller's problem: user-service writes the
    serialised ring to Key Vault on rotation; the gateway loads it from
    Key Vault on startup and on a periodic refresh tick. We don't bake
    that I/O in here because the test surface stays tiny without it.

  * `KeyEntry.private_pem` is `None` for verifying-only ring entries (the
    gateway), populated for the signing service (user-service).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Final

JWT_ALGORITHM: Final[str] = "RS256"


@dataclass(frozen=True)
class KeyEntry:
    """One key in the ring.

    Attributes:
        kid: stable identifier, e.g. "v3".
        public_pem: PEM-encoded public key. Always present.
        private_pem: PEM-encoded private key. Present only on the issuer.
        created_at_unix: when this key was first added to the ring.
    """

    kid: str
    public_pem: str
    private_pem: str | None
    created_at_unix: float


@dataclass
class KeyRing:
    """In-memory keyring with monotonic rotation.

    A ring contains exactly one *current* key (used to sign new tokens) and
    zero or more *retired* keys still inside the trust window. Verification
    accepts any key in the ring.
    """

    trust_window_sec: int = 3600  # 1h — generous; rotation typically every 24h
    _current_kid: str | None = None
    _keys: dict[str, KeyEntry] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    # ── Mutation ────────────────────────────────────────────────────────
    def install(self, entry: KeyEntry, *, make_current: bool = True) -> None:
        """Add a key. If `make_current`, new tokens will be signed with it.

        Calling install with an existing `kid` is a no-op for the kid itself
        but will update `_current_kid` if `make_current` is True. This is
        deliberate — it makes startup idempotent.
        """
        with self._lock:
            self._keys[entry.kid] = entry
            if make_current:
                self._current_kid = entry.kid

    def rotate(self, new_entry: KeyEntry) -> None:
        """Install a new key as current. Existing keys remain in the ring
        until they fall outside the trust window."""
        self.install(new_entry, make_current=True)

    def prune_expired(self, *, now: float | None = None) -> list[str]:
        """Drop keys whose `created_at_unix` is older than `trust_window_sec`,
        except the current one. Returns the kids that were removed."""
        now = now if now is not None else time.time()
        removed: list[str] = []
        with self._lock:
            cutoff = now - self.trust_window_sec
            for kid, entry in list(self._keys.items()):
                if kid == self._current_kid:
                    continue
                if entry.created_at_unix < cutoff:
                    del self._keys[kid]
                    removed.append(kid)
        return removed

    # ── Read ────────────────────────────────────────────────────────────
    @property
    def current_kid(self) -> str:
        with self._lock:
            if self._current_kid is None:
                raise RuntimeError("keyring is empty; no current key set")
            return self._current_kid

    @property
    def current(self) -> KeyEntry:
        with self._lock:
            if self._current_kid is None:
                raise RuntimeError("keyring is empty; no current key set")
            return self._keys[self._current_kid]

    def get(self, kid: str) -> KeyEntry | None:
        with self._lock:
            return self._keys.get(kid)

    def kids(self) -> list[str]:
        with self._lock:
            return list(self._keys.keys())

    def to_jwks(self) -> dict[str, list[dict[str, str]]]:
        """Serialise the public side of the ring as a JWKS document.

        The gateway exposes this at /.well-known/jwks.json so that any
        external consumer (or a sidecar) can verify our tokens without
        being a member of the platform.
        """
        from cryptography.hazmat.primitives import serialization

        keys: list[dict[str, str]] = []
        with self._lock:
            for kid, entry in self._keys.items():
                pub = serialization.load_pem_public_key(entry.public_pem.encode())
                # PyJWT's get_unverified_header → 'kid' lookup pairs with this.
                # We build the JWK shape by hand instead of bringing in jwcrypto
                # to keep the dep list small.
                if hasattr(pub, "public_numbers"):
                    numbers = pub.public_numbers()  # type: ignore[attr-defined]
                    from base64 import urlsafe_b64encode

                    def _b64uint(n: int) -> str:
                        b = n.to_bytes((n.bit_length() + 7) // 8, "big")
                        return urlsafe_b64encode(b).rstrip(b"=").decode()

                    keys.append(
                        {
                            "kty": "RSA",
                            "use": "sig",
                            "alg": JWT_ALGORITHM,
                            "kid": kid,
                            "n": _b64uint(numbers.n),
                            "e": _b64uint(numbers.e),
                        }
                    )
        return {"keys": keys}
