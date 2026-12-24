"""Integration tests for atomic workspace activity logging, ordering, and isolation."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.activity_log import ActivityLog
from app.models.enums import Role
from app.repositories import activity_repository, user_repository

_PASSWORD = "StrongPassword123"


def _reg_login(client: TestClient, name: str, email: str) -> tuple[int, str]:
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


def test_all_supported_events_recorded_and_no_sensitive_data(
    client: TestClient, db_session: Session
) -> None:
    owner_id, tok_owner = _reg_login(client, "Owner", "own.act@example.com")
    mem_id, tok_mem = _reg_login(client, "Mem", "mem.act@example.com")

    # Workspace create + update
    ws_id = client.post(
        "/api/v1/workspaces", headers=_auth(tok_owner), json={"name": "Audit WS"}
    ).json()["id"]
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}",
            headers=_auth(tok_owner),
            json={"description": "Audited workspace"},
        ).status_code
        == 200
    )

    # Member add + role update
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            headers=_auth(tok_owner),
            json={"email": "mem.act@example.com", "role": "MEMBER"},
        ).status_code
        == 201
    )
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}/members/{mem_id}",
            headers=_auth(tok_owner),
            json={"role": "ADMIN"},
        ).status_code
        == 200
    )

    # Task create (assigned) + update (reassigned to owner) + delete
    task_id = client.post(
        f"/api/v1/workspaces/{ws_id}/tasks",
        headers=_auth(tok_owner),
        json={"title": "Audit Task", "assignee_id": mem_id},
    ).json()["id"]
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}/tasks/{task_id}",
            headers=_auth(tok_owner),
            json={"status": "IN_PROGRESS", "assignee_id": owner_id},
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/v1/workspaces/{ws_id}/tasks/{task_id}",
            headers=_auth(tok_owner),
        ).status_code
        == 204
    )

    # Remove member
    assert (
        client.delete(
            f"/api/v1/workspaces/{ws_id}/members/{mem_id}",
            headers=_auth(tok_owner),
        ).status_code
        == 204
    )

    resp = client.get(
        f"/api/v1/workspaces/{ws_id}/activities?limit=50", headers=_auth(tok_owner)
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    actions = [item["action"] for item in items]

    for expected in (
        "workspace.created",
        "workspace.updated",
        "member.added",
        "member.role_updated",
        "task.created",
        "task.assigned",
        "task.updated",
        "task.reassigned",
        "task.deleted",
        "member.removed",
    ):
        assert expected in actions, f"Missing activity action: {expected}"

    # Verify newest-first ordering by id descending (tie-breaker for same-second writes)
    ids = [item["id"] for item in items]
    assert ids == sorted(ids, reverse=True)

    # Sensitive values must never appear in activity responses
    raw_text = resp.text
    assert _PASSWORD not in raw_text
    assert tok_owner not in raw_text
    assert tok_mem not in raw_text

    # Auth events (user.registered, user.login) recorded at global scope (workspace_id=None)
    auth_actions = {
        row.action
        for row in db_session.execute(
            select(ActivityLog).where(ActivityLog.workspace_id.is_(None))
        )
        .scalars()
        .all()
    }
    assert "user.registered" in auth_actions
    assert "user.login" in auth_actions

    # Deleting workspace records workspace.deleted surviving cascade
    assert (
        client.delete(f"/api/v1/workspaces/{ws_id}", headers=_auth(tok_owner)).status_code
        == 204
    )
    deleted_log = db_session.execute(
        select(ActivityLog).where(
            ActivityLog.action == "workspace.deleted", ActivityLog.entity_id == ws_id
        )
    ).scalar_one_or_none()
    assert deleted_log is not None


def test_failed_operations_do_not_create_activity_records(
    client: TestClient, db_session: Session
) -> None:
    _owner_id, tok_owner = _reg_login(client, "FailOwn", "failown.act@example.com")
    ws_id = client.post(
        "/api/v1/workspaces", headers=_auth(tok_owner), json={"name": "Fail WS"}
    ).json()["id"]

    # Failed login must NOT record user.login
    before_logins = len(
        db_session.execute(
            select(ActivityLog).where(ActivityLog.action == "user.login")
        )
        .scalars()
        .all()
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "failown.act@example.com", "password": "WrongPassword99"},
        ).status_code
        == 401
    )
    after_logins = len(
        db_session.execute(
            select(ActivityLog).where(ActivityLog.action == "user.login")
        )
        .scalars()
        .all()
    )
    assert after_logins == before_logins

    # Failed member add (unknown email) must NOT add member.added
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            headers=_auth(tok_owner),
            json={"email": "missing@example.com"},
        ).status_code
        == 404
    )
    ws_acts = client.get(
        f"/api/v1/workspaces/{ws_id}/activities", headers=_auth(tok_owner)
    ).json()["items"]
    assert all(a["action"] != "member.added" for a in ws_acts)


def test_activity_authorization_isolation_and_read_only(
    client: TestClient, db_session: Session
) -> None:
    _o1, tok_o1 = _reg_login(client, "O1", "o1.act@example.com")
    _m1, tok_m1 = _reg_login(client, "M1", "m1.act@example.com")
    _o2, tok_o2 = _reg_login(client, "O2", "o2.act@example.com")
    ga_id, tok_ga = _reg_login(client, "GA", "ga.act@example.com")

    ga = user_repository.get_user_by_id(db_session, ga_id)
    assert ga is not None
    ga.role = Role.ADMIN.value
    db_session.commit()

    ws1 = client.post("/api/v1/workspaces", headers=_auth(tok_o1), json={"name": "WS1"}).json()["id"]
    client.post(
        f"/api/v1/workspaces/{ws1}/members",
        headers=_auth(tok_o1),
        json={"email": "m1.act@example.com", "role": "MEMBER"},
    )

    # Member CAN view workspace activity
    m_resp = client.get(
        f"/api/v1/workspaces/{ws1}/activities?limit=1&offset=0", headers=_auth(tok_m1)
    )
    assert m_resp.status_code == 200
    assert m_resp.json()["limit"] == 1
    assert len(m_resp.json()["items"]) == 1
    assert m_resp.json()["total"] >= 2

    # Unauthenticated -> 401
    assert client.get(f"/api/v1/workspaces/{ws1}/activities").status_code == 401

    # Other user and global ADMIN without membership -> 404
    assert client.get(f"/api/v1/workspaces/{ws1}/activities", headers=_auth(tok_o2)).status_code == 404
    assert client.get(f"/api/v1/workspaces/{ws1}/activities", headers=_auth(tok_ga)).status_code == 404

    # Public write endpoints are NOT exposed (405 Method Not Allowed)
    assert (
        client.post(
            f"/api/v1/workspaces/{ws1}/activities",
            headers=_auth(tok_o1),
            json={"action": "fake"},
        ).status_code
        == 405
    )


def test_sanitize_metadata_strips_sensitive_keys() -> None:
    cleaned = activity_repository.sanitize_metadata(
        {
            "title": "Keep me",
            "password": "secret",
            "access_token": "jwt",
            "nested": {"secret_key": "nope", "status": "DONE"},
        }
    )
    assert cleaned == {"title": "Keep me", "nested": {"status": "DONE"}}
