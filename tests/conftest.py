"""Shared pytest fixtures for TeamDesk API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated testing settings with no hardcoded production secret."""
    return Settings(
        app_name="TeamDesk API (Test)",
        app_env="testing",
        database_url="sqlite:///:memory:",
        log_level="WARNING",
        jwt_secret_key=None,
    )


@pytest.fixture
def client(test_settings: Settings) -> TestClient:
    """Provide a FastAPI TestClient wired to test settings."""
    app = create_app(settings=test_settings)
    with TestClient(app) as test_client:
        yield test_client
