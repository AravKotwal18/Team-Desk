"""Database repository for WorkspaceMember persistence."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.repositories import activity_repository


def list_workspace_members(
    db: Session,
    *,
    workspace_id: int,
    limit: int,
    offset: int,
) -> tuple[list[tuple[WorkspaceMember, User]], int]:
    """Return paginated (membership, user) tuples in a single joined query."""
    total = int(
        db.execute(
            select(func.count(WorkspaceMember.id)).where(
                WorkspaceMember.workspace_id == workspace_id
            )
        ).scalar_one()
    )
    rows = list(
        db.execute(
            select(WorkspaceMember, User)
            .join(User, User.id == WorkspaceMember.user_id)
            .where(WorkspaceMember.workspace_id == workspace_id)
            .order_by(WorkspaceMember.joined_at.asc(), WorkspaceMember.id.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return [(m, u) for m, u in rows], total


def get_member_with_user(
    db: Session, workspace_id: int, user_id: int
) -> tuple[WorkspaceMember, User] | None:
    """Return (membership, user) for a specific workspace member, if present."""
    row = db.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    ).one_or_none()
    if row is None:
        return None
    return row[0], row[1]


def add_member(
    db: Session,
    *,
    workspace_id: int,
    user_id: int,
    role: str,
    actor_id: int | None = None,
) -> WorkspaceMember:
    """Insert a new workspace membership inside a transaction."""
    membership = WorkspaceMember(workspace_id=workspace_id, user_id=user_id, role=role)
    try:
        db.add(membership)
        db.flush()
        activity_repository.record_activity(
            db,
            actor_id=actor_id,
            workspace_id=workspace_id,
            action="member.added",
            entity_type="workspace_member",
            entity_id=membership.id,
            metadata={"member_user_id": user_id, "role": role},
            commit=False,
        )
        db.commit()
        db.refresh(membership)
        return membership
    except Exception:
        db.rollback()
        raise


def update_member_role(
    db: Session,
    membership: WorkspaceMember,
    *,
    role: str,
    actor_id: int | None = None,
) -> WorkspaceMember:
    """Update a member's workspace-scoped role inside a transaction."""
    try:
        previous_role = membership.role
        membership.role = role
        activity_repository.record_activity(
            db,
            actor_id=actor_id,
            workspace_id=membership.workspace_id,
            action="member.role_updated",
            entity_type="workspace_member",
            entity_id=membership.id,
            metadata={
                "member_user_id": membership.user_id,
                "previous_role": previous_role,
                "role": role,
            },
            commit=False,
        )
        db.commit()
        db.refresh(membership)
        return membership
    except Exception:
        db.rollback()
        raise


def remove_member(
    db: Session,
    membership: WorkspaceMember,
    *,
    actor_id: int | None = None,
) -> None:
    """Delete a workspace membership inside a transaction."""
    try:
        member_id = membership.id
        ws_id = membership.workspace_id
        member_user_id = membership.user_id
        db.delete(membership)
        activity_repository.record_activity(
            db,
            actor_id=actor_id,
            workspace_id=ws_id,
            action="member.removed",
            entity_type="workspace_member",
            entity_id=member_id,
            metadata={"member_user_id": member_user_id},
            commit=False,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
