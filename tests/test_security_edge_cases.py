"""Additional security hardening, rollback atomicity, and API boundary tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.activity_log import ActivityLog
from app.models.enums import Role
from app.models.task import Task
from app.repositories import task_repository, user_repository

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


def test_global_activities_endpoint_scoped_and_admin_only(
    client: TestClient, db_session: Session
) -> None:
    admin_id, tok_admin = _reg_login(client, "Admin", "gadmin.sec@example.com")
    _owner_id, tok_owner = _reg_login(client, "Owner", "owner.sec@example.com")

    admin_user = user_repository.get_user_by_id(db_session, admin_id)
    assert admin_user is not None
    admin_user.role = Role.ADMIN.value
    db_session.commit()

    # Owner creates a private workspace and task (admin is NOT a member).
    ws_id = client.post(
        "/api/v1/workspaces", headers=_auth(tok_owner), json={"name": "Top Secret WS"}
    ).json()["id"]
    client.post(
        f"/api/v1/workspaces/{ws_id}/tasks",
        headers=_auth(tok_owner),
        json={"title": "Secret Project Task"},
    )

    # Unauthenticated -> 401, MEMBER -> 403
    assert client.get("/api/v1/activities").status_code == 401
    assert client.get("/api/v1/activities", headers=_auth(tok_owner)).status_code == 403

    # Global ADMIN sees global system events (user.registered, user.login)
    # and does NOT see private workspace events (workspace.created, task.created).
    resp = client.get("/api/v1/activities?limit=50", headers=_auth(tok_admin))
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert all(item["workspace_id"] is None for item in items)
    actions = {item["action"] for item in items}
    assert {"user.registered", "user.login"}.issubset(actions)
    assert "task.created" not in actions
    assert "Top Secret WS" not in resp.text

    # Delete workspace -> workspace.deleted IS visible in global retention endpoint.
    assert client.delete(f"/api/v1/workspaces/{ws_id}", headers=_auth(tok_owner)).status_code == 204
    deleted_resp = client.get(
        "/api/v1/activities?action=workspace.deleted", headers=_auth(tok_admin)
    )
    assert deleted_resp.status_code == 200
    assert any(item["entity_id"] == ws_id for item in deleted_resp.json()["items"])


def test_task_creation_rollback_also_rolls_back_activity_log(
    client: TestClient, db_session: Session
) -> None:
    owner_id, tok_owner = _reg_login(client, "RollbackOwn", "rb.sec@example.com")
    ws_id = client.post(
        "/api/v1/workspaces", headers=_auth(tok_owner), json={"name": "RB WS"}
    ).json()["id"]

    # Violate CHECK constraint on status directly inside task_repository.create_task
    with pytest.raises(IntegrityError):
        task_repository.create_task(
            db_session,
            workspace_id=ws_id,
            creator_id=owner_id,
            title="Should Roll Back",
            description=None,
            status="INVALID_STATUS",
            priority="MEDIUM",
            due_date=None,
            assignee_id=None,
        )

    assert (
        db_session.execute(
            select(Task).where(Task.title == "Should Roll Back")
        ).scalar_one_or_none()
        is None
    )
    assert (
        db_session.execute(
            select(ActivityLog).where(
                ActivityLog.workspace_id == ws_id,
                ActivityLog.action == "task.created",
            )
        ).scalar_one_or_none()
        is None
    )


def test_pagination_boundaries_invalid_ids_and_sql_injection_safety(
    client: TestClient,
) -> None:
    _uid, token = _reg_login(client, "Boundary", "bound.sec@example.com")
    ws_id = client.post(
        "/api/v1/workspaces", headers=_auth(token), json={"name": "Valid WS"}
    ).json()["id"]

    # Pagination boundaries rejected with 422
    for path in (
        "/api/v1/workspaces?limit=0",
        "/api/v1/workspaces?limit=101",
        "/api/v1/workspaces?offset=-1",
        f"/api/v1/workspaces/{ws_id}/members?limit=0",
        f"/api/v1/workspaces/{ws_id}/tasks?limit=200",
        f"/api/v1/workspaces/{ws_id}/activities?offset=-5",
    ):
        assert client.get(path, headers=_auth(token)).status_code == 422, path

    # Invalid ID types and malformed JSON body return structured 422
    bad_id = client.get("/api/v1/workspaces/not-an-int", headers=_auth(token))
    assert bad_id.status_code == 422
    assert bad_id.json()["error"]["code"] == "validation_error"

    bad_json = client.post(
        "/api/v1/workspaces",
        headers={**_auth(token), "Content-Type": "application/json"},
        content="{not valid json",
    )
    assert bad_json.status_code == 422

    # SQL-injection-like payloads stored safely as literal strings without errors
    sqli_title = "Task'; DROP TABLE tasks; --"
    created = client.post(
        f"/api/v1/workspaces/{ws_id}/tasks",
        headers=_auth(token),
        json={"title": sqli_title},
    )
    assert created.status_code == 201
    assert created.json()["title"] == sqli_title

    listed = client.get(f"/api/v1/workspaces/{ws_id}/tasks", headers=_auth(token))
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
