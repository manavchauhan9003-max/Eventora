from datetime import datetime

from sqlalchemy import delete, select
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

INSERT_CHUNK = 500  # rows per statement: keeps each one a sensible size


def add_many_once(db: Session, rows: list[dict]) -> int:
    """Bulk add_once. Returns how many rows were new. The caller commits.

    Reading the existing keys first means a repeat run writes nothing (and uses up no ids).
    ON CONFLICT stays as the safety net when two processes insert at the same moment."""
    added = 0
    for start in range(0, len(rows), INSERT_CHUNK):
        chunk = rows[start:start + INSERT_CHUNK]
        keys = [row["dedupe_key"] for row in chunk]
        known = set(db.scalars(
            select(NotificationOutbox.dedupe_key).where(NotificationOutbox.dedupe_key.in_(keys))
        ))
        new = [row for row in chunk if row["dedupe_key"] not in known]
        if new:
            db.execute(
                pg_insert(NotificationOutbox)
                .values(new)
                .on_conflict_do_nothing(index_elements=["dedupe_key"])
            )
            added += len(new)
    return added


def delete_finished_before(db: Session, cutoff: datetime) -> int:
    """Remove old sent/skipped rows. Pending and failed rows stay. The caller commits."""
    return db.execute(
        delete(NotificationOutbox).where(
            NotificationOutbox.status.in_([OutboxStatus.SENT, OutboxStatus.SKIPPED]),
            NotificationOutbox.created_at < cutoff,
        )
    ).rowcount
    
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