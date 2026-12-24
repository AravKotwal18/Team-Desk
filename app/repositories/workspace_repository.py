"""Database repository for Workspace persistence and access queries."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.enums import Role
from app.models.workspace import Workspace, WorkspaceMember
from app.repositories import activity_repository


def get_workspace_by_id(db: Session, workspace_id: int) -> Workspace | None:
    """Return a workspace by primary key, or None if not found."""
    return db.execute(
        select(Workspace).where(Workspace.id == workspace_id)
    ).scalar_one_or_none()


def get_membership(
    db: Session, workspace_id: int, user_id: int
) -> WorkspaceMember | None:
    """Return the WorkspaceMember row for (workspace_id, user_id), if any."""
    return db.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user_id,
        )
    ).scalar_one_or_none()


def list_accessible_workspaces(
    db: Session,
    *,
    user_id: int,
    limit: int,
    offset: int,
) -> tuple[list[Workspace], int]:
    """Return (items, total) for workspaces owned by or shared with user_id."""
    member_ws_ids = select(WorkspaceMember.workspace_id).where(
        WorkspaceMember.user_id == user_id
    )
    condition = or_(
        Workspace.owner_id == user_id,
        Workspace.id.in_(member_ws_ids),
    )

    total = int(
        db.execute(select(func.count(Workspace.id)).where(condition)).scalar_one()
    )
    items = list(
        db.execute(
            select(Workspace)
            .where(condition)
            .order_by(Workspace.created_at.desc(), Workspace.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return items, total


def create_workspace_with_owner(
    db: Session,
    *,
    name: str,
    description: str | None,
    owner_id: int,
) -> Workspace:
    """Atomically create a workspace and its owner ADMIN membership."""
    workspace = Workspace(name=name, description=description, owner_id=owner_id)
    try:
        db.add(workspace)
        db.flush()
        owner_membership = WorkspaceMember(
            workspace_id=workspace.id,
            user_id=owner_id,
            role=Role.ADMIN.value,
        )
        db.add(owner_membership)
        activity_repository.record_activity(
            db,
            actor_id=owner_id,
            workspace_id=workspace.id,
            action="workspace.created",
            entity_type="workspace",
            entity_id=workspace.id,
            metadata={"name": workspace.name},
            commit=False,
        )
        db.commit()
        db.refresh(workspace)
        return workspace
    except Exception:
        db.rollback()
        raise


def update_workspace(
    db: Session,
    workspace: Workspace,
    *,
    updates: dict[str, object],
    actor_id: int | None = None,
) -> Workspace:
    """Apply validated partial updates to a workspace inside a transaction."""
    try:
        for field, value in updates.items():
            setattr(workspace, field, value)
        activity_repository.record_activity(
            db,
            actor_id=actor_id,
            workspace_id=workspace.id,
            action="workspace.updated",
            entity_type="workspace",
            entity_id=workspace.id,
            metadata={"fields": sorted(updates.keys())},
            commit=False,
        )
        db.commit()
        db.refresh(workspace)
        return workspace
    except Exception:
        db.rollback()
        raise


def delete_workspace(
    db: Session, workspace: Workspace, *, actor_id: int | None = None
) -> None:
    """Delete a workspace and cascade dependent records inside a transaction."""
    try:
        ws_id = workspace.id
        ws_name = workspace.name
        db.delete(workspace)
        db.flush()
        # Store workspace_id=None so the deletion audit record survives ON DELETE CASCADE.
        activity_repository.record_activity(
            db,
            actor_id=actor_id,
            workspace_id=None,
            action="workspace.deleted",
            entity_type="workspace",
            entity_id=ws_id,
            metadata={"name": ws_name},
            commit=False,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
