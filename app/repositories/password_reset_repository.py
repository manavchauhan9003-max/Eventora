
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.password_reset_token import PasswordResetToken


def add(db: Session, token: PasswordResetToken) -> PasswordResetToken:
    db.add(token)
    db.flush()
    return token


def get_by_hash_for_update(
    db: Session,
    token_hash: str,
) -> PasswordResetToken | None:
    """Fetch and lock a reset token to prevent concurrent reuse."""
    return db.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == token_hash)
        .with_for_update()
    )


def invalidate_active_for_user(
    db: Session,
    user_id: int,
    now: datetime,
) -> None:
    """Invalidate every unused reset token belonging to this user."""
    db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user_id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=now)
    )


def mark_used(token: PasswordResetToken, now: datetime) -> None:
    token.used_at = now
