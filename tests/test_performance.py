"""Regression tests for the performance review: round trips, growth, pagination, N+1."""
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event as sa_event
from sqlalchemy import select, text

from app.database.session import SessionLocal, engine
from app.models.booking import BookingStatus
from app.models.event import EventStatus
from app.models.outbox import NotificationOutbox, OutboxStatus
from app.repositories import outbox_repository
from app.tasks import cleanup_tasks, reminder_tasks

API = "/api/v1"


@contextmanager
def recorded_sql():
    seen: list[str] = []

    def listener(conn, cursor, statement, *args):
        seen.append(statement)

    sa_event.listen(engine, "before_cursor_execute", listener)
    try:
        yield seen
    finally:
        sa_event.remove(engine, "before_cursor_execute", listener)


def outbox() -> list[NotificationOutbox]:
    with SessionLocal() as db:
        return list(db.scalars(select(NotificationOutbox).order_by(NotificationOutbox.id)))


@pytest.fixture
def upcoming(make_event, make_ticket_type, make_booking, org):
    """An event starting in 10 hours. Returns a function that adds one confirmed holder."""
    event = make_event(
        organizer=org.user,
        status=EventStatus.PUBLISHED,
        start_datetime=datetime.now(UTC) + timedelta(hours=10),
    )
    ticket_type = make_ticket_type(event=event)

    def _hold():
        return make_booking(
            items=[(ticket_type, 1)],
            status=BookingStatus.CONFIRMED,
            confirmed_at=datetime.now(UTC) - timedelta(days=3),
        )

    return _hold


def test_a_repeat_reminder_run_writes_nothing(upcoming):
    for _ in range(3):
        upcoming()
    reminder_tasks.queue_due.apply().get()

    with recorded_sql() as seen:
        reminder_tasks.queue_due.apply().get()

    assert not [s for s in seen if s.lstrip().upper().startswith("INSERT")]
    assert len(outbox()) == 3


def test_reminders_are_inserted_in_chunks_and_only_new_ones(upcoming, monkeypatch):
    monkeypatch.setattr(outbox_repository, "INSERT_CHUNK", 2)
    for _ in range(3):
        upcoming()
    reminder_tasks.queue_due.apply().get()
    upcoming()

    with recorded_sql() as seen:
        reminder_tasks.queue_due.apply().get()

    assert len([s for s in seen if s.lstrip().upper().startswith("INSERT")]) == 1
    rows = outbox()
    assert len(rows) == 4
    assert {(r.status, r.attempts) for r in rows} == {(OutboxStatus.PENDING, 0)}


def test_purge_removes_only_old_finished_rows(clean_db, make_user):
    user = make_user()
    old = datetime.now(UTC) - timedelta(days=100)
    with SessionLocal() as db:
        for key, status, created in [
            ("old-sent", "sent", old),
            ("old-skipped", "skipped", old),
            ("old-failed", "failed", old),
            ("old-pending", "pending", old),
            ("new-sent", "sent", datetime.now(UTC)),
        ]:
            db.add(NotificationOutbox(email_type="welcome", dedupe_key=key, user_id=user.id,
                                      context={}, status=status, created_at=created))
        db.commit()

    assert cleanup_tasks.purge_outbox.apply().get() == 2
    assert {r.dedupe_key for r in outbox()} == {"old-failed", "old-pending", "new-sent"}


@pytest.mark.parametrize(
    ("who", "path"),
    [
        (None, "/events"),
        ("org", "/events/my-events"),
        ("customer", "/bookings"),
        ("customer", "/tickets/me"),
        ("admin", "/admin/events"),
        ("admin", "/admin/events/pending"),
        ("admin", "/admin/refunds"),
    ],
)
def test_an_enormous_page_number_is_rejected(client, request, who, path):
    headers = request.getfixturevalue(who).headers if who else {}

    response = client.get(f"{API}{path}", headers=headers, params={"page": 10**19})

    assert response.status_code == 422


@pytest.mark.parametrize("path", ["/bookings", "/tickets/me"])
def test_listing_query_count_does_not_grow(client, customer, make_booking, make_ticket, path):
    def queries() -> int:
        with recorded_sql() as seen:
            assert client.get(f"{API}{path}", headers=customer.headers).status_code == 200
        return len(seen)

    def add() -> None:
        booking = make_booking(customer=customer.user, status=BookingStatus.CONFIRMED)
        make_ticket(booking=booking)

    add()
    one = queries()
    for _ in range(4):
        add()

    assert queries() == one


def test_pool_uses_the_configured_size():
    assert engine.pool.size() == 5  # assumes .env keeps the default
    with engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar() == 1