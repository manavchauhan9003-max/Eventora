"""Periodic housekeeping. Every task is safe to run twice or at the same time."""
import logging
from datetime import UTC, datetime, timedelta

from app.database.session import SessionLocal
from app.repositories import event_repository, oauth_repository, outbox_repository, refresh_session_repository
from app.services import booking_service, refund_service
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

SESSION_RETENTION = timedelta(days=30)  # kept after expiry, for investigating problems
# Must stay longer than the largest reminder offset (30 days), or a reminder could be sent twice.
OUTBOX_RETENTION = timedelta(days=90)

@celery_app.task(name="cleanup.expire_holds")
def expire_holds() -> int:
    with SessionLocal() as db:
        released = booking_service.expire_stale_bookings(db)
    logger.info("Released %s expired booking(s)", released)
    return released


@celery_app.task(name="cleanup.process_refunds")
def process_refunds() -> None:
    refund_service.process_pending_refunds_task()  # opens its own session, never raises


@celery_app.task(name="cleanup.complete_events")
def complete_events() -> int:
    with SessionLocal() as db:
        count = event_repository.complete_ended(db, datetime.now(UTC))
        db.commit()
    logger.info("Marked %s event(s) completed", count)
    return count


@celery_app.task(name="cleanup.purge_sessions")
def purge_sessions() -> int:
    with SessionLocal() as db:
        count = refresh_session_repository.delete_expired_before(
            db, datetime.now(UTC) - SESSION_RETENTION
        )
        db.commit()
    logger.info("Deleted %s old refresh session(s)", count)
    return count

@celery_app.task(name="cleanup.purge_outbox")
def purge_outbox() -> int:
    with SessionLocal() as db:
        count = outbox_repository.delete_finished_before(db, datetime.now(UTC) - OUTBOX_RETENTION)
        db.commit()
    logger.info("Deleted %s old outbox row(s)", count)
    return count


@celery_app.task(name="cleanup.purge_oauth_flows")
def purge_oauth_flows() -> int:
    with SessionLocal() as db:
        count = oauth_repository.delete_expired_flows_before(db, datetime.now(UTC))
        db.commit()
    logger.info("Deleted %s expired OAuth flow(s)", count)
    return count