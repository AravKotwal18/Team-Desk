"""Service layer for recording and reading workspace activity logs."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models.activity_log import ActivityLog
from app.models.user import User
from app.repositories import activity_repository
from app.services.workspace_service import _require_accessible_workspace


def log_activity(
    db: Session,
    *,
    actor_id: int | None,
    workspace_id: int | None,
    action: str,
    entity_type: str,
    entity_id: int | None = None,
    metadata: dict[str, Any] | None = None,
    commit: bool = False,
) -> ActivityLog:
    """Record a sanitized audit event (defaults to participating in active transaction)."""
    return activity_repository.record_activity(
        db,
        actor_id=actor_id,
        workspace_id=workspace_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata=metadata,
        commit=commit,
    )


def list_workspace_activities(
    db: Session,
    workspace_id: int,
    *,
    current_user: User,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[ActivityLog], int]:
    """Return newest-first activity history for an accessible workspace.

    Uses the existing workspace isolation policy: non-existent or inaccessible
    workspaces (including global ADMIN without membership) return 404.
    """
    _require_accessible_workspace(db, workspace_id, current_user)
    return activity_repository.list_workspace_activities(
        db, workspace_id=workspace_id, limit=limit, offset=offset
    )


def list_global_activities(
    db: Session,
    *,
    action: str | None = None,
    actor_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[ActivityLog], int]:
    """Return paginated system-level audit events (workspace_id IS NULL)."""
    return activity_repository.list_global_activities(
        db, action=action, actor_id=actor_id, limit=limit, offset=offset
    )
