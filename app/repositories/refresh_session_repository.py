import uuid
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.refresh_session import RefreshSession


def add(db: Session, refresh_session: RefreshSession) -> RefreshSession:
    db.add(refresh_session)
    db.flush()
    return refresh_session


def get_by_hash_for_update(db: Session, token_hash: str) -> RefreshSession | None:
    """Fetch and row-lock the session so concurrent refreshes are serialized."""
    return db.scalar(
        select(RefreshSession)
        .where(RefreshSession.token_hash == token_hash)
        .with_for_update()
    )


def revoke_family(db: Session, family_id: uuid.UUID, now: datetime) -> None:
    """Revoke every still-active session in a family."""
    db.execute(
        update(RefreshSession)
        .where(
            RefreshSession.family_id == family_id,
            RefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )

def delete_expired_before(db: Session, cutoff: datetime) -> int:
    """Remove sessions that expired long ago. The caller commits."""
    return db.execute(delete(RefreshSession).where(RefreshSession.expires_at < cutoff)).rowcount

def revoke_all_for_user(db: Session, user_id: int, now: datetime) -> None:
    """Revoke every active refresh session belonging to a user."""
    db.execute(
        update(RefreshSession)
        .where(
            RefreshSession.user_id == user_id,
            RefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )