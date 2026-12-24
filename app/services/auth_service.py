"""Business logic for user registration and authentication."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import ConflictError, UnauthorizedError
from app.core.security import create_access_token, hash_password, verify_password
from app.models.enums import Role
from app.models.user import User
from app.repositories import activity_repository, token_repository, user_repository
from app.schemas.auth import UserLoginRequest, UserRegisterRequest

logger = logging.getLogger(__name__)

_INVALID_CREDENTIALS_MSG = "Invalid email or password."


def register_user(db: Session, payload: UserRegisterRequest) -> User:
    """Register a new user with default role MEMBER."""
    normalized_email = str(payload.email).strip().lower()
    existing = user_repository.get_user_by_email(db, normalized_email)
    if existing is not None:
        raise ConflictError("An account with this email already exists.")

    password_hash = hash_password(payload.password)
    try:
        user = user_repository.create_user(
            db,
            name=payload.name,
            email=normalized_email,
            password_hash=password_hash,
            role=Role.MEMBER.value,
            commit=False,
        )
        activity_repository.record_activity(
            db,
            actor_id=user.id,
            workspace_id=None,
            action="user.registered",
            entity_type="user",
            entity_id=user.id,
            metadata={"role": user.role},
            commit=False,
        )
        db.commit()
        db.refresh(user)
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("An account with this email already exists.") from exc

    logger.info("Registered user id=%d role=%s", user.id, user.role)
    return user


def authenticate_user(
    db: Session,
    payload: UserLoginRequest,
    *,
    settings: Settings,
) -> tuple[User, str, datetime]:
    """Authenticate credentials and return ``(user, access_token, expires_at)``.

    Uses a consistent 401 message for unknown emails, wrong passwords, and
    inactive accounts to prevent email enumeration.
    """
    normalized_email = str(payload.email).strip().lower()
    user = user_repository.get_user_by_email(db, normalized_email)
    if user is None:
        raise UnauthorizedError(_INVALID_CREDENTIALS_MSG)

    if not verify_password(payload.password, user.password_hash):
        logger.warning("Failed login attempt for user_id=%d", user.id)
        raise UnauthorizedError(_INVALID_CREDENTIALS_MSG)

    if not user.is_active:
        logger.warning("Rejected login for inactive user_id=%d", user.id)
        raise UnauthorizedError(_INVALID_CREDENTIALS_MSG)

    token, _jti, expires_at = create_access_token(str(user.id), settings=settings)
    activity_repository.record_activity(
        db,
        actor_id=user.id,
        workspace_id=None,
        action="user.login",
        entity_type="user",
        entity_id=user.id,
        metadata={"method": "password"},
        commit=True,
    )
    logger.info("Authenticated user id=%d", user.id)
    return user, token, expires_at


def logout_token(db: Session, *, token_payload: dict[str, Any]) -> datetime:
    """Persist revocation for a validated JWT payload and return revoked_at timestamp."""
    jti = str(token_payload["jti"])
    exp_claim = token_payload["exp"]
    try:
        expires_at = datetime.fromtimestamp(float(exp_claim), tz=timezone.utc)
    except (ValueError, TypeError, OverflowError) as exc:
        raise UnauthorizedError("Invalid authentication token expiration.") from exc

    record = token_repository.revoke_token(db, token_jti=jti, expires_at=expires_at)
    logger.info("Revoked JWT token for user_sub=%s", token_payload.get("sub"))
    return record.revoked_at
