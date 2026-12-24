"""Shared pytest fixtures for TeamDesk API."""

from __future__ import annotations

import secrets
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import Base, create_db_engine, get_db
from app.main import create_app


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Return isolated testing settings with an ephemeral runtime JWT secret."""
    db_file = tmp_path / "test_teamdesk.db"
    return Settings(
        app_name="TeamDesk API (Test)",
        app_env="testing",
        database_url=f"sqlite:///{db_file.as_posix()}",
        log_level="WARNING",
        jwt_secret_key=secrets.token_urlsafe(48),
        access_token_expire_minutes=30,
    )


@pytest.fixture
def db_session(test_settings: Settings) -> Generator[Session, None, None]:
    """Provide an isolated temporary SQLite database session per test."""
    engine = create_db_engine(test_settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(
        bind=engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def client(test_settings: Settings, db_session: Session) -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to the isolated test DB and settings."""
    app = create_app(settings=test_settings)

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    def _override_get_settings() -> Settings:
        return test_settings

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_settings] = _override_get_settings
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
