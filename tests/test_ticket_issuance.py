import hashlib
import hmac
import json
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.booking import Booking, BookingStatus
from app.models.event import EventStatus
from app.models.payment import Payment, PaymentStatus
from app.models.ticket import Ticket, TicketStatus
from app.models.ticket_type import TicketType
from app.repositories import ticket_repository
from app.schemas.booking import BookingCreate, BookingItemCreate
from app.services import booking_service, payment_service, ticket_qr, ticket_service
from app.utils.reference import generate_ticket_code

API = "/api/v1"
PAY, EVT = "pay_TEST0000000001", "evt_TEST0000000001"


# ------------------------------------------------------------------ helpers
def sign_payment(order_id: str, payment_id: str = PAY) -> str:
    secret = get_settings().razorpay_key_secret.get_secret_value()
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def sign_webhook(raw: bytes) -> str:
    secret = get_settings().razorpay_webhook_secret.get_secret_value()
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def book(client: TestClient, account, items: list[tuple[TicketType, int]]) -> dict:
    payload = {"items": [{"ticket_type_id": t.id, "quantity": q} for t, q in items]}
    response = client.post(f"{API}/bookings", json=payload, headers=account.headers)
    assert response.status_code == 201, response.text
    return response.json()


def start(client: TestClient, account, ticket_type: TicketType, quantity: int = 2) -> tuple[dict, dict]:
    booking = book(client, account, [(ticket_type, quantity)])
    order = client.post(f"{API}/bookings/{booking['id']}/payments", headers=account.headers)
    assert order.status_code == 201, order.text
    return booking, order.json()


def mark_captured(fake_gateway, order: dict, payment_id: str = PAY) -> None:
    fake_gateway.add_payment(
        payment_id, order_id=order["razorpay_order_id"], amount_paise=order["amount_paise"], status="captured"
    )


def verify(client: TestClient, account, order: dict, fake_gateway, payment_id: str = PAY):
    mark_captured(fake_gateway, order, payment_id)
    body = {
        "razorpay_order_id": order["razorpay_order_id"],
        "razorpay_payment_id": payment_id,
        "razorpay_signature": sign_payment(order["razorpay_order_id"], payment_id),
    }
    return client.post(f"{API}/payments/verify", json=body, headers=account.headers)


def payment_event(kind: str, order: dict, payment_id: str = PAY, **entity) -> dict:
    return {"entity": "event", "event": kind, "payload": {"payment": {"entity": {
        "id": payment_id, "entity": "payment", "amount": order["amount_paise"], "currency": "INR",
        "status": "captured", "order_id": order["razorpay_order_id"], **entity}}}}


def webhook(client: TestClient, payload: dict, event_id: str = EVT):
    raw = json.dumps(payload, separators=(",", ":")).encode()
    headers = {
        "Content-Type": "application/json",
        "X-Razorpay-Signature": sign_webhook(raw),
        "X-Razorpay-Event-Id": event_id,
    }
    return client.post(f"{API}/webhooks/razorpay", content=raw, headers=headers)


def all_tickets() -> list[Ticket]:
    with SessionLocal() as db:
        return list(db.scalars(select(Ticket).order_by(Ticket.id)))


def state(ticket_type_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        t = db.get(TicketType, ticket_type_id)
        return t.quantity_reserved, t.quantity_sold


@pytest.fixture
def paid_type(org, make_event, make_ticket_type):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    return make_ticket_type(event, name="General", price_paise=20_000, quantity_total=10)


@pytest.fixture
def free_type(org, make_event, make_ticket_type):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    return make_ticket_type(event, name="Free", price_paise=0, quantity_total=10)


# ------------------------------------------------------------ what is issued
def test_quantity_one_issues_one_ticket(client, customer, paid_type, fake_gateway) -> None:
    booking, order = start(client, customer, paid_type, quantity=1)

    assert verify(client, customer, order, fake_gateway).status_code == 200

    (ticket,) = all_tickets()
    assert ticket.booking_id == booking["id"] and ticket.status == TicketStatus.VALID


def test_quantity_three_issues_three_individual_tickets(client, customer, paid_type, fake_gateway) -> None:
    booking, order = start(client, customer, paid_type, quantity=3)

    verify(client, customer, order, fake_gateway)

    tickets = all_tickets()
    assert len(tickets) == 3
    assert sorted(t.sequence_no for t in tickets) == [1, 2, 3]
    assert len({t.ticket_code for t in tickets}) == 3  # every ticket has its own code
    assert len({t.qr_token_hash for t in tickets}) == 3  # ...and its own QR token
    for t in tickets:
        assert t.booking_id == booking["id"]
        assert t.ticket_type_id == paid_type.id and t.event_id == paid_type.event_id
        assert t.customer_id == customer.user.id
        assert t.status == TicketStatus.VALID and t.issued_at is not None


def test_a_booking_with_two_ticket_types_issues_tickets_for_each(
    client, customer, org, make_event, make_ticket_type, fake_gateway
) -> None:
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    general = make_ticket_type(event, name="General", price_paise=20_000)
    vip = make_ticket_type(event, name="VIP", price_paise=50_000)
    booking = book(client, customer, [(general, 2), (vip, 1)])
    order = client.post(f"{API}/bookings/{booking['id']}/payments", headers=customer.headers).json()

    verify(client, customer, order, fake_gateway)

    per_type = Counter(t.ticket_type_id for t in all_tickets())
    assert per_type == {general.id: 2, vip.id: 1}


def test_stored_hash_matches_the_derived_token_and_is_not_the_token(
    client, customer, paid_type, fake_gateway
) -> None:
    _, order = start(client, customer, paid_type, quantity=1)
    verify(client, customer, order, fake_gateway)

    (ticket,) = all_tickets()

    token = ticket_qr.derive_qr_token(ticket.ticket_code)
    assert ticket.qr_token_hash == ticket_qr.hash_qr_token(token)
    assert token != ticket.qr_token_hash and token not in repr(ticket)
    assert len(ticket.qr_token_hash) == 64


# ----------------------------------------------------- when nothing is issued
def test_a_pending_payment_issues_no_tickets(client, customer, paid_type, fake_gateway) -> None:
    start(client, customer, paid_type)  # order created, nothing paid

    assert all_tickets() == []


def test_a_failed_payment_issues_no_tickets(client, customer, paid_type, fake_gateway) -> None:
    booking, order = start(client, customer, paid_type)

    response = webhook(client, payment_event("payment.failed", order, status="failed"))

    assert response.status_code == 200
    assert all_tickets() == []
    assert client.get(f"{API}/bookings/{booking['id']}", headers=customer.headers).json()["status"] == "pending"


def test_a_late_payment_on_a_cancelled_booking_issues_no_tickets(
    client, customer, paid_type, fake_gateway
) -> None:
    booking, order = start(client, customer, paid_type)
    assert client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers).status_code == 200

    webhook(client, payment_event("payment.captured", order))

    assert all_tickets() == []


def test_cancelling_a_pending_booking_creates_no_tickets(client, customer, paid_type) -> None:
    booking = book(client, customer, [(paid_type, 2)])

    client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    assert all_tickets() == []


def test_issuing_for_an_unconfirmed_booking_is_refused(make_booking) -> None:
    booking = make_booking()  # pending

    with SessionLocal() as db:
        with pytest.raises(ticket_service.TicketIssuanceError):
            ticket_service.issue_for_booking(db, db.get(Booking, booking.id))

    assert all_tickets() == []


# ----------------------------------------------------------- free bookings
def test_a_free_booking_issues_tickets(client, customer, free_type) -> None:
    booking = book(client, customer, [(free_type, 2)])

    response = client.post(f"{API}/bookings/{booking['id']}/confirm-free", headers=customer.headers)

    assert response.status_code == 200
    assert len(all_tickets()) == 2


def test_confirming_a_free_booking_twice_issues_tickets_once(client, customer, free_type) -> None:
    booking = book(client, customer, [(free_type, 2)])

    for _ in range(2):
        client.post(f"{API}/bookings/{booking['id']}/confirm-free", headers=customer.headers)

    assert len(all_tickets()) == 2


# ------------------------------------------------------------- idempotency
def test_verifying_twice_does_not_duplicate_tickets(client, customer, paid_type, fake_gateway) -> None:
    _, order = start(client, customer, paid_type, quantity=3)
    verify(client, customer, order, fake_gateway)

    again = verify(client, customer, order, fake_gateway)

    assert again.status_code == 200
    assert len(all_tickets()) == 3


def test_a_duplicate_webhook_does_not_duplicate_tickets(client, customer, paid_type, fake_gateway) -> None:
    _, order = start(client, customer, paid_type, quantity=3)
    webhook(client, payment_event("payment.captured", order))

    again = webhook(client, payment_event("payment.captured", order))

    assert again.json() == {"status": "duplicate"}
    assert len(all_tickets()) == 3


def test_two_events_for_one_payment_do_not_duplicate_tickets(client, customer, paid_type, fake_gateway) -> None:
    _, order = start(client, customer, paid_type, quantity=3)
    webhook(client, payment_event("payment.captured", order), event_id="evt_TEST0000000001")

    webhook(client, payment_event("order.paid", order), event_id="evt_TEST0000000002")

    assert len(all_tickets()) == 3


def test_verify_then_webhook_does_not_duplicate_tickets(client, customer, paid_type, fake_gateway) -> None:
    _, order = start(client, customer, paid_type, quantity=3)
    verify(client, customer, order, fake_gateway)

    webhook(client, payment_event("payment.captured", order))

    assert len(all_tickets()) == 3


def prepare_payment(customer, ticket_type, fake_gateway, quantity: int = 3) -> int:
    with SessionLocal() as db:
        booking = booking_service.create_booking(
            db, customer, BookingCreate(items=[BookingItemCreate(ticket_type_id=ticket_type.id, quantity=quantity)])
        )
        return payment_service.create_payment_order(db, fake_gateway, customer, booking.id).payment.id


@pytest.mark.parametrize("attempt", range(3))
def test_simultaneous_settlements_issue_tickets_exactly_once(
    attempt, make_user, make_event, make_ticket_type, fake_gateway
) -> None:
    customer = make_user(f"buyer{attempt}@example.com")
    ticket_type = make_ticket_type(make_event(status=EventStatus.PUBLISHED), price_paise=20_000, quantity_total=10)
    payment_id = prepare_payment(customer, ticket_type, fake_gateway)
    barrier = threading.Barrier(2)

    def settle() -> str:
        barrier.wait(timeout=15)
        with SessionLocal() as db:
            return payment_service.settle_captured_payment(db, payment_id, PAY).kind.value

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = Counter(f.result(timeout=60) for f in [pool.submit(settle), pool.submit(settle)])

    assert outcomes == {"confirmed": 1, "already_confirmed": 1}
    assert len(all_tickets()) == 3


# ------------------------------------------------------------ failure handling
def test_a_failed_issuance_rolls_back_the_confirmation_and_a_retry_succeeds(
    client, customer, paid_type, fake_gateway, monkeypatch
) -> None:
    booking, order = start(client, customer, paid_type, quantity=2)
    original_add_many = ticket_repository.add_many

    def broken(db, tickets):
        raise SQLAlchemyError("simulated database failure")

    monkeypatch.setattr(ticket_repository, "add_many", broken)
    with SessionLocal() as db:
        with pytest.raises(SQLAlchemyError):
            payment_service.settle_captured_payment(db, order["payment_id"], PAY)

    # Nothing partial: no tickets, booking still pending, stock still reserved, payment not captured.
    assert all_tickets() == []
    assert state(paid_type.id) == (2, 0)
    with SessionLocal() as db:
        assert db.get(Booking, booking["id"]).status == BookingStatus.PENDING
        assert db.get(Payment, order["payment_id"]).status == PaymentStatus.CREATED

    monkeypatch.setattr(ticket_repository, "add_many", original_add_many)  # the database "recovers"
    with SessionLocal() as db:
        settlement = payment_service.settle_captured_payment(db, order["payment_id"], PAY)

    assert settlement.kind.value == "confirmed"
    assert len(all_tickets()) == 2 and state(paid_type.id) == (0, 2)


# ------------------------------------------------------------ cancellation
def test_cancelling_a_confirmed_booking_cancels_its_tickets(client, customer, paid_type, fake_gateway) -> None:
    booking, order = start(client, customer, paid_type, quantity=3)
    verify(client, customer, order, fake_gateway)

    response = client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    assert response.status_code == 200
    tickets = all_tickets()
    assert len(tickets) == 3
    assert {t.status for t in tickets} == {TicketStatus.CANCELLED}
    assert all(t.cancelled_at is not None for t in tickets)


def test_cancelling_an_event_cancels_the_tickets_of_confirmed_bookings(
    client, customer, org, paid_type, fake_gateway
) -> None:
    _, order = start(client, customer, paid_type, quantity=2)
    verify(client, customer, order, fake_gateway)

    response = client.post(f"{API}/events/{paid_type.event_id}/cancel", headers=org.headers)

    assert response.status_code == 200
    assert {t.status for t in all_tickets()} == {TicketStatus.CANCELLED}


# ----------------------------------------------------------------- backfill
def test_backfill_issues_missing_tickets_once(make_booking, make_ticket_type) -> None:
    make_booking(status=BookingStatus.CONFIRMED, items=[(make_ticket_type(), 3)])

    with SessionLocal() as db:
        first = ticket_service.backfill_missing_tickets(db)
    with SessionLocal() as db:
        second = ticket_service.backfill_missing_tickets(db)

    assert (first, second) == (3, 0)
    assert len(all_tickets()) == 3


def test_backfill_ignores_bookings_that_are_not_confirmed(make_booking) -> None:
    make_booking(status=BookingStatus.PENDING)
    make_booking(status=BookingStatus.CANCELLED)
    make_booking(status=BookingStatus.EXPIRED)

    with SessionLocal() as db:
        assert ticket_service.backfill_missing_tickets(db) == 0

    assert all_tickets() == []


# ------------------------------------------------------- codes and tokens
def test_ticket_codes_look_right_and_do_not_repeat() -> None:
    codes = {generate_ticket_code() for _ in range(500)}

    assert len(codes) == 500
    assert all(c.startswith("TKT-") and len(c) == 14 for c in codes)


def test_qr_token_is_stable_unguessable_looking_and_hashed_separately() -> None:
    token = ticket_qr.derive_qr_token("TKT-ABCDEFGHJK")

    assert token == ticket_qr.derive_qr_token("TKT-ABCDEFGHJK")  # the PDF can be regenerated any time
    assert token != ticket_qr.derive_qr_token("TKT-ABCDEFGHJL")
    assert token.startswith(ticket_qr.TOKEN_PREFIX) and "ABCDEFGHJK" not in token
    assert ticket_qr.hash_qr_token(token) != token
    assert len(ticket_qr.hash_qr_token(token)) == 64