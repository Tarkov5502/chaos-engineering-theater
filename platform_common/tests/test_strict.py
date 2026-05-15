"""Production strict-mode invariant tests."""
from __future__ import annotations

import pytest
from pydantic_settings import BaseSettings

from platform_common.settings_strict import (
    InsecureProductionConfig,
    Invariant,
    enforce_production_invariants,
)


class _FakeSettings(BaseSettings):
    environment: str = "development"
    mesh_secret_b64: str = "ZGV2LW1lc2gtc2VjcmV0LTMyLWJ5dGVzLXBseg=="
    postgres_dsn: str = ""


def test_dev_environment_passes_silently() -> None:
    enforce_production_invariants(_FakeSettings())


def test_prod_refuses_dev_default_secret() -> None:
    s = _FakeSettings(environment="production")
    with pytest.raises(InsecureProductionConfig) as ctx:
        enforce_production_invariants(s)
    assert "mesh_secret_b64" in str(ctx.value)


def test_prod_passes_with_rotated_secret_and_no_extras() -> None:
    s = _FakeSettings(environment="production", mesh_secret_b64="cm90YXRlZC1ub3QtdGhlLWRldi1zZWNyZXQ=")
    enforce_production_invariants(s)


def test_prod_extra_invariant_failure_surfaces() -> None:
    s = _FakeSettings(environment="production", mesh_secret_b64="not-the-default")
    inv = Invariant(
        name="postgres_dsn",
        why="must be set in production",
        check=lambda settings: bool(settings.postgres_dsn),
    )
    with pytest.raises(InsecureProductionConfig) as ctx:
        enforce_production_invariants(s, extras=[inv])
    assert "postgres_dsn" in str(ctx.value)
    assert "must be set in production" in str(ctx.value)
