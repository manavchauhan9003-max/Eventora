import hashlib
import hmac

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.event import EventStatus
from app.models.payment import Payment, PaymentStatus, Refund, RefundReason, RefundStatus
from app.models.ticket_type import TicketType
from app.services import booking_service, payment_service

API = "/api/v1"
PAY, PAY2 = "pay_TEST0000000001", "pay_TEST0000000002"
CREATED, CANCELLED, CAPTURED = PaymentStatus.CREATED, PaymentStatus.CANCELLED, PaymentStatus.CAPTURED


def sign(order_id: str, payment_id: str) -> str:
    secret = get_settings().razorpay_key_secret.get_secret_value()
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def start(client: TestClient, account, ticket_type, quantity: int = 1) -> tuple[dict, dict]:
    payload = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    booking = client.post(f"{API}/bookings", json=payload, headers=account.headers)
    assert booking.status_code == 201, booking.text
    order = client.post(f"{API}/bookings/{booking.json()['id']}/payments", headers=account.headers)
    assert order.status_code == 201, order.text
    return booking.json(), order.json()


def pay(client: TestClient, fake_gateway, account, order: dict, payment_id: str = PAY):
    fake_gateway.add_payment(payment_id, order["razorpay_order_id"], order["amount_paise"], "captured")
    body = {
        "razorpay_order_id": order["razorpay_order_id"],
        "razorpay_payment_id": payment_id,
        "razorpay_signature": sign(order["razorpay_order_id"], payment_id),
    }
    return client.post(f"{API}/payments/verify", json=body, headers=account.headers)


def state(ticket_type_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        t = db.get(TicketType, ticket_type_id)
        return t.quantity_reserved, t.quantity_sold


def statuses() -> list[PaymentStatus]:
    with SessionLocal() as db:
        return [p.status for p in db.scalars(select(Payment).order_by(Payment.id))]


def refunds() -> list[Refund]:
    with SessionLocal() as db:
        return list(db.scalars(select(Refund).order_by(Refund.id)))


def audit() -> list[dict]:
    with SessionLocal() as db:
        return booking_service.find_inventory_discrepancies(db)


def age(booking_id: int) -> None:
    with SessionLocal() as db:
        db.execute(text("UPDATE bookings SET expires_at = now() - interval '1 minute' WHERE id = :id"), {"id": booking_id})
        db.commit()


def sweep() -> int:
    with SessionLocal() as db:
        return booking_service.expire_stale_bookings(db)


def booking_status(client: TestClient, account, booking_id: int) -> str:
    return client.get(f"{API}/bookings/{booking_id}", headers=account.headers).json()["status"]


@pytest.fixture
def event(org, make_event):
    return make_event(organizer=org.user, status=EventStatus.PUBLISHED)


@pytest.fixture
def ticket(event, make_ticket_type):
    return make_ticket_type(event, name="General", price_paise=20_000, quantity_total=10)


# ------------------------------------------------------- retiring open orders
def test_cancelling_a_booking_retires_its_open_order(client, customer, ticket, fake_gateway) -> None:
    booking, _ = start(client, customer, ticket)
    assert statuses() == [CREATED]

    client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    assert statuses() == [CANCELLED]
    assert audit() == []


def test_the_sweeper_retires_the_order_of_an_expired_booking(client, customer, ticket, fake_gateway) -> None:
    booking, _ = start(client, customer, ticket)
    age(booking["id"])

    assert sweep() == 1

    assert booking_status(client, customer, booking["id"]) == "expired"
    assert statuses() == [CANCELLED]
    assert audit() == []


def test_a_booking_that_is_still_open_keeps_its_order(client, customer, ticket, fake_gateway) -> None:
    start(client, customer, ticket)

    assert sweep() == 0
    assert statuses() == [CREATED]


def test_cancelling_an_event_retires_open_orders_but_never_paid_ones(
    client, org, customer, other_customer, event, ticket, fake_gateway
) -> None:
    pending_booking, _ = start(client, customer, ticket)
    paid_booking, paid_order = start(client, other_customer, ticket, 2)
    assert pay(client, fake_gateway, other_customer, paid_order).status_code == 200

    assert client.post(f"{API}/events/{event.id}/cancel", headers=org.headers).status_code == 200

    assert statuses() == [CANCELLED, CAPTURED]  # the paid one holds real money: Step 8 refunds it
    assert booking_status(client, customer, pending_booking["id"]) == "cancelled"
    assert booking_status(client, other_customer, paid_booking["id"]) == "cancelled"
    assert state(ticket.id) == (0, 0) and audit() == []


# ----------------------------------------- a retired order can still be paid
def test_paying_a_retired_order_is_refunded_not_lost(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)
    client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)  # order retired

    response = pay(client, fake_gateway, customer, order)  # Checkout was still open in another tab

    assert response.status_code == 409 and "refund" in response.json()["detail"]
    assert statuses() == [CAPTURED]  # the money was received, so the row says so
    (refund,) = refunds()
    assert (refund.status, refund.reason, refund.amount_paise) == (RefundStatus.PENDING, RefundReason.LATE_PAYMENT, 20_000)
    assert booking_status(client, customer, booking["id"]) == "cancelled"
    assert state(ticket.id) == (0, 0) and audit() == []


def test_paying_after_the_sweeper_expired_the_booking_is_refunded(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket, 3)
    age(booking["id"])
    sweep()

    response = pay(client, fake_gateway, customer, order)

    assert response.status_code == 409
    assert statuses() == [CAPTURED] and len(refunds()) == 1
    assert booking_status(client, customer, booking["id"]) == "expired"
    assert state(ticket.id) == (0, 0) and audit() == []


# -------------------------------------------------- never sold twice
def test_the_last_ticket_is_never_sold_twice(client, customer, other_customer, event, make_ticket_type, fake_gateway) -> None:
    last = make_ticket_type(event, name="Last", price_paise=20_000, quantity_total=1)
    a_booking, a_order = start(client, customer, last)  # A holds the last ticket and is still paying
    age(a_booking["id"])                                # ...A's hold runs out

    b_booking, b_order = start(client, other_customer, last)  # B's request frees A's dead hold first
    assert pay(client, fake_gateway, other_customer, b_order, PAY).status_code == 200

    late = pay(client, fake_gateway, customer, a_order, PAY2)  # A's money finally arrives

    assert late.status_code == 409
    assert booking_status(client, other_customer, b_booking["id"]) == "confirmed"
    assert booking_status(client, customer, a_booking["id"]) == "expired"
    assert state(last.id) == (0, 1)  # exactly one ticket sold
    (refund,) = refunds()
    assert refund.reason == RefundReason.LATE_PAYMENT  # A gets her money back
    assert audit() == []


def test_settling_the_same_payment_twice_sells_once(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket, 2)
    assert pay(client, fake_gateway, customer, order).status_code == 200  # the browser path

    with SessionLocal() as db:  # then the webhook path delivers the same payment
        settlement = payment_service.settle_captured_payment(
            db, order["payment_id"], PAY, amount_paise=order["amount_paise"], currency="INR"
        )

    assert settlement.kind == payment_service.SettleKind.ALREADY_CONFIRMED
    assert state(ticket.id) == (0, 2) and audit() == []
    assert refunds() == []