"""Database repository for persisted JWT revocation records."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.revoked_token import RevokedToken


def is_token_revoked(db: Session, token_jti: str) -> bool:
    """Return True if the given JWT identifier has been revoked."""
    row = db.execute(
        select(RevokedToken.id).where(RevokedToken.token_jti == token_jti)
    ).scalar_one_or_none()
    return row is not None


def revoke_token(db: Session, *, token_jti: str, expires_at: datetime) -> RevokedToken:
    """Persist a revoked JWT identifier idempotently."""
    existing = db.execute(
        select(RevokedToken).where(RevokedToken.token_jti == token_jti)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    entry = RevokedToken(token_jti=token_jti, expires_at=expires_at)
    db.add(entry)
    try:
        db.commit()
        db.refresh(entry)
        return entry
    except IntegrityError:
        db.rollback()
        existing = db.execute(
            select(RevokedToken).where(RevokedToken.token_jti == token_jti)
        ).scalar_one()
        return existing


def purge_expired_tokens(db: Session, *, now: datetime | None = None) -> int:
    """Delete revocation entries whose JWT expiration timestamp has passed.

    Intended to be invoked explicitly as a maintenance task (not on startup).
    """
    cutoff = now if now is not None else datetime.now(timezone.utc)
    result = db.execute(delete(RevokedToken).where(RevokedToken.expires_at < cutoff))
    db.commit()
    return int(result.rowcount or 0)
