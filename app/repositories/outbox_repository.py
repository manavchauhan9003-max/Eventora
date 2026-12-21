from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.outbox import NotificationOutbox, OutboxStatus


def add_once(db: Session, *, email_type: str, dedupe_key: str, user_id: int, context: dict) -> None:
    """Insert unless this fact was already recorded. The caller commits."""
    db.execute(
        pg_insert(NotificationOutbox)
        .values(email_type=email_type, dedupe_key=dedupe_key, user_id=user_id, context=context)
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
    )


def next_due(db: Session, now: datetime) -> NotificationOutbox | None:
    """Lock the oldest due row. SKIP LOCKED: two workers never get the same one."""
    return db.scalar(
        select(NotificationOutbox)
        .where(
            NotificationOutbox.status == OutboxStatus.PENDING,
            NotificationOutbox.next_attempt_at <= now,
        )
        .order_by(NotificationOutbox.next_attempt_at, NotificationOutbox.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )