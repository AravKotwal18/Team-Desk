"""Domain enums shared across TeamDesk ORM models."""

from __future__ import annotations

from enum import Enum


class Role(str, Enum):
    """Supported user and workspace membership roles."""

    ADMIN = "ADMIN"
    MEMBER = "MEMBER"


class TaskStatus(str, Enum):
    """Lifecycle states for a workspace task."""

    TODO = "TODO"
    IN_PROGRESS = "IN_PROGRESS"
    IN_REVIEW = "IN_REVIEW"
    DONE = "DONE"


class TaskPriority(str, Enum):
    """Priority levels for a workspace task."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    URGENT = "URGENT"
