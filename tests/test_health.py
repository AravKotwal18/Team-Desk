"""Tests for application startup, configuration, exception handling, and health endpoint."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import AppError, NotFoundError
from app.main import create_app


def test_health_endpoint_returns_ok(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "connected"
    assert body["environment"] == "testing"
    assert "version" in body


def test_openapi_docs_endpoints_load(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
    assert client.get("/redoc").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_settings_require_non_placeholder_jwt_secret() -> None:
    empty = Settings(jwt_secret_key=None)
    with pytest.raises(ValueError, match="JWT_SECRET_KEY is not configured"):
        empty.require_jwt_secret()

    placeholder = Settings(
        jwt_secret_key="REPLACE_WITH_A_STRONG_RANDOM_SECRET_AT_LEAST_32_CHARS"
    )
    with pytest.raises(ValueError, match="non-placeholder"):
        placeholder.require_jwt_secret()

    valid = Settings(jwt_secret_key="a" * 40)
    assert valid.require_jwt_secret() == "a" * 40


def test_app_error_handler_returns_structured_json(test_settings: Settings) -> None:
    app = create_app(settings=test_settings)

    @app.get("/_test/not-found")
    def _raise_not_found() -> None:
        raise NotFoundError("Sample resource missing.")

    @app.get("/_test/app-error")
    def _raise_app_error() -> None:
        raise AppError("Bad request example.", status_code=400, error_code="bad_example")

    with TestClient(app) as tc:
        r1 = tc.get("/_test/not-found")
        assert r1.status_code == 404
        assert r1.json() == {
            "error": {"code": "not_found", "message": "Sample resource missing."}
        }

        r2 = tc.get("/_test/app-error")
        assert r2.status_code == 400
        assert r2.json() == {
            "error": {"code": "bad_example", "message": "Bad request example."}
        }


def test_unhandled_exception_does_not_leak_traceback(test_settings: Settings) -> None:
    app = create_app(settings=test_settings)

    @app.get("/_test/boom")
    def _boom() -> None:
        raise RuntimeError("sensitive internal detail")

    with TestClient(app, raise_server_exceptions=False) as tc:
        resp = tc.get("/_test/boom")
        assert resp.status_code == 500
        data = resp.json()
        assert data["error"]["code"] == "internal_error"
        assert "sensitive internal detail" not in resp.text
        assert "Traceback" not in resp.text
