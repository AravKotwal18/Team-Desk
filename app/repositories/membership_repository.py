"""Database repository for WorkspaceMember persistence."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.user import User
from app.models.workspace import WorkspaceMember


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
    db: Session, *, workspace_id: int, user_id: int, role: str
) -> WorkspaceMember:
    """Insert a new workspace membership inside a transaction."""
    membership = WorkspaceMember(workspace_id=workspace_id, user_id=user_id, role=role)
    try:
        db.add(membership)
        db.commit()
        db.refresh(membership)
        return membership
    except Exception:
        db.rollback()
        raise


def update_member_role(
    db: Session, membership: WorkspaceMember, *, role: str
) -> WorkspaceMember:
    """Update a member's workspace-scoped role inside a transaction."""
    try:
        membership.role = role
        db.commit()
        db.refresh(membership)
        return membership
    except Exception:
        db.rollback()
        raise


def remove_member(db: Session, membership: WorkspaceMember) -> None:
    """Delete a workspace membership inside a transaction."""
    try:
        db.delete(membership)
        db.commit()
    except Exception:
        db.rollback()
        raise
