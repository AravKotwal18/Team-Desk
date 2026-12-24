"""Comprehensive tests for password hashing, JWT tokens, registration, login, and /auth/me."""

from __future__ import annotations

from datetime import timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import create_access_token, hash_password, verify_password
from app.models.enums import Role
from app.repositories import user_repository

_STRONG_PASSWORD = "StrongPassword123"


def test_password_hashing_and_verification() -> None:
    hashed = hash_password(_STRONG_PASSWORD)
    assert hashed != _STRONG_PASSWORD
    assert hashed.startswith("$2")
    assert verify_password(_STRONG_PASSWORD, hashed) is True
    assert verify_password("WrongPassword123", hashed) is False
    assert verify_password("", hashed) is False
    assert verify_password(_STRONG_PASSWORD, "not-a-valid-hash") is False

    with pytest.raises(ValueError):
        hash_password("")
    with pytest.raises(ValueError):
        hash_password("A" * 80)


def test_register_success_normalizes_email_and_hides_password_hash(
    client: TestClient, db_session: Session
) -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "name": "  Alice Example  ",
            "email": "  Alice@Example.COM ",
            "password": _STRONG_PASSWORD,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Alice Example"
    assert body["email"] == "alice@example.com"
    assert body["role"] == Role.MEMBER.value
    assert body["is_active"] is True
    assert "password" not in body
    assert "password_hash" not in body

    stored = user_repository.get_user_by_email(db_session, "alice@example.com")
    assert stored is not None
    assert stored.password_hash != _STRONG_PASSWORD
    assert verify_password(_STRONG_PASSWORD, stored.password_hash) is True


def test_register_rejects_duplicate_email(client: TestClient) -> None:
    payload = {"name": "Bob", "email": "bob@example.com", "password": _STRONG_PASSWORD}
    assert client.post("/api/v1/auth/register", json=payload).status_code == 201

    dup = client.post(
        "/api/v1/auth/register",
        json={"name": "Bob Two", "email": "BOB@example.com", "password": _STRONG_PASSWORD},
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "conflict"


def test_register_rejects_invalid_email_weak_password_and_role_escalation(
    client: TestClient,
) -> None:
    bad_email = client.post(
        "/api/v1/auth/register",
        json={"name": "User", "email": "not-an-email", "password": _STRONG_PASSWORD},
    )
    assert bad_email.status_code == 422

    weak_pw = client.post(
        "/api/v1/auth/register",
        json={"name": "User", "email": "weak@example.com", "password": "alllowercasepassword"},
    )
    assert weak_pw.status_code == 422

    # Attempted mass-assignment / privilege escalation to ADMIN must be rejected.
    escalation = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Attacker",
            "email": "attacker@example.com",
            "password": _STRONG_PASSWORD,
            "role": "ADMIN",
        },
    )
    assert escalation.status_code == 422


def test_login_success_and_invalid_credentials_consistent_401(client: TestClient) -> None:
    client.post(
        "/api/v1/auth/register",
        json={"name": "Carol", "email": "carol@example.com", "password": _STRONG_PASSWORD},
    )

    ok = client.post(
        "/api/v1/auth/login",
        json={"email": "CAROL@example.com", "password": _STRONG_PASSWORD},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["token_type"] == "bearer"
    assert isinstance(body["access_token"], str) and body["access_token"]
    assert "password_hash" not in body["user"]

    wrong_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "carol@example.com", "password": "WrongPassword99"},
    )
    unknown = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": _STRONG_PASSWORD},
    )
    assert wrong_pw.status_code == 401
    assert unknown.status_code == 401
    assert wrong_pw.json() == unknown.json()


def test_inactive_user_cannot_login_or_access_me(client: TestClient, db_session: Session) -> None:
    client.post(
        "/api/v1/auth/register",
        json={"name": "Dan", "email": "dan@example.com", "password": _STRONG_PASSWORD},
    )
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "dan@example.com", "password": _STRONG_PASSWORD},
    )
    token = login_resp.json()["access_token"]

    user = user_repository.get_user_by_email(db_session, "dan@example.com")
    assert user is not None
    user.is_active = False
    db_session.commit()

    blocked_login = client.post(
        "/api/v1/auth/login",
        json={"email": "dan@example.com", "password": _STRONG_PASSWORD},
    )
    assert blocked_login.status_code == 401

    blocked_me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert blocked_me.status_code == 401


def test_auth_me_valid_and_invalid_tokens(client: TestClient, test_settings: Settings) -> None:
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": "Eve", "email": "eve@example.com", "password": _STRONG_PASSWORD},
    )
    user_id = reg.json()["id"]
    token = client.post(
        "/api/v1/auth/login",
        json={"email": "eve@example.com", "password": _STRONG_PASSWORD},
    ).json()["access_token"]

    # Valid token
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "eve@example.com"
    assert "password_hash" not in me.json()

    # Missing token
    assert client.get("/api/v1/auth/me").status_code == 401

    # Malformed token
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not.a.jwt"}).status_code
        == 401
    )

    # Expired token
    expired_token, _, _ = create_access_token(
        str(user_id), settings=test_settings, expires_delta=timedelta(seconds=-5)
    )
    exp_resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert exp_resp.status_code == 401

    # Wrong signature
    forged = jwt.encode(
        {"sub": str(user_id), "iat": 1, "exp": 9999999999, "jti": "forged"},
        "different-secret-key-not-matching-server-secret",
        algorithm=test_settings.jwt_algorithm,
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code
        == 401
    )

    # Unknown user subject
    ghost_token, _, _ = create_access_token("999999", settings=test_settings)
    assert (
        client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {ghost_token}"}
        ).status_code
        == 401
    )
