"""Integration tests for workspace-scoped task CRUD, assignment, filters, and RBAC."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.enums import Role
from app.repositories import user_repository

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


def _setup_workspace(client: TestClient, owner_tok: str, name: str = "Eng") -> int:
    resp = client.post("/api/v1/workspaces", headers=_auth(owner_tok), json={"name": name})
    assert resp.status_code == 201
    return resp.json()["id"]


def _add_member(
    client: TestClient, owner_tok: str, ws_id: int, email: str, role: str = "MEMBER"
) -> None:
    resp = client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=_auth(owner_tok),
        json={"email": email, "role": role},
    )
    assert resp.status_code == 201


def test_task_crud_filters_and_pagination(client: TestClient) -> None:
    owner_id, tok_owner = _reg_login(client, "Owner", "owner.t@example.com")
    mem_id, tok_mem = _reg_login(client, "Member", "mem.t@example.com")
    ws_id = _setup_workspace(client, tok_owner)
    _add_member(client, tok_owner, ws_id, "mem.t@example.com")

    t1 = client.post(
        f"/api/v1/workspaces/{ws_id}/tasks",
        headers=_auth(tok_owner),
        json={
            "title": "Build API",
            "priority": "HIGH",
            "status": "IN_PROGRESS",
            "assignee_id": mem_id,
        },
    )
    assert t1.status_code == 201
    d1 = t1.json()
    assert d1["workspace_id"] == ws_id
    assert d1["creator_id"] == owner_id
    assert d1["assignee_id"] == mem_id

    t2 = client.post(
        f"/api/v1/workspaces/{ws_id}/tasks",
        headers=_auth(tok_mem),
        json={"title": "Write Docs", "priority": "LOW"},
    )
    assert t2.status_code == 201
    assert t2.json()["status"] == "TODO"
    assert t2.json()["priority"] == "LOW"

    # Retrieve
    assert (
        client.get(
            f"/api/v1/workspaces/{ws_id}/tasks/{d1['id']}", headers=_auth(tok_mem)
        ).status_code
        == 200
    )

    # Filter by status, priority, assignee_id
    f_status = client.get(
        f"/api/v1/workspaces/{ws_id}/tasks?status=IN_PROGRESS", headers=_auth(tok_owner)
    ).json()
    assert f_status["total"] == 1
    assert f_status["items"][0]["id"] == d1["id"]

    f_assignee = client.get(
        f"/api/v1/workspaces/{ws_id}/tasks?assignee_id={mem_id}&priority=HIGH",
        headers=_auth(tok_owner),
    ).json()
    assert f_assignee["total"] == 1

    # Pagination
    paged = client.get(
        f"/api/v1/workspaces/{ws_id}/tasks?limit=1&offset=0", headers=_auth(tok_owner)
    ).json()
    assert paged["total"] == 2
    assert len(paged["items"]) == 1

    # Owner deletes task
    del_resp = client.delete(
        f"/api/v1/workspaces/{ws_id}/tasks/{d1['id']}", headers=_auth(tok_owner)
    )
    assert del_resp.status_code == 204
    assert (
        client.get(
            f"/api/v1/workspaces/{ws_id}/tasks/{d1['id']}", headers=_auth(tok_owner)
        ).status_code
        == 404
    )


def test_task_authorization_member_ws_admin_and_owner(client: TestClient) -> None:
    _owner_id, tok_owner = _reg_login(client, "Owner", "own.auth@example.com")
    ws_admin_id, tok_ws_admin = _reg_login(client, "WSAdmin", "wsa.auth@example.com")
    m1_id, tok_m1 = _reg_login(client, "M1", "m1.auth@example.com")
    _m2_id, tok_m2 = _reg_login(client, "M2", "m2.auth@example.com")

    ws_id = _setup_workspace(client, tok_owner)
    _add_member(client, tok_owner, ws_id, "wsa.auth@example.com", role="ADMIN")
    _add_member(client, tok_owner, ws_id, "m1.auth@example.com", role="MEMBER")
    _add_member(client, tok_owner, ws_id, "m2.auth@example.com", role="MEMBER")

    # Owner creates task assigned to m1
    task_id = client.post(
        f"/api/v1/workspaces/{ws_id}/tasks",
        headers=_auth(tok_owner),
        json={"title": "M1 Assigned Task", "assignee_id": m1_id},
    ).json()["id"]

    # m1 (assignee) can update status, but CANNOT reassign or delete
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}/tasks/{task_id}",
            headers=_auth(tok_m1),
            json={"status": "IN_REVIEW"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}/tasks/{task_id}",
            headers=_auth(tok_m1),
            json={"assignee_id": ws_admin_id},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/workspaces/{ws_id}/tasks/{task_id}",
            headers=_auth(tok_m1),
        ).status_code
        == 403
    )

    # m2 (unrelated member) cannot update or delete -> 403
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}/tasks/{task_id}",
            headers=_auth(tok_m2),
            json={"status": "DONE"},
        ).status_code
        == 403
    )

    # Workspace ADMIN can update, reassign, and delete any workspace task
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}/tasks/{task_id}",
            headers=_auth(tok_ws_admin),
            json={"status": "DONE", "assignee_id": ws_admin_id},
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/v1/workspaces/{ws_id}/tasks/{task_id}",
            headers=_auth(tok_ws_admin),
        ).status_code
        == 204
    )


def test_task_assignment_validation_and_cross_workspace_isolation(
    client: TestClient, db_session: Session
) -> None:
    _o1, tok_o1 = _reg_login(client, "O1", "o1.iso@example.com")
    outsider_id, tok_outsider = _reg_login(client, "Out", "out.iso@example.com")
    inact_id, _tok_inact = _reg_login(client, "Inact", "inact.iso@example.com")
    gadmin_id, tok_gadmin = _reg_login(client, "GA", "ga.iso@example.com")

    gadmin = user_repository.get_user_by_id(db_session, gadmin_id)
    assert gadmin is not None
    gadmin.role = Role.ADMIN.value
    inact = user_repository.get_user_by_id(db_session, inact_id)
    assert inact is not None
    inact.is_active = False
    db_session.commit()

    ws1 = _setup_workspace(client, tok_o1, "WS1")
    ws2 = _setup_workspace(client, tok_outsider, "WS2")

    # Cannot assign non-member or inactive user
    assert (
        client.post(
            f"/api/v1/workspaces/{ws1}/tasks",
            headers=_auth(tok_o1),
            json={"title": "Bad Assign", "assignee_id": outsider_id},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/v1/workspaces/{ws1}/tasks",
            headers=_auth(tok_o1),
            json={"title": "Inact Assign", "assignee_id": inact_id},
        ).status_code
        == 400
    )

    # Create task in WS1 and ensure it cannot be accessed via WS2 or by outsider / global ADMIN
    t_ws1 = client.post(
        f"/api/v1/workspaces/{ws1}/tasks",
        headers=_auth(tok_o1),
        json={"title": "WS1 Secret Task"},
    ).json()["id"]

    assert (
        client.get(
            f"/api/v1/workspaces/{ws2}/tasks/{t_ws1}", headers=_auth(tok_outsider)
        ).status_code
        == 404
    )
    assert (
        client.get(f"/api/v1/workspaces/{ws1}/tasks/{t_ws1}", headers=_auth(tok_gadmin)).status_code
        == 404
    )


def test_task_validation_mass_assignment_and_removed_member(client: TestClient) -> None:
    _owner_id, tok_owner = _reg_login(client, "Own", "own.val@example.com")
    mem_id, tok_mem = _reg_login(client, "Mem", "mem.val@example.com")
    ws_id = _setup_workspace(client, tok_owner)
    _add_member(client, tok_owner, ws_id, "mem.val@example.com")

    # Mass assignment of workspace_id or creator_id rejected
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/tasks",
            headers=_auth(tok_owner),
            json={"title": "Spoof", "creator_id": mem_id},
        ).status_code
        == 422
    )
    # Invalid status/priority rejected
    assert (
        client.post(
            f"/api/v1/workspaces/{ws_id}/tasks",
            headers=_auth(tok_owner),
            json={"title": "BadEnum", "status": "ARCHIVED"},
        ).status_code
        == 422
    )

    task_id = client.post(
        f"/api/v1/workspaces/{ws_id}/tasks",
        headers=_auth(tok_owner),
        json={"title": "Valid Task"},
    ).json()["id"]

    # Empty PATCH rejected
    assert (
        client.patch(
            f"/api/v1/workspaces/{ws_id}/tasks/{task_id}",
            headers=_auth(tok_owner),
            json={},
        ).status_code
        == 400
    )

    # Removed member immediately loses task access
    assert (
        client.delete(
            f"/api/v1/workspaces/{ws_id}/members/{mem_id}", headers=_auth(tok_owner)
        ).status_code
        == 204
    )
    assert (
        client.get(f"/api/v1/workspaces/{ws_id}/tasks", headers=_auth(tok_mem)).status_code == 404
    )
