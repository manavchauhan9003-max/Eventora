"""Tasks are run in-process with .apply(): no broker or worker is needed."""
import uuid
from datetime import UTC, datetime, timedelta


from sqlalchemy import func, select

from app.database.session import SessionLocal, engine
from app.models.booking import Booking, BookingStatus
from app.models.event import Event, EventStatus
from app.models.refresh_session import RefreshSession

from app.tasks import cleanup_tasks, email_tasks
from app.tasks.celery_app import celery_app

def test_only_ended_published_events_are_completed(client, make_event):
    past = datetime.now(UTC) - timedelta(days=2)
    ended = make_event(status=EventStatus.PUBLISHED, start_datetime=past)
    upcoming = make_event(status=EventStatus.PUBLISHED)
    draft = make_event(start_datetime=past)

    assert cleanup_tasks.complete_events.apply().get() == 1
    assert cleanup_tasks.complete_events.apply().get() == 0
    with SessionLocal() as db:
        assert db.get(Event, ended.id).status == EventStatus.COMPLETED
        assert db.get(Event, upcoming.id).status == EventStatus.PUBLISHED
        assert db.get(Event, draft.id).status == EventStatus.DRAFT
    assert client.get(f"/api/v1/events/{ended.id}").status_code == 200  # still public


def test_only_long_expired_sessions_are_purged(make_user):
    user = make_user()
    now = datetime.now(UTC)
    with SessionLocal() as db:
        for n, age in enumerate([timedelta(days=40), timedelta(days=1), -timedelta(days=1)]):
            db.add(RefreshSession(
                user_id=user.id, family_id=uuid.uuid4(), token_hash=str(n) * 64, expires_at=now - age
            ))
        db.commit()

    assert cleanup_tasks.purge_sessions.apply().get() == 1
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(RefreshSession)) == 2


def test_safety_settings_and_schedule():
    conf = celery_app.conf
    assert conf.task_acks_late and conf.task_reject_on_worker_lost
    assert conf.accept_content == ["json"]
    assert 0 < conf.task_soft_time_limit < conf.task_time_limit
    celery_app.loader.import_default_modules()
    for entry in conf.beat_schedule.values():
        assert entry["task"] in celery_app.tasks
        assert entry["options"]["expires"] > 0


def test_purge_oauth_flows_is_scheduled_hourly():
    entry = celery_app.conf.beat_schedule["purge-expired-oauth-flows"]
    assert entry["task"] == "cleanup.purge_oauth_flows"
    assert entry["schedule"] == 3_600
    assert entry["options"]["expires"] == 3_600
    assert entry["task"] in celery_app.tasks