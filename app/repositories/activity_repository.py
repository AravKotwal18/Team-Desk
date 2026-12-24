"""Database repository for immutable ActivityLog persistence and queries."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.activity_log import ActivityLog

_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "jwt",
    "authorization",
    "hash",
    "credential",
)


def sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any] | None:
    """Drop any keys that could accidentally contain secrets or credentials."""
    if not metadata:
        return None
    cleaned: dict[str, Any] = {}
    for key, value in metadata.items():
        lower_key = str(key).lower()
        if any(tok in lower_key for tok in _SENSITIVE_KEY_TOKENS):
            continue
        if isinstance(value, dict):
            cleaned[key] = sanitize_metadata(value)
        else:
            cleaned[key] = value
    return cleaned or None


def record_activity(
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
    """Create an ActivityLog entry inside the caller's transaction by default."""
    entry = ActivityLog(
        actor_id=actor_id,
        workspace_id=workspace_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        metadata_json=sanitize_metadata(metadata),
    )
    db.add(entry)
    if commit:
        try:
            db.commit()
            db.refresh(entry)
        except Exception:
            db.rollback()
            raise
    return entry


def list_workspace_activities(
    db: Session,
    *,
    workspace_id: int,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[ActivityLog], int]:
    """Return paginated activity logs for a single workspace, newest first."""
    total = int(
        db.execute(
            select(func.count(ActivityLog.id)).where(
                ActivityLog.workspace_id == workspace_id
            )
        ).scalar_one()
    )
    items = list(
        db.execute(
            select(ActivityLog)
            .where(ActivityLog.workspace_id == workspace_id)
            .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return items, total


def list_global_activities(
    db: Session,
    *,
    action: str | None = None,
    actor_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[ActivityLog], int]:
    """Return paginated system-level audit events (workspace_id IS NULL), newest first.

    Strictly scoped to ``workspace_id IS NULL`` so global ADMIN users cannot
    bypass workspace isolation to inspect private workspace events.
    """
    conditions = [ActivityLog.workspace_id.is_(None)]
    if action is not None:
        conditions.append(ActivityLog.action == action)
    if actor_id is not None:
        conditions.append(ActivityLog.actor_id == actor_id)

    total = int(
        db.execute(select(func.count(ActivityLog.id)).where(*conditions)).scalar_one()
    )
    items = list(
        db.execute(
            select(ActivityLog)
            .where(*conditions)
            .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return items, total
