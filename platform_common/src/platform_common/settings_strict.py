"""Strict-mode settings validator.

In `environment=production`, certain insecure defaults are unacceptable:
the literal "dev-mesh-secret" baked into every service's Settings, an
empty Postgres DSN that silently falls back to in-memory storage, etc.

This module exposes one helper, `enforce_production_invariants`, which
each service calls during startup. It either passes silently or raises
`InsecureProductionConfig`, which the lifespan should treat as fatal —
better to fail loudly at boot than to ship with a known-weak default.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

# Known dev-only default values that must NEVER appear in production.
KNOWN_INSECURE = {
    "mesh_secret_b64": {"ZGV2LW1lc2gtc2VjcmV0LTMyLWJ5dGVzLXBseg=="},
}


class InsecureProductionConfig(Exception):
    """Service refused to start because a dev-only default leaked into prod."""


@dataclass(frozen=True)
class Invariant:
    """A single check on a settings object."""

    name: str
    why: str  # human-readable reason for the check, surfaced in the error
    check: object  # callable(settings) -> bool; True means OK


def enforce_production_invariants(
    settings,  # type: ignore[no-untyped-def]
    *,
    extras: Iterable[Invariant] = (),
) -> None:
    """Raise `InsecureProductionConfig` if any production invariant fails."""
    env = getattr(settings, "environment", "development")
    if env != "production":
        return

    failures: list[str] = []

    for attr, bad_values in KNOWN_INSECURE.items():
        if hasattr(settings, attr) and getattr(settings, attr) in bad_values:
            failures.append(
                f"{attr}: appears to be the dev-only default value; "
                f"rotate via Key Vault before deploying"
            )

    for inv in extras:
        try:
            ok = inv.check(settings)  # type: ignore[operator]
        except Exception as e:  # noqa: BLE001
            failures.append(f"{inv.name}: invariant raised {e!r}")
            continue
        if not ok:
            failures.append(f"{inv.name}: {inv.why}")

    if failures:
        raise InsecureProductionConfig(
            "production-mode startup refused — fix the following before "
            "redeploying:\n  - " + "\n  - ".join(failures)
        )
