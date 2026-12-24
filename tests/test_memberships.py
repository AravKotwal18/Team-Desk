"""Integration tests for workspace membership management and authorization."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.enums import Role
from app.repositories import user_repository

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


def _create_workspace(client: TestClient, token: str, name: str = "Team") -> int:
    resp = client.post("/api/v1/workspaces", headers=_auth(token), json={"name": name})
    assert resp.status_code == 201
    return resp.json()["id"]


def test_owner_adds_lists_gets_updates_and_removes_member(client: TestClient) -> None:
    owner_id, tok_owner = _register_and_login(client, "Owner", "owner.mem@example.com")
    member_id, tok_member = _register_and_login(client, "Member", "member.mem@example.com")
    ws_id = _create_workspace(client, tok_owner, "Backend")

    # Add member using mixed-case email
    added = client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=_auth(tok_owner),
        json={"email": "  MEMBER.mem@example.com ", "role": "MEMBER"},
    )
    assert added.status_code == 201
    assert added.json()["user_id"] == member_id
    assert added.json()["user_email"] == "member.mem@example.com"
    assert added.json()["role"] == "MEMBER"

    # Duplicate membership rejected with 409
    dup = client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=_auth(tok_owner),
        json={"email": "member.mem@example.com"},
    )
    assert dup.status_code == 409

    # Member can list & retrieve membership details
    listing = client.get(f"/api/v1/workspaces/{ws_id}/members", headers=_auth(tok_member))
    assert listing.status_code == 200
    assert listing.json()["total"] == 2

    detail = client.get(
        f"/api/v1/workspaces/{ws_id}/members/{owner_id}", headers=_auth(tok_member)
    )
    assert detail.status_code == 200
    assert detail.json()["role"] == "ADMIN"

    # Owner promotes member to workspace ADMIN
    updated = client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{member_id}",
        headers=_auth(tok_owner),
        json={"role": "ADMIN"},
    )
    assert updated.status_code == 200
    assert updated.json()["role"] == "ADMIN"

    # Owner removes member -> member loses workspace & membership access immediately
    removed = client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{member_id}", headers=_auth(tok_owner)
    )
    assert removed.status_code == 204
    assert client.get(f"/api/v1/workspaces/{ws_id}", headers=_auth(tok_member)).status_code == 404
    assert (
        client.get(f"/api/v1/workspaces/{ws_id}/members", headers=_auth(tok_member)).status_code
        == 404
    )


def test_unknown_email_and_mass_assignment_rejected(client: TestClient) -> None:
    _owner_id, tok_owner = _register_and_login(client, "Owner", "owner.err@example.com")
    ws_id = _create_workspace(client, tok_owner)

    unknown = client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=_auth(tok_owner),
        json={"email": "nobody@example.com"},
    )
    assert unknown.status_code == 404

    spoofed = client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=_auth(tok_owner),
        json={"email": "nobody@example.com", "user_id": 1},
    )
    assert spoofed.status_code == 422


def test_owner_membership_protected_from_removal_and_demotion(client: TestClient) -> None:
    owner_id, tok_owner = _register_and_login(client, "Owner", "owner.prot@example.com")
    ws_id = _create_workspace(client, tok_owner)

    demote = client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{owner_id}",
        headers=_auth(tok_owner),
        json={"role": "MEMBER"},
    )
    assert demote.status_code == 409

    delete = client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{owner_id}",
        headers=_auth(tok_owner),
    )
    assert delete.status_code == 409


def test_non_owner_non_member_and_global_admin_denied(
    client: TestClient, db_session: Session
) -> None:
    _owner_id, tok_owner = _register_and_login(client, "Owner", "owner.deny@example.com")
    member_id, tok_member = _register_and_login(client, "Member", "member.deny@example.com")
    _other_id, tok_other = _register_and_login(client, "Outsider", "out.deny@example.com")
    gadmin_id, tok_gadmin = _register_and_login(client, "GAdmin", "gadmin.deny@example.com")

    gadmin = user_repository.get_user_by_id(db_session, gadmin_id)
    assert gadmin is not None
    gadmin.role = Role.ADMIN.value
    db_session.commit()

    ws_id = _create_workspace(client, tok_owner)
    client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=_auth(tok_owner),
        json={"email": "member.deny@example.com"},
    )

    # Non-owner member cannot add/update/remove members -> 403
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            headers=_auth(tok_member),
            json={"email": "out.deny@example.com"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}/members/{member_id}",
            headers=_auth(tok_member),
            json={"role": "ADMIN"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/workspaces/{ws_id}/members/{member_id}",
            headers=_auth(tok_member),
        ).status_code
        == 403
    )

    # Non-member & global ADMIN without membership -> 404
    for tok in (tok_other, tok_gadmin):
        assert (
            client.get(f"/api/v1/workspaces/{ws_id}/members", headers=_auth(tok)).status_code == 404
        )
        assert (
            client.post(
                f"/api/v1/workspaces/{ws_id}/members",
                headers=_auth(tok),
                json={"email": "out.deny@example.com"},
            ).status_code
            == 404
        )
