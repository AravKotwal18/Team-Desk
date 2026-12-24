"""Shared FastAPI authentication dependencies with JWT revocation enforcement."""

from __future__ import annotations

from typing import Any

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import UnauthorizedError
from app.core.security import decode_access_token
from app.models.user import User
from app.repositories import token_repository, user_repository

bearer_scheme = HTTPBearer(auto_error=False)


def get_token_payload(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Extract and cryptographically validate a Bearer JWT payload."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedError("Authentication token is required.")
    return decode_access_token(credentials.credentials, settings=settings)


def get_current_user(
    payload: dict[str, Any] = Depends(get_token_payload),
    db: Session = Depends(get_db),
) -> User:
    """Validate token revocation status and resolve the token subject to a User."""
    if token_repository.is_token_revoked(db, str(payload["jti"])):
        raise UnauthorizedError("Access token has been revoked.")

    try:
        user_id = int(payload["sub"])
    except (ValueError, TypeError) as exc:
        raise UnauthorizedError("Invalid authentication token subject.") from exc

    user = user_repository.get_user_by_id(db, user_id)
    if user is None:
        raise UnauthorizedError("Authentication token does not match an existing user.")
    return user


def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Ensure the authenticated user account is currently active."""
    if not current_user.is_active:
        raise UnauthorizedError("Authentication token does not match an active user.")
    return current_user
