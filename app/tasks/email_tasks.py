"""Delivers the emails waiting in the outbox. Beat runs this every few seconds."""
import logging

from app.database.session import SessionLocal
from app.services import notification_service
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="email.dispatch_outbox")
def dispatch_outbox() -> dict:
    counts = dict(notification_service.dispatch_due(SessionLocal))
    if counts:
        logger.info("Outbox: %s", counts)
    return counts