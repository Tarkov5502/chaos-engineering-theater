"""notification-service runtime configuration."""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NTF_", env_file=".env", extra="ignore")

    service_name: str = "notification-service"
    bind_host: str = "0.0.0.0"
    bind_port: int = 8003
    environment: str = "development"

    # Empty connection string → use the in-memory broker (the docker-compose
    # / dev / test profile). Production sets a real Service Bus DSN.
    servicebus_connection: str = ""
    servicebus_topic: str = "platform-notifications"
    servicebus_subscription: str = "notification-service"

    mesh_secret_b64: str = "ZGV2LW1lc2gtc2VjcmV0LTMyLWJ5dGVzLXBseg=="
    mesh_secret_previous_b64: str = ""
    mesh_replay_window_sec: int = 60
