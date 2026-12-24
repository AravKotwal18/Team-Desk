"""Tests for JWT revocation, logout flow, hardened claim checks, and persistence."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.database import create_db_engine
from app.repositories import token_repository, user_repository

_PASSWORD = "StrongPassword123"


def _register_and_login(client: TestClient, name: str, email: str) -> tuple[int, str]:
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": name, "email": email, "password": _PASSWORD},
    )
    assert reg.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": _PASSWORD},
    )
    assert login.status_code == 200
    return reg.json()["id"], login.json()["access_token"]


def test_logout_revokes_token_and_repeated_logout_is_rejected(client: TestClient) -> None:
    _uid, token = _register_and_login(client, "Alice", "alice.rev@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Usable before logout
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

    # Logout succeeds
    logout_resp = client.post("/api/v1/auth/logout", headers=headers)
    assert logout_resp.status_code == 200
    assert logout_resp.json()["message"] == "Successfully logged out."
    assert "revoked_at" in logout_resp.json()
    assert token not in logout_resp.text

    # Reusing revoked token on /auth/me fails with 401 + WWW-Authenticate: Bearer
    me_after = client.get("/api/v1/auth/me", headers=headers)
    assert me_after.status_code == 401
    assert me_after.headers.get("www-authenticate") == "Bearer"

    # Repeated logout with already-revoked token predictably returns 401
    second_logout = client.post("/api/v1/auth/logout", headers=headers)
    assert second_logout.status_code == 401
    assert second_logout.headers.get("www-authenticate") == "Bearer"


def test_revocation_does_not_affect_other_users_tokens(client: TestClient) -> None:
    _u1, token_a = _register_and_login(client, "UserA", "usera.rev@example.com")
    _u2, token_b = _register_and_login(client, "UserB", "userb.rev@example.com")

    assert (
        client.post(
            "/api/v1/auth/logout", headers={"Authorization": f"Bearer {token_a}"}
        ).status_code
        == 200
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token_a}"}).status_code
        == 401
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token_b}"}).status_code
        == 200
    )


def test_revocation_persists_across_new_database_session(
    client: TestClient, test_settings: Settings
) -> None:
    _uid, token = _register_and_login(client, "Persist", "persist.rev@example.com")
    assert (
        client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code
        == 200
    )

    decoded = jwt.decode(
        token,
        test_settings.require_jwt_secret(),
        algorithms=[test_settings.jwt_algorithm],
    )
    jti = decoded["jti"]

    # Open a completely fresh SQLAlchemy engine + session against the same SQLite file.
    fresh_engine = create_db_engine(test_settings.database_url)
    fresh_session = sessionmaker(bind=fresh_engine)()
    try:
        assert token_repository.is_token_revoked(fresh_session, jti) is True
        # Calling revoke_token again is idempotent (no IntegrityError / duplicate row).
        exp = datetime.fromtimestamp(float(decoded["exp"]), tz=timezone.utc)
        rec = token_repository.revoke_token(fresh_session, token_jti=jti, expires_at=exp)
        assert rec.token_jti == jti
    finally:
        fresh_session.close()
        fresh_engine.dispose()


def test_purge_expired_tokens_maintenance_helper(db_session: Session) -> None:
    now = datetime.now(timezone.utc)
    token_repository.revoke_token(
        db_session, token_jti="expired-jti", expires_at=now - timedelta(minutes=5)
    )
    token_repository.revoke_token(
        db_session, token_jti="active-jti", expires_at=now + timedelta(hours=1)
    )
    removed = token_repository.purge_expired_tokens(db_session, now=now)
    assert removed == 1
    assert token_repository.is_token_revoked(db_session, "expired-jti") is False
    assert token_repository.is_token_revoked(db_session, "active-jti") is True


def test_auth_rejects_missing_claims_and_malformed_header(
    client: TestClient, test_settings: Settings
) -> None:
    secret = test_settings.require_jwt_secret()
    now = int(datetime.now(timezone.utc).timestamp())

    # Missing Authorization header
    no_auth = client.get("/api/v1/auth/me")
    assert no_auth.status_code == 401
    assert no_auth.headers.get("www-authenticate") == "Bearer"

    # Malformed scheme
    bad_scheme = client.get("/api/v1/auth/me", headers={"Authorization": "Basic abc123"})
    assert bad_scheme.status_code == 401

    # Missing jti claim
    no_jti = jwt.encode(
        {"sub": "1", "iat": now, "exp": now + 300},
        secret,
        algorithm=test_settings.jwt_algorithm,
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {no_jti}"}).status_code
        == 401
    )

    # Missing sub claim
    no_sub = jwt.encode(
        {"iat": now, "exp": now + 300, "jti": "missing-sub"},
        secret,
        algorithm=test_settings.jwt_algorithm,
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {no_sub}"}).status_code
        == 401
    )

    # Missing exp claim
    no_exp = jwt.encode(
        {"sub": "1", "iat": now, "jti": "missing-exp"},
        secret,
        algorithm=test_settings.jwt_algorithm,
    )
    assert (
        client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {no_exp}"}).status_code
        == 401
    )


def test_deleted_user_token_rejected(client: TestClient, db_session: Session) -> None:
    uid, token = _register_and_login(client, "Ghost", "ghost.rev@example.com")
    user = user_repository.get_user_by_id(db_session, uid)
    assert user is not None
    db_session.delete(user)
    db_session.commit()

    resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401
    assert resp.headers.get("www-authenticate") == "Bearer"
