"""Beat runs this every few minutes."""
import logging
from datetime import UTC, datetime

from app.database.session import SessionLocal
from app.services import reminder_service
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="reminders.queue_due")
def queue_due() -> int:
    with SessionLocal() as db:
        count = reminder_service.queue_due_reminders(db, datetime.now(UTC))
    logger.info("%s customer reminder(s) are due", count)
    return count