"""Business logic and access control policy for workspace management.

Workspace access policy:
- Non-existent workspaces AND workspaces where the caller is neither owner nor
  member return ``404 Not Found`` (prevents leaking workspace ID existence).
- Global ``ADMIN`` role does NOT bypass workspace ownership or membership.
- Non-owner members may read workspace details (``GET``) but receive
  ``403 Forbidden`` when attempting to update (``PATCH``) or delete (``DELETE``).
- Workspace owners may read, update, and delete their workspace.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.core.exceptions import AppError, ForbiddenError, NotFoundError
from app.models.user import User
from app.models.workspace import Workspace
from app.repositories import workspace_repository
from app.schemas.workspace import WorkspaceCreateRequest, WorkspaceUpdateRequest

logger = logging.getLogger(__name__)


def _require_accessible_workspace(
    db: Session, workspace_id: int, current_user: User
) -> Workspace:
    workspace = workspace_repository.get_workspace_by_id(db, workspace_id)
    if workspace is None:
        raise NotFoundError("Workspace not found.")

    if workspace.owner_id == current_user.id:
        return workspace

    membership = workspace_repository.get_membership(db, workspace_id, current_user.id)
    if membership is None:
        # Return 404 rather than 403 to avoid disclosing whether workspace_id exists.
        raise NotFoundError("Workspace not found.")

    return workspace


def _require_workspace_owner(
    db: Session, workspace_id: int, current_user: User
) -> Workspace:
    workspace = _require_accessible_workspace(db, workspace_id, current_user)
    if workspace.owner_id != current_user.id:
        raise ForbiddenError("Only the workspace owner can perform this action.")
    return workspace


def create_workspace(
    db: Session, payload: WorkspaceCreateRequest, *, current_user: User
) -> Workspace:
    workspace = workspace_repository.create_workspace_with_owner(
        db,
        name=payload.name,
        description=payload.description,
        owner_id=current_user.id,
    )
    logger.info("Created workspace id=%d owner_id=%d", workspace.id, current_user.id)
    return workspace


def list_workspaces(
    db: Session, *, current_user: User, limit: int, offset: int
) -> tuple[list[Workspace], int]:
    return workspace_repository.list_accessible_workspaces(
        db, user_id=current_user.id, limit=limit, offset=offset
    )


def get_workspace(
    db: Session, workspace_id: int, *, current_user: User
) -> Workspace:
    return _require_accessible_workspace(db, workspace_id, current_user)


def update_workspace(
    db: Session,
    workspace_id: int,
    payload: WorkspaceUpdateRequest,
    *,
    current_user: User,
) -> Workspace:
    workspace = _require_workspace_owner(db, workspace_id, current_user)
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is None:
        raise AppError("Workspace name cannot be null.", error_code="invalid_input")
    if not updates:
        return workspace
    updated = workspace_repository.update_workspace(
        db, workspace, updates=updates, actor_id=current_user.id
    )
    logger.info("Updated workspace id=%d by user_id=%d", workspace.id, current_user.id)
    return updated


def delete_workspace(
    db: Session, workspace_id: int, *, current_user: User
) -> None:
    workspace = _require_workspace_owner(db, workspace_id, current_user)
    workspace_repository.delete_workspace(db, workspace, actor_id=current_user.id)
    logger.info("Deleted workspace id=%d by user_id=%d", workspace_id, current_user.id)
