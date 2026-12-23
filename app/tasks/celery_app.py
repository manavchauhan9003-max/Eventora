"""The Celery application: broker, safety limits and the periodic schedule.

Start from the project root:
    celery -A app.tasks.celery_app worker --pool=solo --loglevel=info   (Windows)
    celery -A app.tasks.celery_app beat --loglevel=info                  (run only ONE)
"""
import logging

from celery import Celery
from celery.signals import setup_logging, task_failure, task_postrun, task_prerun

import app.models  # noqa: F401  (a worker must know every table before it queries)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.request_context import request_id_var

settings = get_settings()

celery_app = Celery(
    "eventora",
    broker=settings.celery_broker_url,
    include=[
        "app.tasks.email_tasks",
        "app.tasks.cleanup_tasks",
        "app.tasks.reminder_tasks",
        "app.tasks.system_tasks",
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
    "worker-heartbeat": _every("system.heartbeat", 60),
    "queue-event-reminders": _every("reminders.queue_due", 300),
    "dispatch-email-outbox": _every("email.dispatch_outbox", 10),
    "expire-booking-holds": _every("cleanup.expire_holds", 60),
    "process-pending-refunds": _every("cleanup.process_refunds", 300),
    "complete-ended-events": _every("cleanup.complete_events", 600),
    "purge-old-refresh-sessions": _every("cleanup.purge_sessions", 86_400),
    "purge-old-outbox-rows": _every("cleanup.purge_outbox", 86_400),
    "purge-expired-oauth-flows": _every("cleanup.purge_oauth_flows", 3_600),
}


# ---- logging: the worker uses the same format as the API, and a task's ID is its correlation ID
@setup_logging.connect
def _configure_worker_logging(loglevel=None, **kwargs) -> None:
    configure_logging(loglevel)


_task_tokens: dict[str, object] = {}


@task_prerun.connect
def _bind_task_id(task_id=None, **kwargs) -> None:
    _task_tokens[task_id] = request_id_var.set(task_id)


@task_postrun.connect
def _release_task_id(task_id=None, **kwargs) -> None:
    token = _task_tokens.pop(task_id, None)
    if token is not None:
        request_id_var.reset(token)


@task_failure.connect
def _log_task_failure(sender=None, exception=None, **kwargs) -> None:
    logging.getLogger("app.tasks").error(
        "Task %s failed (%s)", getattr(sender, "name", "?"), type(exception).__name__
    )