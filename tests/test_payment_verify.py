import hmac
import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.event import EventStatus
from app.models.payment import Payment, PaymentStatus, Refund, RefundReason, RefundStatus
from app.models.ticket_type import TicketType
from app.services.payment_gateway import GatewayError

API = "/api/v1"
PAY = "pay_TEST0000000001"


def sign(order_id: str, payment_id: str = PAY) -> str:
    secret = get_settings().razorpay_key_secret.get_secret_value()
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def book(client: TestClient, account, ticket_type, quantity: int = 2) -> dict:
    payload = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    response = client.post(f"{API}/bookings", json=payload, headers=account.headers)
    assert response.status_code == 201, response.text
    return response.json()


def start(client: TestClient, account, ticket_type, quantity: int = 2) -> tuple[dict, dict]:
    booking = book(client, account, ticket_type, quantity)
    order = client.post(f"{API}/bookings/{booking['id']}/payments", headers=account.headers)
    assert order.status_code == 201, order.text
    return booking, order.json()


def verify(client: TestClient, account, order_id: str, payment_id: str = PAY, signature: str | None = None, **extra):
    body = {
        "razorpay_order_id": order_id,
        "razorpay_payment_id": payment_id,
        "razorpay_signature": signature or sign(order_id, payment_id),
        **extra,
    }
    return client.post(f"{API}/payments/verify", json=body, headers=account.headers if account else {})


def state(ticket_type_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        t = db.get(TicketType, ticket_type_id)
        return t.quantity_reserved, t.quantity_sold


def payment_rows() -> list[Payment]:
    with SessionLocal() as db:
        return list(db.scalars(select(Payment).order_by(Payment.id)))


def refund_rows() -> list[Refund]:
    with SessionLocal() as db:
        return list(db.scalars(select(Refund).order_by(Refund.id)))


def booking_status(client: TestClient, account, booking_id: int) -> str:
    return client.get(f"{API}/bookings/{booking_id}", headers=account.headers).json()["status"]


def sql(statement: str, **params) -> None:
    with SessionLocal() as db:
        db.execute(text(statement), params)
        db.commit()


@pytest.fixture
def ticket(org, make_event, make_ticket_type):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    return make_ticket_type(event, name="General", price_paise=20_000, quantity_total=10)


def captured(fake_gateway, order: dict, payment_id: str = PAY, **overrides) -> None:
    args = {"order_id": order["razorpay_order_id"], "amount_paise": order["amount_paise"], "status": "captured"}
    args.update(overrides)
    fake_gateway.add_payment(payment_id, **args)


# ------------------------------------------------------------------ success
def test_a_verified_capture_confirms_the_booking(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)
    captured(fake_gateway, order)

    response = verify(client, customer, order["razorpay_order_id"])

    assert response.status_code == 200
    assert response.json() == {
        "payment_id": order["payment_id"], "booking_id": booking["id"],
        "booking_reference": booking["reference"], "payment_status": "captured", "booking_status": "confirmed",
    }
    assert state(ticket.id) == (0, 2)  # moved from reserved to sold
    (payment,) = payment_rows()
    assert payment.status == PaymentStatus.CAPTURED and payment.provider_payment_id == PAY
    assert payment.captured_at is not None
    stored = client.get(f"{API}/bookings/{booking['id']}", headers=customer.headers).json()
    assert stored["status"] == "confirmed" and stored["confirmed_at"] is not None
    assert refund_rows() == []


def test_verifying_twice_is_idempotent_and_skips_razorpay(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)
    captured(fake_gateway, order)
    verify(client, customer, order["razorpay_order_id"])

    again = verify(client, customer, order["razorpay_order_id"])

    assert again.status_code == 200 and again.json()["booking_status"] == "confirmed"
    assert state(ticket.id) == (0, 2)  # sold once
    assert fake_gateway.fetch_calls == [PAY]  # the second call never reached Razorpay
    assert len(payment_rows()) == 1 and refund_rows() == []


def test_confirming_cancels_the_other_open_order(client, customer, ticket, fake_gateway) -> None:
    booking, first = start(client, customer, ticket)
    sql("UPDATE payments SET failure_reason = 'card declined' WHERE id = :id", id=first["payment_id"])
    second = client.post(f"{API}/bookings/{booking['id']}/payments", headers=customer.headers).json()
    assert second["razorpay_order_id"] != first["razorpay_order_id"]
    captured(fake_gateway, first)  # the customer actually paid the OLD order

    response = verify(client, customer, first["razorpay_order_id"])

    assert response.status_code == 200
    older, newer = payment_rows()
    assert (older.status, newer.status) == (PaymentStatus.CAPTURED, PaymentStatus.CANCELLED)


# ------------------------------------------------------------- bad signature
def test_a_bad_signature_is_rejected_and_changes_nothing(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)
    captured(fake_gateway, order)

    response = verify(client, customer, order["razorpay_order_id"], signature="0" * 64)

    assert response.status_code == 400 and response.json() == {"detail": "Invalid payment signature"}
    assert fake_gateway.fetch_calls == []
    assert state(ticket.id) == (2, 0)
    assert payment_rows()[0].status == PaymentStatus.CREATED
    assert booking_status(client, customer, booking["id"]) == "pending"


def test_a_signature_for_another_payment_id_is_rejected(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)
    captured(fake_gateway, order)

    response = verify(client, customer, order["razorpay_order_id"], signature=sign(order["razorpay_order_id"], "pay_OTHER00000001"))

    assert response.status_code == 400


# ---------------------------------------------------------- ownership and auth
def test_someone_elses_payment_is_a_404(client, customer, other_customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)
    captured(fake_gateway, order)

    response = verify(client, other_customer, order["razorpay_order_id"])

    assert response.status_code == 404
    assert state(ticket.id) == (2, 0) and fake_gateway.fetch_calls == []


def test_an_unknown_order_is_a_404(client, customer, fake_gateway) -> None:
    assert verify(client, customer, "order_DOESNOTEXIST1").status_code == 404


def test_only_customers_can_verify(client, customer, org, admin, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)

    assert verify(client, None, order["razorpay_order_id"]).status_code == 401
    assert verify(client, org, order["razorpay_order_id"]).status_code == 403
    assert verify(client, admin, order["razorpay_order_id"]).status_code == 403


@pytest.mark.parametrize(
    "overrides",
    [
        {"razorpay_order_id": "pay_wrongprefix"},
        {"razorpay_order_id": "order_has space"},
        {"razorpay_payment_id": "order_wrongprefix"},
        {"razorpay_payment_id": "pay_" + "x" * 80},
        {"razorpay_signature": "short"},
        {"razorpay_signature": "z" * 64},
        {"amount_paise": 1},
    ],
)
def test_malformed_bodies_are_rejected(client, customer, overrides) -> None:
    body = {"razorpay_order_id": "order_ABC123", "razorpay_payment_id": "pay_ABC123", "razorpay_signature": "a" * 64, **overrides}

    response = client.post(f"{API}/payments/verify", json=body, headers=customer.headers)

    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])


def test_missing_fields_are_reported(client, customer) -> None:
    response = client.post(f"{API}/payments/verify", json={}, headers=customer.headers)

    assert response.status_code == 422


# ---------------------------------------------------- what Razorpay says
def test_a_gateway_outage_is_a_502_and_a_retry_works(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)
    captured(fake_gateway, order)
    fake_gateway.fetch_error = GatewayError("down")
    assert verify(client, customer, order["razorpay_order_id"]).status_code == 502
    assert state(ticket.id) == (2, 0) and payment_rows()[0].status == PaymentStatus.CREATED

    fake_gateway.fetch_error = None

    assert verify(client, customer, order["razorpay_order_id"]).status_code == 200


def test_an_unknown_payment_at_razorpay_is_refused(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)  # nothing registered in the fake

    response = verify(client, customer, order["razorpay_order_id"])

    assert response.status_code == 502
    assert state(ticket.id) == (2, 0)


@pytest.mark.parametrize(
    "overrides",
    [{"order_id": "order_SOMETHINGELSE1"}, {"amount_paise": 1}, {"currency": "USD"}],
)
def test_a_provider_record_that_does_not_match_is_refused(client, customer, ticket, fake_gateway, overrides) -> None:
    _, order = start(client, customer, ticket)
    captured(fake_gateway, order, **overrides)

    response = verify(client, customer, order["razorpay_order_id"])

    assert response.status_code == 409
    assert state(ticket.id) == (2, 0)
    assert payment_rows()[0].status == PaymentStatus.CREATED and refund_rows() == []


def test_an_authorized_but_uncaptured_payment_is_accepted_not_confirmed(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)
    captured(fake_gateway, order, status="authorized")

    response = verify(client, customer, order["razorpay_order_id"])

    assert response.status_code == 202
    assert booking_status(client, customer, booking["id"]) == "pending" and state(ticket.id) == (2, 0)


@pytest.mark.parametrize("provider_status", ["failed", "created"])
def test_an_incomplete_payment_is_not_confirmed(client, customer, ticket, fake_gateway, provider_status) -> None:
    _, order = start(client, customer, ticket)
    captured(fake_gateway, order, status=provider_status)

    assert verify(client, customer, order["razorpay_order_id"]).status_code == 409
    assert state(ticket.id) == (2, 0)


def test_a_second_payment_id_for_a_paid_order_is_refused(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)
    captured(fake_gateway, order)
    verify(client, customer, order["razorpay_order_id"])
    captured(fake_gateway, order, "pay_TEST0000000002")

    response = verify(client, customer, order["razorpay_order_id"], "pay_TEST0000000002")

    assert response.status_code == 409
    assert state(ticket.id) == (0, 2) and payment_rows()[0].provider_payment_id == PAY


# ------------------------------------------------------------- late payments
def test_a_payment_after_the_hold_expired_is_refunded_not_confirmed(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)
    sql("UPDATE bookings SET expires_at = now() - interval '1 minute' WHERE id = :id", id=booking["id"])
    captured(fake_gateway, order)

    response = verify(client, customer, order["razorpay_order_id"])

    assert response.status_code == 409 and "refund" in response.json()["detail"]
    assert booking_status(client, customer, booking["id"]) == "expired"
    assert state(ticket.id) == (0, 0)  # the overdue hold was released
    assert payment_rows()[0].status == PaymentStatus.CAPTURED  # the money WAS received
    (refund,) = refund_rows()
    assert (refund.status, refund.reason, refund.amount_paise) == (RefundStatus.PENDING, RefundReason.LATE_PAYMENT, 40_000)


def test_a_payment_for_a_cancelled_booking_is_refunded(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)
    client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)
    captured(fake_gateway, order)

    response = verify(client, customer, order["razorpay_order_id"])

    assert response.status_code == 409
    assert booking_status(client, customer, booking["id"]) == "cancelled"
    assert state(ticket.id) == (0, 0) and len(refund_rows()) == 1


def test_replaying_a_late_payment_does_not_queue_a_second_refund(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)
    sql("UPDATE bookings SET expires_at = now() - interval '1 minute' WHERE id = :id", id=booking["id"])
    captured(fake_gateway, order)
    verify(client, customer, order["razorpay_order_id"])

    again = verify(client, customer, order["razorpay_order_id"])

    assert again.status_code == 409
    assert len(refund_rows()) == 1