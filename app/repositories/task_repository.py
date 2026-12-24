"""Database repository for workspace-scoped Task persistence."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.task import Task


def get_task_in_workspace(
    db: Session, workspace_id: int, task_id: int
) -> Task | None:
    """Return a task belonging to workspace_id, or None if not found."""
    return db.execute(
        select(Task).where(Task.id == task_id, Task.workspace_id == workspace_id)
    ).scalar_one_or_none()


def list_workspace_tasks(
    db: Session,
    *,
    workspace_id: int,
    status: str | None = None,
    priority: str | None = None,
    assignee_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Task], int]:
    """Return paginated tasks in a single workspace with optional filters."""
    conditions = [Task.workspace_id == workspace_id]
    if status is not None:
        conditions.append(Task.status == status)
    if priority is not None:
        conditions.append(Task.priority == priority)
    if assignee_id is not None:
        conditions.append(Task.assignee_id == assignee_id)

    total = int(
        db.execute(select(func.count(Task.id)).where(*conditions)).scalar_one()
    )
    items = list(
        db.execute(
            select(Task)
            .where(*conditions)
            .order_by(Task.created_at.desc(), Task.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return items, total


def create_task(
    db: Session,
    *,
    workspace_id: int,
    creator_id: int,
    title: str,
    description: str | None,
    status: str,
    priority: str,
    due_date: datetime | None,
    assignee_id: int | None,
) -> Task:
    """Create a task inside a transaction."""
    task = Task(
        workspace_id=workspace_id,
        creator_id=creator_id,
        title=title,
        description=description,
        status=status,
        priority=priority,
        due_date=due_date,
        assignee_id=assignee_id,
    )
    try:
        db.add(task)
        db.commit()
        db.refresh(task)
        return task
    except Exception:
        db.rollback()
        raise


def update_task(db: Session, task: Task, *, updates: dict[str, object]) -> Task:
    """Apply partial updates to a task inside a transaction."""
    try:
        for field, value in updates.items():
            setattr(task, field, value)
        db.commit()
        db.refresh(task)
        return task
    except Exception:
        db.rollback()
        raise


def delete_task(db: Session, task: Task) -> None:
    """Delete a task inside a transaction."""
    try:
        db.delete(task)
        db.commit()
    except Exception:
        db.rollback()
        raise
