"""Tests for server-side Role-Based Access Control (RBAC) dependencies."""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.authorization import has_required_role, require_admin, require_roles
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.main import create_app
from app.models.enums import Role
from app.models.user import User
from app.repositories import user_repository

_PASSWORD = "StrongPassword123"


def _make_rbac_client(test_settings: Settings, db_session: Session) -> TestClient:
    """Create a TestClient with protected test routes wired to real RBAC dependencies."""
    app = create_app(settings=test_settings)

    def _override_db() -> Generator[Session, None, None]:
        yield db_session

    def _override_settings() -> Settings:
        return test_settings

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = _override_settings

    @app.get("/_test/admin-only")
    def _admin_only(user: User = Depends(require_admin)) -> dict[str, object]:
        return {"id": user.id, "role": user.role}

    @app.get("/_test/any-role")
    def _any_role(
        user: User = Depends(require_roles(Role.ADMIN, Role.MEMBER)),
    ) -> dict[str, object]:
        return {"id": user.id, "role": user.role}

    @app.get("/_test/member-only")
    def _member_only(user: User = Depends(require_roles(Role.MEMBER))) -> dict[str, object]:
        return {"id": user.id, "role": user.role}

    return TestClient(app)


def _register_and_login(client: TestClient, name: str, email: str) -> tuple[int, str]:
    reg = client.post(
        "/api/v1/auth/register",
        json={"name": name, "email": email, "password": _PASSWORD},
    )
    assert reg.status_code == 201
    token = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": _PASSWORD},
    ).json()["access_token"]
    return reg.json()["id"], token


def test_default_deny_policy_for_missing_or_unknown_roles() -> None:
    assert has_required_role(None, [Role.ADMIN]) is False
    assert has_required_role("", [Role.MEMBER]) is False
    assert has_required_role("SUPERADMIN", [Role.ADMIN]) is False
    assert has_required_role(Role.ADMIN, []) is False
    assert has_required_role(Role.ADMIN, ["BOGUS"]) is False
    assert has_required_role(Role.ADMIN, [Role.ADMIN]) is True
    assert has_required_role("member", [Role.ADMIN, Role.MEMBER]) is True


def test_require_admin_allows_admin_and_rejects_member_with_403(
    test_settings: Settings, db_session: Session
) -> None:
    with _make_rbac_client(test_settings, db_session) as tc:
        admin_id, admin_token = _register_and_login(tc, "Admin", "admin.rbac@example.com")
        _member_id, member_token = _register_and_login(tc, "Member", "member.rbac@example.com")

        # Promote admin in database directly (no public role-change endpoint).
        admin_user = user_repository.get_user_by_id(db_session, admin_id)
        assert admin_user is not None
        admin_user.role = Role.ADMIN.value
        db_session.commit()

        assert (
            tc.get(
                "/_test/admin-only", headers={"Authorization": f"Bearer {admin_token}"}
            ).status_code
            == 200
        )
        denied = tc.get("/_test/admin-only", headers={"Authorization": f"Bearer {member_token}"})
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "forbidden"


def test_missing_revoked_and_inactive_users_return_401(
    test_settings: Settings, db_session: Session
) -> None:
    with _make_rbac_client(test_settings, db_session) as tc:
        # Missing token -> 401
        no_auth = tc.get("/_test/admin-only")
        assert no_auth.status_code == 401
        assert no_auth.headers.get("www-authenticate") == "Bearer"

        # Revoked token -> 401
        uid, token = _register_and_login(tc, "Revoked", "rev.rbac@example.com")
        user = user_repository.get_user_by_id(db_session, uid)
        assert user is not None
        user.role = Role.ADMIN.value
        db_session.commit()

        assert (
            tc.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code
            == 200
        )
        assert (
            tc.get("/_test/admin-only", headers={"Authorization": f"Bearer {token}"}).status_code
            == 401
        )

        # Inactive user -> 401
        uid2, token2 = _register_and_login(tc, "Inactive", "inact.rbac@example.com")
        user2 = user_repository.get_user_by_id(db_session, uid2)
        assert user2 is not None
        user2.role = Role.ADMIN.value
        user2.is_active = False
        db_session.commit()

        assert (
            tc.get("/_test/admin-only", headers={"Authorization": f"Bearer {token2}"}).status_code
            == 401
        )


def test_forged_jwt_role_claim_cannot_elevate_member(
    test_settings: Settings, db_session: Session
) -> None:
    with _make_rbac_client(test_settings, db_session) as tc:
        member_id, _ = _register_and_login(tc, "Eve", "eve.rbac@example.com")
        now = datetime.now(timezone.utc)
        # Even if signed with the real server secret and carrying role=ADMIN,
        # authorization MUST read role from the database user (MEMBER).
        token_with_role_claim = jwt.encode(
            {
                "sub": str(member_id),
                "role": "ADMIN",
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=15)).timestamp()),
                "jti": "claim-escalation-attempt",
            },
            test_settings.require_jwt_secret(),
            algorithm=test_settings.jwt_algorithm,
        )
        resp = tc.get(
            "/_test/admin-only",
            headers={"Authorization": f"Bearer {token_with_role_claim}"},
        )
        assert resp.status_code == 403


def test_database_role_change_takes_effect_on_next_request_and_multi_role(
    test_settings: Settings, db_session: Session
) -> None:
    with _make_rbac_client(test_settings, db_session) as tc:
        uid, token = _register_and_login(tc, "Dynamic", "dyn.rbac@example.com")
        headers = {"Authorization": f"Bearer {token}"}

        # Initially MEMBER
        assert tc.get("/_test/admin-only", headers=headers).status_code == 403
        assert tc.get("/_test/any-role", headers=headers).status_code == 200
        assert tc.get("/_test/member-only", headers=headers).status_code == 200

        # Promote to ADMIN -> next request immediately succeeds on admin-only
        user = user_repository.get_user_by_id(db_session, uid)
        assert user is not None
        user.role = Role.ADMIN.value
        db_session.commit()

        assert tc.get("/_test/admin-only", headers=headers).status_code == 200
        assert tc.get("/_test/any-role", headers=headers).status_code == 200
        assert tc.get("/_test/member-only", headers=headers).status_code == 403

        # Demote back to MEMBER -> next request immediately denied on admin-only
        user.role = Role.MEMBER.value
        db_session.commit()
        assert tc.get("/_test/admin-only", headers=headers).status_code == 403


def test_registration_still_rejects_client_supplied_admin_role(
    test_settings: Settings, db_session: Session
) -> None:
    with _make_rbac_client(test_settings, db_session) as tc:
        resp = tc.post(
            "/api/v1/auth/register",
            json={
                "name": "NoAdmin",
                "email": "noadmin.rbac@example.com",
                "password": _PASSWORD,
                "role": "ADMIN",
            },
        )
        assert resp.status_code == 422
