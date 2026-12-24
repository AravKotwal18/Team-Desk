"""Tests for SQLAlchemy ORM models, constraints, relationships, and Alembic migrations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.core.database import Base, create_db_engine
from app.models import (
    ActivityLog,
    RevokedToken,
    Role,
    Task,
    TaskPriority,
    TaskStatus,
    User,
    Workspace,
    WorkspaceMember,
)

EXPECTED_TABLES = {
    "users",
    "workspaces",
    "workspace_members",
    "tasks",
    "activity_logs",
    "revoked_tokens",
}


@pytest.fixture
def db_session(tmp_path: Path) -> Session:
    """Create an isolated temporary SQLite database session with FK enforcement."""
    db_file = tmp_path / "models_test.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _make_user(email: str, role: str = Role.MEMBER.value) -> User:
    return User(
        name="Test User",
        email=email,
        password_hash="$2b$12$syntheticHashedValueForTestingOnly0000000000000000000000",
        role=role,
        is_active=True,
    )


def test_user_workspace_task_and_activity_relationships(db_session: Session) -> None:
    owner = _make_user("owner@example.test", role=Role.ADMIN.value)
    member = _make_user("member@example.test", role=Role.MEMBER.value)
    db_session.add_all([owner, member])
    db_session.flush()

    ws = Workspace(name="Engineering", description="Core backend", owner_id=owner.id)
    db_session.add(ws)
    db_session.flush()

    m1 = WorkspaceMember(workspace_id=ws.id, user_id=owner.id, role=Role.ADMIN.value)
    m2 = WorkspaceMember(workspace_id=ws.id, user_id=member.id, role=Role.MEMBER.value)
    task = Task(
        title="Write migrations",
        description="Initial Alembic schema",
        status=TaskStatus.IN_PROGRESS.value,
        priority=TaskPriority.HIGH.value,
        due_date=datetime.now(timezone.utc) + timedelta(days=3),
        workspace_id=ws.id,
        assignee_id=member.id,
        creator_id=owner.id,
    )
    log = ActivityLog(
        actor_id=owner.id,
        workspace_id=ws.id,
        action="task.created",
        entity_type="task",
        entity_id=None,
        metadata_json={"title": "Write migrations"},
    )
    db_session.add_all([m1, m2, task, log])
    db_session.commit()

    db_session.refresh(ws)
    assert ws.owner.email == "owner@example.test"
    assert len(ws.members) == 2
    assert len(ws.tasks) == 1
    assert ws.tasks[0].assignee.email == "member@example.test"
    assert ws.tasks[0].creator.email == "owner@example.test"
    assert len(ws.activity_logs) == 1
    assert ws.activity_logs[0].metadata_json == {"title": "Write migrations"}


def test_user_email_uniqueness_enforced(db_session: Session) -> None:
    db_session.add(_make_user("dup@example.test"))
    db_session.commit()

    db_session.add(_make_user("dup@example.test"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_duplicate_workspace_membership_prevented(db_session: Session) -> None:
    user = _make_user("u@example.test")
    db_session.add(user)
    db_session.flush()

    ws = Workspace(name="Ops", owner_id=user.id)
    db_session.add(ws)
    db_session.flush()

    db_session.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role=Role.ADMIN.value))
    db_session.commit()

    db_session.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role=Role.MEMBER.value))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_foreign_key_enforcement_rejects_invalid_workspace_owner(db_session: Session) -> None:
    bad_ws = Workspace(name="Orphan", owner_id=99999)
    db_session.add(bad_ws)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_check_constraints_reject_invalid_role_status_priority(db_session: Session) -> None:
    bad_user = _make_user("badrole@example.test", role="SUPERADMIN")
    db_session.add(bad_user)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    owner = _make_user("valid@example.test")
    db_session.add(owner)
    db_session.flush()
    ws = Workspace(name="QA", owner_id=owner.id)
    db_session.add(ws)
    db_session.flush()

    bad_task = Task(
        title="Bad status",
        status="ARCHIVED",
        priority=TaskPriority.LOW.value,
        workspace_id=ws.id,
        creator_id=owner.id,
    )
    db_session.add(bad_task)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_revoked_token_uniqueness_enforced(db_session: Session) -> None:
    exp = datetime.now(timezone.utc) + timedelta(hours=1)
    db_session.add(RevokedToken(token_jti="jti-unique-123", expires_at=exp))
    db_session.commit()

    db_session.add(RevokedToken(token_jti="jti-unique-123", expires_at=exp))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_alembic_upgrade_downgrade_upgrade(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    project_root = Path(__file__).resolve().parent.parent
    alembic_cfg = Config(str(project_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(project_root / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(alembic_cfg, "head")
    engine = create_db_engine(db_url)
    tables_up = set(inspect(engine).get_table_names())
    assert EXPECTED_TABLES.issubset(tables_up)
    task_indexes = {idx["name"] for idx in inspect(engine).get_indexes("tasks")}
    assert "ix_tasks_workspace_id" in task_indexes
    assert "ix_tasks_status" in task_indexes
    engine.dispose()

    command.downgrade(alembic_cfg, "base")
    engine = create_db_engine(db_url)
    tables_down = set(inspect(engine).get_table_names())
    assert EXPECTED_TABLES.isdisjoint(tables_down)
    engine.dispose()

    command.upgrade(alembic_cfg, "head")
    engine = create_db_engine(db_url)
    tables_reup = set(inspect(engine).get_table_names())
    assert EXPECTED_TABLES.issubset(tables_reup)
    engine.dispose()
