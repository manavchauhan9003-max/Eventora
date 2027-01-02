"""Runs the periodic jobs inside the API process, for hosts without Celery worker and beat."""
import asyncio
import logging
import time

from app.database.session import SessionLocal
from app.services import notification_service
from app.tasks import cleanup_tasks, reminder_tasks

logger = logging.getLogger(__name__)

TICK_SECONDS = 15


def _send_emails() -> None:
    notification_service.dispatch_due(SessionLocal)


# (job, seconds between runs). Every job is safe to run twice or at the same time.
JOBS = (
    (cleanup_tasks.expire_holds, TICK_SECONDS),
    (reminder_tasks.queue_due, 300),
    (_send_emails, TICK_SECONDS),
    (cleanup_tasks.process_refunds, 300),
    (cleanup_tasks.complete_events, 600),
    (cleanup_tasks.purge_sessions, 86_400),
    (cleanup_tasks.purge_outbox, 86_400),
    (cleanup_tasks.purge_oauth_flows, 3_600),
)


def run_due(next_run: dict, now: float) -> None:
    """Run every job whose time has come. One failing job never stops the others."""
    for job, every in JOBS:
        if now < next_run.get(job, 0):
            continue
        next_run[job] = now + every
        try:
            job()
        except Exception as exc:
            logger.warning("Background job %s failed (%s)", job.__name__, type(exc).__name__)


async def run_forever() -> None:
    next_run: dict = {}  # empty: everything runs once right after startup
    while True:
        await asyncio.to_thread(run_due, next_run, time.monotonic())
        await asyncio.sleep(TICK_SECONDS)