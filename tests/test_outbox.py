from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.database.session import SessionLocal, engine
from app.models.outbox import NotificationOutbox, OutboxStatus
from app.services import email_provider, notification_service
from app.tasks import email_tasks

API = "/api/v1"


class FakeProvider:
    def __init__(self, *failures):
        self.failures = list(failures)
        self.sent = []
        self.connections_during_send = None

    def send(self, email):
        self.connections_during_send = engine.pool.checkedout()
        if self.failures:
            raise self.failures.pop(0)
        self.sent.append(email)


@pytest.fixture
def provider(monkeypatch):
    fake = FakeProvider()
    monkeypatch.setattr(email_provider, "get_email_provider", lambda: fake)
    return fake


def rows() -> list[NotificationOutbox]:
    with SessionLocal() as db:
        return list(db.scalars(select(NotificationOutbox).order_by(NotificationOutbox.id)))


def change(row_id: int, **values) -> None:
    with SessionLocal() as db:
        row = db.get(NotificationOutbox, row_id)
        for key, value in values.items():
            setattr(row, key, value)
        db.commit()


def dispatch() -> dict:
    return email_tasks.dispatch_outbox.apply().get()


def register(client, email="ann@example.com"):
    body = {"full_name": "Ann", "email": email, "password": "Sup3rSecret9"}
    return client.post(f"{API}/auth/register", json=body)


def book_free(client, customer, ticket_type, quantity=2) -> int:
    body = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    booking_id = client.post(f"{API}/bookings", json=body, headers=customer.headers).json()["id"]
    response = client.post(f"{API}/bookings/{booking_id}/confirm-free", headers=customer.headers)
    assert response.status_code == 200
    return booking_id


def test_registration_records_one_email_and_sends_it_once(client, provider):
    assert register(client).status_code == 201
    assert register(client).status_code == 409
    assert [r.email_type for r in rows()] == ["welcome"]

    assert dispatch() == {"sent": 1}
    assert dispatch() == {}
    assert len(provider.sent) == 1 and provider.connections_during_send == 0


def test_confirmation_notifies_both_sides_with_tickets_attached(
    client, customer, make_ticket_type, provider
):
    book_free(client, customer, make_ticket_type(price_paise=0))
    assert sorted(r.email_type for r in rows()) == ["booking_confirmed", "organizer_new_booking"]

    dispatch()
    confirmation = next(e for e in provider.sent if e.to_address == customer.user.email)
    assert confirmation.attachments[0].content.startswith(b"%PDF")
    assert "Asia/Kolkata" in confirmation.text_body


def test_a_cancelled_booking_never_sends_its_late_confirmation(
    client, customer, make_ticket_type, provider
):
    booking_id = book_free(client, customer, make_ticket_type(price_paise=0))
    client.post(f"{API}/bookings/{booking_id}/cancel", headers=customer.headers)

    assert dispatch()["skipped"] == 1
    assert not any(e.subject.startswith("Booking confirmed") for e in provider.sent)


def test_email_outage_does_not_affect_the_request(client, provider):
    provider.failures = [email_provider.TemporaryEmailError("down")]
    assert register(client).status_code == 201

    assert dispatch() == {"retry": 1}
    row = rows()[0]
    assert row.status == OutboxStatus.PENDING and row.attempts == 1
    assert row.next_attempt_at > datetime.now(UTC)
    assert dispatch() == {}  # not due yet

    change(row.id, next_attempt_at=datetime.now(UTC))
    assert dispatch() == {"sent": 1}


@pytest.mark.parametrize(
    ("failure", "attempts_before"),
    [
        (email_provider.PermanentEmailError("no"), 0),
        (email_provider.TemporaryEmailError("no"), notification_service.MAX_ATTEMPTS - 1),
    ],
)
def test_hopeless_emails_are_marked_failed(client, provider, failure, attempts_before):
    register(client)
    change(rows()[0].id, attempts=attempts_before)
    provider.failures = [failure]
    assert dispatch() == {"failed": 1}


def test_one_bad_row_does_not_block_the_queue(client, provider):
    register(client, "a@example.com")
    register(client, "b@example.com")
    change(rows()[0].id, email_type="no_such_type")
    assert dispatch() == {"retry": 1, "sent": 1}


def test_stale_and_inactive_are_skipped(client, provider, update_user):
    register(client, "a@example.com")
    user_id = register(client, "b@example.com").json()["id"]
    change(rows()[0].id, created_at=datetime.now(UTC) - timedelta(days=3))
    update_user(user_id, is_active=False)
    assert dispatch() == {"skipped": 2}
    assert provider.sent == []


def test_disabled_email_keeps_rows_waiting(client):
    register(client)
    assert dispatch() == {}
    assert rows()[0].attempts == 0


def test_rollback_removes_the_notification_too(make_user):
    user = make_user()
    with SessionLocal() as db:
        notification_service.notify_welcome(db, user)
        db.rollback()
    assert rows() == []


def test_repeated_facts_are_recorded_once(make_user):
    user = make_user()
    with SessionLocal() as db:
        notification_service.notify_welcome(db, user)
        notification_service.notify_welcome(db, user)
        db.commit()
    assert len(rows()) == 1


def test_event_review_cycle(client, org, admin, make_event):
    event = make_event(organizer=org.user)
    client.post(f"{API}/events/{event.id}/submit", headers=org.headers)
    client.post(f"{API}/admin/events/{event.id}/approve", headers=admin.headers)
    assert [r.email_type for r in rows()] == ["event_submitted", "admin_alert", "event_approved"]


def test_payment_failure_and_refund_emails(make_payment, make_refund, admin):
    from app.models.payment import Refund, RefundStatus

    payment = make_payment()
    refund = make_refund(status=RefundStatus.FAILED)
    with SessionLocal() as db:
        notification_service.notify_payment_failed(db, db.merge(payment))
        stored = db.get(Refund, refund.id)
        notification_service.notify_refund(db, stored, stored.payment)
        db.commit()
    assert [r.email_type for r in rows()] == ["payment_failed", "refund_update", "admin_alert"]


def test_unknown_timezone_is_rejected(client, org, make_category):
    body = {
        "title": "Concert", "description": "A long enough description", "venue_name": "Hall",
        "address": "1 Street", "city": "Rajkot", "state": "Gujarat", "country": "India",
        "category_id": make_category().id, "timezone": "Mars/Base",
        "start_datetime": "2027-05-01T10:00:00+05:30", "end_datetime": "2027-05-01T12:00:00+05:30",
    }
    assert client.post(f"{API}/events", json=body, headers=org.headers).status_code == 422