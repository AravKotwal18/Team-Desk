"""Business logic and workspace-scoped authorization for task management.

Task authorization policy:
- Non-existent or inaccessible workspaces and tasks return ``404 Not Found``.
- Global ``ADMIN`` role does NOT bypass workspace membership.
- Workspace owner and workspace ``ADMIN`` members can create, read, update,
  assign/reassign, and delete any task in the workspace.
- Workspace ``MEMBER`` users can create tasks, view all workspace tasks, and
  update tasks they created or are assigned to, but cannot reassign tasks or
  delete tasks (``403 Forbidden``).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.exceptions import AppError, ForbiddenError, NotFoundError
from app.models.enums import Role, TaskPriority, TaskStatus
from app.models.task import Task
from app.models.user import User
from app.models.workspace import Workspace
from app.repositories import task_repository, user_repository, workspace_repository
from app.schemas.task import TaskCreateRequest, TaskUpdateRequest
from app.services.workspace_service import _require_accessible_workspace

logger = logging.getLogger(__name__)


def _is_workspace_admin(db: Session, workspace: Workspace, user: User) -> bool:
    if workspace.owner_id == user.id:
        return True
    membership = workspace_repository.get_membership(db, workspace.id, user.id)
    return membership is not None and membership.role == Role.ADMIN.value


def _validate_assignee(db: Session, workspace: Workspace, assignee_id: int) -> None:
    assignee = user_repository.get_user_by_id(db, assignee_id)
    if assignee is None or not assignee.is_active:
        raise AppError(
            "Assignee must be an existing active user.",
            status_code=400,
            error_code="invalid_assignee",
        )
    if assignee.id == workspace.owner_id:
        return
    membership = workspace_repository.get_membership(db, workspace.id, assignee.id)
    if membership is None:
        raise AppError(
            "Assignee must be a member of this workspace.",
            status_code=400,
            error_code="invalid_assignee",
        )


def create_task(
    db: Session,
    workspace_id: int,
    payload: TaskCreateRequest,
    *,
    current_user: User,
) -> Task:
    workspace = _require_accessible_workspace(db, workspace_id, current_user)
    if payload.assignee_id is not None:
        _validate_assignee(db, workspace, payload.assignee_id)

    task = task_repository.create_task(
        db,
        workspace_id=workspace.id,
        creator_id=current_user.id,
        title=payload.title,
        description=payload.description,
        status=payload.status.value,
        priority=payload.priority.value,
        due_date=payload.due_date,
        assignee_id=payload.assignee_id,
    )
    logger.info(
        "Created task id=%d in workspace_id=%d by user_id=%d",
        task.id,
        workspace.id,
        current_user.id,
    )
    return task


def list_tasks(
    db: Session,
    workspace_id: int,
    *,
    current_user: User,
    status: TaskStatus | None = None,
    priority: TaskPriority | None = None,
    assignee_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Task], int]:
    _require_accessible_workspace(db, workspace_id, current_user)
    return task_repository.list_workspace_tasks(
        db,
        workspace_id=workspace_id,
        status=status.value if status is not None else None,
        priority=priority.value if priority is not None else None,
        assignee_id=assignee_id,
        limit=limit,
        offset=offset,
    )


def get_task(
    db: Session,
    workspace_id: int,
    task_id: int,
    *,
    current_user: User,
) -> Task:
    _require_accessible_workspace(db, workspace_id, current_user)
    task = task_repository.get_task_in_workspace(db, workspace_id, task_id)
    if task is None:
        raise NotFoundError("Task not found.")
    return task


def update_task(
    db: Session,
    workspace_id: int,
    task_id: int,
    payload: TaskUpdateRequest,
    *,
    current_user: User,
) -> Task:
    workspace = _require_accessible_workspace(db, workspace_id, current_user)
    task = task_repository.get_task_in_workspace(db, workspace_id, task_id)
    if task is None:
        raise NotFoundError("Task not found.")

    raw_updates = payload.model_dump(exclude_unset=True)
    if not raw_updates:
        raise AppError(
            "At least one field must be provided to update a task.",
            status_code=400,
            error_code="empty_update",
        )

    is_admin = _is_workspace_admin(db, workspace, current_user)
    if not is_admin:
        if task.creator_id != current_user.id and task.assignee_id != current_user.id:
            raise ForbiddenError("Members can only update tasks they created or are assigned to.")
        if "assignee_id" in raw_updates and raw_updates["assignee_id"] != task.assignee_id:
            raise ForbiddenError("Only workspace owners or admins can reassign tasks.")

    if "title" in raw_updates and raw_updates["title"] is None:
        raise AppError("Task title cannot be null.", status_code=400, error_code="invalid_input")
    if "status" in raw_updates:
        if raw_updates["status"] is None:
            raise AppError(
                "Task status cannot be null.", status_code=400, error_code="invalid_input"
            )
        raw_updates["status"] = raw_updates["status"].value
    if "priority" in raw_updates:
        if raw_updates["priority"] is None:
            raise AppError(
                "Task priority cannot be null.", status_code=400, error_code="invalid_input"
            )
        raw_updates["priority"] = raw_updates["priority"].value

    if "assignee_id" in raw_updates and raw_updates["assignee_id"] is not None:
        _validate_assignee(db, workspace, raw_updates["assignee_id"])

    raw_updates["updated_at"] = datetime.now(timezone.utc)
    updated = task_repository.update_task(db, task, updates=raw_updates, actor_id=current_user.id)
    logger.info(
        "Updated task id=%d in workspace_id=%d by user_id=%d",
        task.id,
        workspace.id,
        current_user.id,
    )
    return updated


def delete_task(
    db: Session,
    workspace_id: int,
    task_id: int,
    *,
    current_user: User,
) -> None:
    workspace = _require_accessible_workspace(db, workspace_id, current_user)
    task = task_repository.get_task_in_workspace(db, workspace_id, task_id)
    if task is None:
        raise NotFoundError("Task not found.")

    if not _is_workspace_admin(db, workspace, current_user):
        raise ForbiddenError("Only workspace owners or admins can delete tasks.")

    task_repository.delete_task(db, task, actor_id=current_user.id)
    logger.info(
        "Deleted task id=%d in workspace_id=%d by user_id=%d",
        task_id,
        workspace.id,
        current_user.id,
    )
