"""Runtime configuration for user-service.

All values are read from environment variables (with `USR_` prefix) or a
local `.env` file. The defaults are dev-friendly so `docker compose up`
works without secrets management.

Production overrides come from K8s Secrets sourced from Azure Key Vault
(see `infra/helm/user-service/values.yaml`).
"""
from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="USR_", env_file=".env", extra="ignore")

    # ── Service identity ────────────────────────────────────────────────
    service_name: str = "user-service"
    bind_host: str = "0.0.0.0"
    bind_port: int = 8001

    # ── Storage ─────────────────────────────────────────────────────────
    # Set to a real DSN in production; the empty default tells the app to
    # use the in-memory repo (suitable for tests and local dev demos).
    postgres_dsn: str = ""

    # ── Token / keyring ─────────────────────────────────────────────────
    access_token_ttl_sec: int = 900           # 15 min
    refresh_token_ttl_sec: int = 60 * 60 * 24 * 30  # 30 days
    keyring_trust_window_sec: int = 3600

    # If empty, user-service generates a fresh in-memory keyring on startup
    # (useful for local dev). In production this points at Azure Key Vault.
    keyring_keyvault_uri: str = ""

    # ── Mesh signing ────────────────────────────────────────────────────
    # Shared HMAC secret for inter-service identity headers.
    # *Test/dev value only; production rotates this via Key Vault.*
    mesh_secret_b64: str = "ZGV2LW1lc2gtc2VjcmV0LTMyLWJ5dGVzLXBseg=="  # dev-mesh-secret-32-bytes-plz

    # ── CORS ────────────────────────────────────────────────────────────
    allowed_origins: list[str] = Field(default_factory=lambda: ["http://localhost:8000"])

    # ── Environment ─────────────────────────────────────────────────────
    environment: str = "development"


def load() -> Settings:
    return Settings()
