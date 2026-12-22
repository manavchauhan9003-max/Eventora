"""A beat every minute. If this stops, the status endpoint shows the background jobs as stale."""
from app.services import system_status_service
from app.tasks.celery_app import celery_app


@celery_app.task(name="system.heartbeat")
def heartbeat() -> bool:
    return system_status_service.record_heartbeat()