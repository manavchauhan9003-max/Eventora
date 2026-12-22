"""What an operator needs to know: are the background pieces alive and keeping up?"""
from datetime import UTC, datetime, timedelta

import redis
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.redis_client import get_redis
from app.models.outbox import NotificationOutbox, OutboxStatus

HEARTBEAT_KEY = "eventora:heartbeat:worker"
HEARTBEAT_EVERY = 60          # seconds between beats
HEARTBEAT_STALE_AFTER = 180   # three missed beats
OVERDUE_AFTER = timedelta(minutes=10)


def record_heartbeat() -> bool:
    """Called by a Celery task: it only runs if beat AND a worker are both alive."""
    client = get_redis()
    if client is None:
        return False
    try:
        client.set(HEARTBEAT_KEY, datetime.now(UTC).isoformat(), ex=HEARTBEAT_STALE_AFTER * 2)
    except redis.RedisError:
        return False
    return True


def _redis_status() -> str:
    if not get_settings().redis_enabled:
        return "disabled"
    client = get_redis()
    if client is None:
        return "down"
    try:
        client.ping()
    except redis.RedisError:
        return "down"
    return "up"


def _background_jobs() -> dict:
    client = get_redis()
    value = None
    if client is not None:
        try:
            value = client.get(HEARTBEAT_KEY)
        except redis.RedisError:
            pass
    if value is None:
        return {"status": "unknown", "heartbeat_age_seconds": None}
    age = int((datetime.now(UTC) - datetime.fromisoformat(value)).total_seconds())
    return {
        "status": "ok" if age <= HEARTBEAT_STALE_AFTER else "stale",
        "heartbeat_age_seconds": age,
    }


def _outbox(db: Session) -> dict:
    now = datetime.now(UTC)
    pending = NotificationOutbox.status == OutboxStatus.PENDING
    row = db.execute(
        select(
            func.count().filter(pending),
            func.count().filter(pending, NotificationOutbox.next_attempt_at < now - OVERDUE_AFTER),
            func.count().filter(NotificationOutbox.status == OutboxStatus.FAILED),
            func.min(NotificationOutbox.created_at).filter(pending),
        )
    ).one()
    return {
        "pending": row[0],
        "overdue": row[1],
        "failed": row[2],
        "oldest_pending_age_seconds": int((now - row[3]).total_seconds()) if row[3] else None,
    }


def snapshot(db: Session) -> dict:
    db.execute(text("SELECT 1"))
    return {
        "database": "up",
        "redis": _redis_status(),
        "background_jobs": _background_jobs(),
        "email_outbox": _outbox(db),
    }