"""Gateway runtime configuration.

`upstreams` is intentionally a typed list rather than a dict-of-dicts so
the routing table is auditable at a glance — one line per upstream,
explicit prefix → host:port mapping.
"""
from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class UpstreamConfig(BaseModel):
    name: str           # e.g. "user-service" — used as the breaker / bulkhead key
    prefix: str         # e.g. "/auth", "/users" — the gateway routes this prefix here
    target: str         # e.g. "http://user-service:8001"
    requires_auth: bool = True   # routes that bypass auth (jwks, health) set this False
    bulkhead: int = 32
    breaker_threshold: int = 5
    breaker_reset_sec: float = 30.0
    timeout_sec: float = 5.0


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="GW_", env_file=".env", extra="ignore")

    service_name: str = "api-gateway"
    bind_host: str = "0.0.0.0"
    bind_port: int = 8000
    environment: str = "development"

    # ── Auth ────────────────────────────────────────────────────────────
    jwks_url: str = "http://user-service:8001/.well-known/jwks.json"
    jwks_refresh_sec: int = 60
    # Path prefixes that skip auth entirely. Each entry matches `path.startswith(prefix)`.
    public_prefixes: list[str] = Field(
        default_factory=lambda: [
            "/health/",
            "/metrics",
            "/.well-known/",
            "/auth/login",
            "/auth/refresh",
            "/auth/rotate-keys",  # demo-only; production locks this behind a scope
            "/users",  # POST /users (registration) is the bootstrap path
            "/chaos/",
            "/snapshot",
            "/stream",
            "/explainers",
        ]
    )

    # ── Mesh signing ────────────────────────────────────────────────────
    mesh_secret_b64: str = "ZGV2LW1lc2gtc2VjcmV0LTMyLWJ5dGVzLXBseg=="

    # ── Rate limit ──────────────────────────────────────────────────────
    redis_url: str = "redis://redis:6379/0"
    rate_limit_per_minute: int = 600
    rate_limit_window_sec: float = 60.0
    body_size_limit_bytes: int = 1_048_576  # 1 MiB

    # ── Upstream routing table ──────────────────────────────────────────
    # Order matters: more specific prefixes must come first.
    upstreams: list[UpstreamConfig] = Field(
        default_factory=lambda: [
            UpstreamConfig(name="user-service", prefix="/auth", target="http://user-service:8001",
                           requires_auth=False),
            UpstreamConfig(name="user-service", prefix="/users", target="http://user-service:8001",
                           requires_auth=False),
            UpstreamConfig(name="user-service", prefix="/.well-known", target="http://user-service:8001",
                           requires_auth=False),
            UpstreamConfig(name="task-service", prefix="/tasks", target="http://task-service:8002"),
            UpstreamConfig(name="task-service", prefix="/projects", target="http://task-service:8002"),
            UpstreamConfig(name="notification-service", prefix="/notifications",
                           target="http://notification-service:8003"),
            UpstreamConfig(name="chaos-controller", prefix="/chaos", target="http://chaos-controller:8090",
                           requires_auth=False),
            UpstreamConfig(name="chaos-controller", prefix="/snapshot", target="http://chaos-controller:8090",
                           requires_auth=False),
            UpstreamConfig(name="chaos-controller", prefix="/stream", target="http://chaos-controller:8090",
                           requires_auth=False, timeout_sec=300.0),
            UpstreamConfig(name="chaos-controller", prefix="/explainers", target="http://chaos-controller:8090",
                           requires_auth=False),
        ]
    )


@dataclass
class UpstreamPick:
    config: UpstreamConfig

    def is_public(self) -> bool:
        return not self.config.requires_auth


def pick_upstream(settings: Settings, path: str) -> UpstreamPick | None:
    """Linear scan through the routing table. The table is small (~10 entries)
    and changes only on deploy, so a trie or radix structure would be
    over-engineered."""
    for upstream in settings.upstreams:
        if path.startswith(upstream.prefix):
            return UpstreamPick(config=upstream)
    return None


def is_public_path(settings: Settings, path: str) -> bool:
    return any(path.startswith(p) for p in settings.public_prefixes)
