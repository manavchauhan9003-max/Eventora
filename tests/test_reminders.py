from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.booking import Booking, BookingStatus
from app.models.event import Event, EventStatus
from app.models.outbox import NotificationOutbox
from app.models.ticket_type import TicketType
from app.services import email_provider
from app.tasks import email_tasks, reminder_tasks

API = "/api/v1"


@pytest.fixture
def sent(monkeypatch):
    emails = []

    class Fake:
        def send(self, email):
            emails.append(email)

    monkeypatch.setattr(email_provider, "get_email_provider", Fake)
    return emails


@pytest.fixture
def holding(make_event, make_ticket_type, make_booking, org):
    """A published event starting in `hours`, with one booking made three days ago."""

    def _make(hours=10, **booking):
        event = make_event(
            organizer=org.user,
            status=EventStatus.PUBLISHED,
            start_datetime=datetime.now(UTC) + timedelta(hours=hours),
        )
        ticket_type = make_ticket_type(event=event)
        values = {
            "status": BookingStatus.CONFIRMED,
            "confirmed_at": datetime.now(UTC) - timedelta(days=3),
        }
        made = make_booking(items=[(ticket_type, 1)], **{**values, **booking})
        return event, ticket_type, made

    return _make


def rows(email_type="event_reminder"):
    with SessionLocal() as db:
        stmt = select(NotificationOutbox).where(NotificationOutbox.email_type == email_type)
        return list(db.scalars(stmt))


def run():
    return reminder_tasks.queue_due.apply().get()


def set_values(model, row_id, **values):
    with SessionLocal() as db:
        row = db.get(model, row_id)
        for key, value in values.items():
            setattr(row, key, value)
        db.commit()


def test_one_email_per_customer_however_often_it_runs(holding, make_booking, make_user, sent):
    event, ticket_type, first = holding()
    with SessionLocal() as db:
        customer = db.get(Booking, first.id).customer_id
    from app.models.user import User

    with SessionLocal() as db:
        user = db.get(User, customer)
    make_booking(
        customer=user, items=[(ticket_type, 2)], status=BookingStatus.CONFIRMED,
        confirmed_at=datetime.now(UTC) - timedelta(days=2),
    )
    run()
    run()
    assert len(rows()) == 1
    email_tasks.dispatch_outbox.apply()
    assert len(sent) == 1
    assert "EVT-TEST0001, EVT-TEST0002" in sent[0].text_body


@pytest.mark.parametrize(
    ("hours", "booking"),
    [
        (30, {}),  # outside the window
        (-1, {}),  # already started
        (10, {"status": BookingStatus.PENDING, "confirmed_at": None}),
        (10, {"confirmed_at": datetime.now(UTC)}),  # booked inside the window
    ],
)
def test_who_is_not_reminded(holding, hours, booking):
    holding(hours, **booking)
    run()
    assert rows() == []


def test_only_the_closest_window_applies(holding, monkeypatch):
    monkeypatch.setattr(get_settings(), "reminder_offsets_hours", "168,24")
    holding(10)
    run()
    assert [r.dedupe_key.split(":")[3] for r in rows()] == ["24"]


@pytest.mark.parametrize("change", ["cancel_booking", "cancel_event", "move_event"])
def test_a_reminder_that_stopped_being_true_is_not_sent(holding, sent, change):
    event, _, booking = holding()
    run()
    now = datetime.now(UTC)
    if change == "cancel_booking":
        set_values(Booking, booking.id, status=BookingStatus.CANCELLED, cancelled_at=now)
    elif change == "cancel_event":
        set_values(Event, event.id, status=EventStatus.CANCELLED)
    else:
        set_values(Event, event.id, start_datetime=event.start_datetime + timedelta(hours=1))
    assert email_tasks.dispatch_outbox.apply().get() == {"skipped": 1}
    assert sent == []


def move(client, headers, event, days, hours=3):
    start = datetime.now(UTC) + timedelta(days=days)
    body = {
        "start_datetime": start.isoformat(),
        "end_datetime": (start + timedelta(hours=hours)).isoformat(),
    }
    return client.post(f"{API}/events/{event.id}/reschedule", json=body, headers=headers)


def test_reschedule_notifies_holders_and_trims_the_sale_window(client, org, holding, sent):
    event, ticket_type, _ = holding(240)
    set_values(TicketType, ticket_type.id, sale_ends_at=event.start_datetime)

    response = move(client, org.headers, event, days=5)

    assert response.status_code == 200
    assert len(rows("event_rescheduled")) == 1
    email_tasks.dispatch_outbox.apply()
    assert sent[0].subject.startswith("New time:")
    with SessionLocal() as db:
        assert db.get(TicketType, ticket_type.id).sale_ends_at <= db.get(Event, event.id).end_datetime


def test_reschedule_rules(client, org, other_org, customer, holding, make_event):
    event, _, _ = holding(240)
    draft = make_event(organizer=org.user)

    assert move(client, other_org.headers, event, days=5).status_code == 404
    assert move(client, customer.headers, event, days=5).status_code == 403
    assert move(client, org.headers, draft, days=5).status_code == 409
    assert move(client, org.headers, event, days=-1).status_code == 422
    assert move(client, org.headers, event, days=5, hours=-1).status_code == 422
    assert rows("event_rescheduled") == []


def test_bad_offsets_are_rejected():
    from app.core.config import Settings

    with pytest.raises(ValueError):
        Settings(reminder_offsets_hours="24,soon")