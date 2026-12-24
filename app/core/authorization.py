"""Centralized server-side Role-Based Access Control (RBAC) policy and dependencies."""

from __future__ import annotations

from collections.abc import Callable, Collection

from fastapi import Depends

from app.api.dependencies import get_current_active_user
from app.core.exceptions import ForbiddenError
from app.models.enums import Role
from app.models.user import User

VALID_ROLE_VALUES: frozenset[str] = frozenset(role.value for role in Role)


def _normalize_role(role: Role | str | None) -> str | None:
    if role is None:
        return None
    raw = role.value if isinstance(role, Role) else str(role)
    normalized = raw.strip().upper()
    if normalized not in VALID_ROLE_VALUES:
        return None
    return normalized


def has_required_role(
    user_role: Role | str | None,
    allowed_roles: Collection[Role | str],
) -> bool:
    """Evaluate role membership with strict default-deny semantics.

    Returns False when the user role is missing, unrecognized, or not in the
    normalized allowed set.
    """
    normalized_user = _normalize_role(user_role)
    if normalized_user is None:
        return False
    normalized_allowed = {
        r for item in allowed_roles if (r := _normalize_role(item)) is not None
    }
    if not normalized_allowed:
        return False
    return normalized_user in normalized_allowed


def require_roles(*allowed_roles: Role | str) -> Callable[..., User]:
    """Return a FastAPI dependency enforcing server-side role checks.

    Always reads ``role`` from the authenticated database ``User`` resolved by
    ``get_current_active_user`` — never from JWT claims or client payloads.
    """
    normalized_allowed = tuple(
        r for item in allowed_roles if (r := _normalize_role(item)) is not None
    )

    def _dependency(current_user: User = Depends(get_current_active_user)) -> User:
        if not has_required_role(current_user.role, normalized_allowed):
            raise ForbiddenError("You do not have permission to perform this action.")
        return current_user

    return _dependency


require_admin: Callable[..., User] = require_roles(Role.ADMIN)
