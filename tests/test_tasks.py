"""Tasks are run in-process with .apply(): no broker or worker is needed."""
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.database.session import SessionLocal, engine
from app.models.booking import Booking, BookingStatus
from app.models.event import Event, EventStatus
from app.models.refresh_session import RefreshSession
from app.services import email_provider
from app.tasks import cleanup_tasks, email_tasks
from app.tasks.celery_app import celery_app


class FakeProvider:
    def __init__(self, *failures):
        self.failures = list(failures)
        self.attempts = 0
        self.sent = []
        self.connections_during_send = None

    def send(self, email):
        self.attempts += 1
        self.connections_during_send = engine.pool.checkedout()
        if self.failures:
            raise self.failures.pop(0)
        self.sent.append(email)


def use(monkeypatch, provider):
    monkeypatch.setattr(email_provider, "get_email_provider", lambda: provider)
    return provider


def welcome(user_id):
    return email_tasks.send_email.apply(args=[user_id, "welcome"])


def test_sends_to_the_user_without_holding_a_connection(make_user, monkeypatch):
    user = make_user("ann@example.com")
    provider = use(monkeypatch, FakeProvider())

    assert welcome(user.id).get() == "sent"
    assert provider.sent[0].to_address == "ann@example.com"
    assert provider.connections_during_send == 0


def test_temporary_failures_are_retried(make_user, monkeypatch):
    provider = use(monkeypatch, FakeProvider(*[email_provider.TemporaryEmailError("x")] * 2))
    assert welcome(make_user().id).get() == "sent"
    assert provider.attempts == 3


def test_retries_stop_at_the_limit(make_user, monkeypatch):
    provider = use(monkeypatch, FakeProvider(*[email_provider.TemporaryEmailError("x")] * 20))
    result = welcome(make_user().id)
    assert result.failed()
    assert provider.attempts == 6  # the first try plus 5 retries


def test_permanent_failures_are_not_retried(make_user, monkeypatch):
    provider = use(monkeypatch, FakeProvider(email_provider.PermanentEmailError("x")))
    assert welcome(make_user().id).get() == "failed"
    assert provider.attempts == 1


@pytest.mark.parametrize("active", [False, None])
def test_inactive_or_missing_users_get_nothing(make_user, monkeypatch, active):
    provider = use(monkeypatch, FakeProvider())
    user_id = 999_999 if active is None else make_user(is_active=False).id
    assert welcome(user_id).get() == "skipped"
    assert provider.attempts == 0


def test_disabled_email_is_not_an_error(make_user):
    assert welcome(make_user().id).get() == "disabled"


def test_expire_holds_releases_overdue_bookings_once(make_booking, make_ticket_type):
    ticket_type = make_ticket_type(quantity_reserved=1)
    booking = make_booking(
        items=[(ticket_type, 1)], expires_at=datetime.now(UTC) - timedelta(minutes=1)
    )
    assert cleanup_tasks.expire_holds.apply().get() == 1
    assert cleanup_tasks.expire_holds.apply().get() == 0
    with SessionLocal() as db:
        assert db.get(Booking, booking.id).status == BookingStatus.EXPIRED
    assert engine.pool.checkedout() == 0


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