"""Pydantic v2 schemas for read-only workspace activity logs."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ActivityResponse(BaseModel):
    """Safe read-only representation of an activity log record."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    actor_id: int | None
    workspace_id: int | None
    action: str
    entity_type: str
    entity_id: int | None
    metadata: dict[str, Any] | None = Field(default=None, alias="metadata_json")
    created_at: datetime


class ActivityListResponse(BaseModel):
    """Paginated list of workspace activity records ordered newest first."""

    items: list[ActivityResponse]
    total: int
    limit: int
    offset: int
