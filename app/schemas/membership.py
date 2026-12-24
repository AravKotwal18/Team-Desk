"""Pydantic v2 schemas for workspace membership management."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, field_validator

from app.models.enums import Role


class MembershipAddRequest(BaseModel):
    """Payload to add an existing user to a workspace by email.

    Extra fields (such as ``user_id`` or ``workspace_id``) are forbidden.
    """

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: Role = Role.MEMBER

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class MembershipUpdateRequest(BaseModel):
    """Payload to update a workspace member's workspace-scoped role."""

    model_config = ConfigDict(extra="forbid")

    role: Role


class MembershipResponse(BaseModel):
    """Safe representation of a workspace member."""

    id: int
    workspace_id: int
    user_id: int
    user_name: str
    user_email: str
    role: str
    joined_at: datetime


class MembershipListResponse(BaseModel):
    """Paginated list of workspace members."""

    items: list[MembershipResponse]
    total: int
    limit: int
    offset: int
