"""The Celery application: broker, safety limits and the periodic schedule.

Start from the project root:
    celery -A app.tasks.celery_app worker --pool=solo --loglevel=info   (Windows)
    celery -A app.tasks.celery_app beat --loglevel=info                  (run only ONE)
"""
from celery import Celery

import app.models  # noqa: F401  (a worker must know every table before it queries)
from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "eventora",
    broker=settings.celery_broker_url,
    include=[
        "app.tasks.email_tasks",
        "app.tasks.cleanup_tasks",
        "app.tasks.reminder_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],          # never unpickle anything from the broker
    task_ignore_result=True,          # results live in PostgreSQL, not in Redis
    task_acks_late=True,              # remove from the queue only after the task finished
    task_reject_on_worker_lost=True,  # a killed worker's task goes back to the queue
    worker_prefetch_multiplier=1,     # do not hoard tasks
    task_soft_time_limit=60,          # raises inside the task (prefork pool only)
    task_time_limit=90,               # kills it (prefork pool only)
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 3600},
    timezone="UTC",
    enable_utc=True,
)


def _every(task: str, seconds: int) -> dict:
    # "expires": if no worker is running, old copies are dropped instead of piling up.
    return {"task": task, "schedule": seconds, "options": {"expires": seconds}}


celery_app.conf.beat_schedule = {
    "dispatch-email-outbox": _every("email.dispatch_outbox", 10),
    "expire-booking-holds": _every("cleanup.expire_holds", 60),
    "process-pending-refunds": _every("cleanup.process_refunds", 300),
    "complete-ended-events": _every("cleanup.complete_events", 600),
    "purge-old-refresh-sessions": _every("cleanup.purge_sessions", 86_400),
    "queue-event-reminders": _every("reminders.queue_due", 300),
}