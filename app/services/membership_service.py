"""Business logic and authorization policy for workspace memberships.

Membership policy:
- Non-existent or inaccessible workspaces (non-members, including global ADMIN
  without ownership/membership) return ``404 Not Found``.
- Existing workspace members may list members and inspect membership details.
- Only the workspace owner may add, update role, or remove members (``403`` for
  non-owner members).
- The workspace owner's membership cannot be removed or downgraded while the
  workspace exists (``409 Conflict``).
"""

from __future__ import annotations

import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.repositories import membership_repository, user_repository, workspace_repository
from app.schemas.membership import MembershipAddRequest, MembershipUpdateRequest
from app.services.workspace_service import (
    _require_accessible_workspace,
    _require_workspace_owner,
)

logger = logging.getLogger(__name__)


def add_member(
    db: Session,
    workspace_id: int,
    payload: MembershipAddRequest,
    *,
    current_user: User,
) -> tuple[WorkspaceMember, User]:
    workspace = _require_workspace_owner(db, workspace_id, current_user)
    normalized_email = str(payload.email).strip().lower()
    target_user = user_repository.get_user_by_email(db, normalized_email)
    if target_user is None or not target_user.is_active:
        raise NotFoundError("No active user found with that email address.")

    existing = workspace_repository.get_membership(db, workspace.id, target_user.id)
    if existing is not None:
        raise ConflictError("User is already a member of this workspace.")

    try:
        membership = membership_repository.add_member(
            db,
            workspace_id=workspace.id,
            user_id=target_user.id,
            role=payload.role.value,
            actor_id=current_user.id,
        )
    except IntegrityError as exc:
        raise ConflictError("User is already a member of this workspace.") from exc

    logger.info(
        "Added user_id=%d role=%s to workspace_id=%d by owner_id=%d",
        target_user.id,
        membership.role,
        workspace.id,
        current_user.id,
    )
    return membership, target_user


def list_members(
    db: Session,
    workspace_id: int,
    *,
    current_user: User,
    limit: int,
    offset: int,
) -> tuple[list[tuple[WorkspaceMember, User]], int]:
    _require_accessible_workspace(db, workspace_id, current_user)
    return membership_repository.list_workspace_members(
        db, workspace_id=workspace_id, limit=limit, offset=offset
    )


def get_member(
    db: Session,
    workspace_id: int,
    user_id: int,
    *,
    current_user: User,
) -> tuple[WorkspaceMember, User]:
    _require_accessible_workspace(db, workspace_id, current_user)
    row = membership_repository.get_member_with_user(db, workspace_id, user_id)
    if row is None:
        raise NotFoundError("Workspace member not found.")
    return row


def update_member_role(
    db: Session,
    workspace_id: int,
    user_id: int,
    payload: MembershipUpdateRequest,
    *,
    current_user: User,
) -> tuple[WorkspaceMember, User]:
    workspace = _require_workspace_owner(db, workspace_id, current_user)
    if user_id == workspace.owner_id:
        raise ConflictError("Cannot modify the workspace owner's membership role.")

    row = membership_repository.get_member_with_user(db, workspace.id, user_id)
    if row is None:
        raise NotFoundError("Workspace member not found.")

    membership, target_user = row
    updated = membership_repository.update_member_role(
        db, membership, role=payload.role.value, actor_id=current_user.id
    )
    logger.info(
        "Updated membership user_id=%d role=%s in workspace_id=%d by owner_id=%d",
        user_id,
        updated.role,
        workspace.id,
        current_user.id,
    )
    return updated, target_user


def remove_member(
    db: Session,
    workspace_id: int,
    user_id: int,
    *,
    current_user: User,
) -> None:
    workspace = _require_workspace_owner(db, workspace_id, current_user)
    if user_id == workspace.owner_id:
        raise ConflictError(
            "Cannot remove the workspace owner while the workspace exists."
        )

    row = membership_repository.get_member_with_user(db, workspace.id, user_id)
    if row is None:
        raise NotFoundError("Workspace member not found.")

    membership, _target_user = row
    membership_repository.remove_member(db, membership, actor_id=current_user.id)
    logger.info(
        "Removed user_id=%d from workspace_id=%d by owner_id=%d",
        user_id,
        workspace.id,
        current_user.id,
    )
