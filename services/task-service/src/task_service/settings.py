"""task-service runtime configuration."""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TSK_", env_file=".env", extra="ignore")

    service_name: str = "task-service"
    bind_host: str = "0.0.0.0"
    bind_port: int = 8002

    postgres_dsn: str = ""

    # Mesh shared secret — same value the gateway signs with. In production
    # both come from the same Key Vault secret.
    mesh_secret_b64: str = "ZGV2LW1lc2gtc2VjcmV0LTMyLWJ5dGVzLXBseg=="
    # Optionally accept a previous secret during rotation.
    mesh_secret_previous_b64: str = ""
    mesh_replay_window_sec: int = 60

    # Payment provider stub — fake URL by default; the chaos scenario
    # `third_party_outage` simulates this going down.
    payment_provider_url: str = "https://payments.example.invalid/charge"
    payment_breaker_threshold: int = 5
    payment_breaker_reset_sec: float = 30.0

    environment: str = "development"
