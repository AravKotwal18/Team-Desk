"""Integration tests for workspace CRUD, isolation, pagination, and cascades."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.enums import Role
from app.models.workspace import WorkspaceMember
from app.repositories import user_repository, workspace_repository

_PASSWORD = "StrongPassword123"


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


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_create_workspace_assigns_owner_and_creates_admin_membership(
    client: TestClient, db_session: Session
) -> None:
    uid, token = _register_and_login(client, "Alice", "alice.ws@example.com")
    resp = client.post(
        "/api/v1/workspaces",
        headers=_auth(token),
        json={"name": "  Core Backend  ", "description": "  Main API team  "},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Core Backend"
    assert data["description"] == "Main API team"
    assert data["owner_id"] == uid

    # Owner membership must be created atomically with role=ADMIN.
    membership = workspace_repository.get_membership(db_session, data["id"], uid)
    assert membership is not None
    assert membership.role == Role.ADMIN.value


def test_create_workspace_rejects_owner_mass_assignment_and_invalid_name(
    client: TestClient,
) -> None:
    _uid, token = _register_and_login(client, "Bob", "bob.ws@example.com")
    mass = client.post(
        "/api/v1/workspaces",
        headers=_auth(token),
        json={"name": "Spoofed", "owner_id": 999},
    )
    assert mass.status_code == 422

    blank = client.post(
        "/api/v1/workspaces",
        headers=_auth(token),
        json={"name": "   "},
    )
    assert blank.status_code == 422


def test_list_workspaces_pagination_and_isolation(client: TestClient) -> None:
    _u1, tok_alice = _register_and_login(client, "Alice", "alice.list@example.com")
    _u2, tok_bob = _register_and_login(client, "Bob", "bob.list@example.com")

    for i in range(5):
        r = client.post(
            "/api/v1/workspaces",
            headers=_auth(tok_alice),
            json={"name": f"Alice WS {i}"},
        )
        assert r.status_code == 201
    client.post(
        "/api/v1/workspaces",
        headers=_auth(tok_bob),
        json={"name": "Bob Private WS"},
    )

    page1 = client.get("/api/v1/workspaces?limit=2&offset=0", headers=_auth(tok_alice))
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["total"] == 5
    assert body1["limit"] == 2
    assert body1["offset"] == 0
    assert len(body1["items"]) == 2
    assert all("Bob" not in ws["name"] for ws in body1["items"])

    page3 = client.get("/api/v1/workspaces?limit=2&offset=4", headers=_auth(tok_alice))
    assert len(page3.json()["items"]) == 1

    # Bob sees only his own workspace.
    bob_list = client.get("/api/v1/workspaces", headers=_auth(tok_bob)).json()
    assert bob_list["total"] == 1
    assert bob_list["items"][0]["name"] == "Bob Private WS"


def test_non_member_and_global_admin_without_membership_receive_404(
    client: TestClient, db_session: Session
) -> None:
    _owner_id, tok_owner = _register_and_login(client, "Owner", "owner.iso@example.com")
    _other_id, tok_other = _register_and_login(client, "Other", "other.iso@example.com")
    admin_id, tok_admin = _register_and_login(client, "GlobalAdmin", "gadmin.iso@example.com")

    admin_user = user_repository.get_user_by_id(db_session, admin_id)
    assert admin_user is not None
    admin_user.role = Role.ADMIN.value
    db_session.commit()

    ws_id = client.post(
        "/api/v1/workspaces",
        headers=_auth(tok_owner),
        json={"name": "Private Space"},
    ).json()["id"]

    # Non-member denied on GET/PATCH/DELETE with 404 (no existence leak).
    assert client.get(f"/api/v1/workspaces/{ws_id}", headers=_auth(tok_other)).status_code == 404
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}",
            headers=_auth(tok_other),
            json={"name": "Hijacked"},
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/workspaces/{ws_id}", headers=_auth(tok_other)).status_code == 404

    # Global ADMIN without membership MUST ALSO receive 404.
    assert client.get(f"/api/v1/workspaces/{ws_id}", headers=_auth(tok_admin)).status_code == 404
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}",
            headers=_auth(tok_admin),
            json={"name": "AdminOverride"},
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/workspaces/{ws_id}", headers=_auth(tok_admin)).status_code == 404


def test_member_read_only_and_owner_update_delete_cascade(
    client: TestClient, db_session: Session
) -> None:
    _owner_id, tok_owner = _register_and_login(client, "Owner", "owner.ro@example.com")
    member_id, tok_member = _register_and_login(client, "Member", "member.ro@example.com")

    ws_id = client.post(
        "/api/v1/workspaces",
        headers=_auth(tok_owner),
        json={"name": "Shared Team", "description": "Initial"},
    ).json()["id"]

    # Add member directly in DB (membership API comes in Milestone 8).
    db_session.add(WorkspaceMember(workspace_id=ws_id, user_id=member_id, role=Role.MEMBER.value))
    db_session.commit()

    # Member can read workspace detail and see it in list.
    assert client.get(f"/api/v1/workspaces/{ws_id}", headers=_auth(tok_member)).status_code == 200
    assert client.get("/api/v1/workspaces", headers=_auth(tok_member)).json()["total"] == 1

    # Member cannot update or delete (403 Forbidden).
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}",
            headers=_auth(tok_member),
            json={"name": "Renamed"},
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/api/v1/workspaces/{ws_id}", headers=_auth(tok_member)).status_code == 403
    )

    # Owner can PATCH partially and prevent owner_id reassignment.
    bad_patch = client.patch(
        f"/api/v1/workspaces/{ws_id}",
        headers=_auth(tok_owner),
        json={"owner_id": member_id},
    )
    assert bad_patch.status_code == 422

    patched = client.patch(
        f"/api/v1/workspaces/{ws_id}",
        headers=_auth(tok_owner),
        json={"description": "Updated desc"},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Shared Team"
    assert patched.json()["description"] == "Updated desc"

    # Owner deletes workspace -> cascades memberships cleanly.
    deleted = client.delete(f"/api/v1/workspaces/{ws_id}", headers=_auth(tok_owner))
    assert deleted.status_code == 204
    assert workspace_repository.get_workspace_by_id(db_session, ws_id) is None
    assert workspace_repository.get_membership(db_session, ws_id, member_id) is None


def test_unauthenticated_and_inactive_users_denied(client: TestClient, db_session: Session) -> None:
    assert client.get("/api/v1/workspaces").status_code == 401
    assert client.post("/api/v1/workspaces", json={"name": "NoAuth"}).status_code == 401

    uid, token = _register_and_login(client, "Inact", "inact.ws@example.com")
    user = user_repository.get_user_by_id(db_session, uid)
    assert user is not None
    user.is_active = False
    db_session.commit()

    assert client.get("/api/v1/workspaces", headers=_auth(token)).status_code == 401


def test_create_workspace_rolls_back_on_membership_error(db_session: Session) -> None:
    # Verify rollback behavior when owner_id violates FK constraint.
    with pytest.raises(Exception):
        workspace_repository.create_workspace_with_owner(
            db_session, name="Rollback WS", description=None, owner_id=999999
        )
    assert workspace_repository.list_accessible_workspaces(
        db_session, user_id=999999, limit=10, offset=0
    ) == ([], 0)
