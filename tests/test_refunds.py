import hashlib
import hmac
import json
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models.event import EventStatus
from app.models.payment import Payment, PaymentStatus, Refund, RefundReason, RefundStatus
from app.models.ticket_type import TicketType
from app.services import booking_service, refund_service
from app.services.payment_gateway import GatewayError, GatewayRejectedError

API = "/api/v1"
PAY = "pay_TEST0000000001"
PENDING, PROCESSED, FAILED = RefundStatus.PENDING, RefundStatus.PROCESSED, RefundStatus.FAILED
CAPTURED, REFUNDED = PaymentStatus.CAPTURED, PaymentStatus.REFUNDED


def sign(order_id: str, payment_id: str) -> str:
    secret = get_settings().razorpay_key_secret.get_secret_value()
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def book_and_order(client: TestClient, account, ticket_type, quantity: int = 2) -> tuple[dict, dict]:
    payload = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    booking = client.post(f"{API}/bookings", json=payload, headers=account.headers).json()
    order = client.post(f"{API}/bookings/{booking['id']}/payments", headers=account.headers)
    assert order.status_code == 201, order.text
    return booking, order.json()


def verify(client: TestClient, fake_gateway, account, order: dict, payment_id: str = PAY):
    fake_gateway.add_payment(payment_id, order["razorpay_order_id"], order["amount_paise"], "captured")
    body = {
        "razorpay_order_id": order["razorpay_order_id"],
        "razorpay_payment_id": payment_id,
        "razorpay_signature": sign(order["razorpay_order_id"], payment_id),
    }
    return client.post(f"{API}/payments/verify", json=body, headers=account.headers)


def paid(client: TestClient, fake_gateway, account, ticket_type, quantity: int = 2) -> tuple[dict, dict]:
    booking, order = book_and_order(client, account, ticket_type, quantity)
    assert verify(client, fake_gateway, account, order).status_code == 200
    return booking, order


def cancel(client: TestClient, account, booking_id: int):
    return client.post(f"{API}/bookings/{booking_id}/cancel", headers=account.headers)


def webhook(client: TestClient, payload: dict, event_id: str = "evt_R1"):
    raw = json.dumps(payload, separators=(",", ":")).encode()
    secret = get_settings().razorpay_webhook_secret.get_secret_value()
    signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post(
        f"{API}/webhooks/razorpay", content=raw,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": event_id},
    )


def refund_event(kind: str, refund_id: str, provider_payment_id: str, amount: int) -> dict:
    return {"entity": "event", "event": kind, "payload": {
        "refund": {"entity": {"id": refund_id, "entity": "refund", "amount": amount, "currency": "INR",
                              "payment_id": provider_payment_id, "status": "processed"}},
        "payment": {"entity": {"id": provider_payment_id, "entity": "payment"}}}}


def rows(model) -> list:
    with SessionLocal() as db:
        return list(db.scalars(select(model).order_by(model.id)))


def state(ticket_type_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        t = db.get(TicketType, ticket_type_id)
        return t.quantity_reserved, t.quantity_sold


def audit() -> list[dict]:
    with SessionLocal() as db:
        return booking_service.find_inventory_discrepancies(db)


def sql(statement: str, **params) -> None:
    with SessionLocal() as db:
        db.execute(text(statement), params)
        db.commit()


def run_processor(fake_gateway) -> dict:
    with SessionLocal() as db:
        return dict(refund_service.process_pending_refunds(db, fake_gateway))


def booking_status(client: TestClient, account, booking_id: int) -> str:
    return client.get(f"{API}/bookings/{booking_id}", headers=account.headers).json()["status"]


@pytest.fixture
def event(org, make_event):
    return make_event(organizer=org.user, status=EventStatus.PUBLISHED)


@pytest.fixture
def ticket(event, make_ticket_type):
    return make_ticket_type(event, name="General", price_paise=20_000, quantity_total=10)


# ------------------------------------------------------- customer cancellation
def test_cancelling_a_paid_booking_refunds_it_in_full(client, customer, ticket, fake_gateway) -> None:
    fake_gateway.refund_status = "processed"
    booking, _ = paid(client, fake_gateway, customer, ticket)
    assert state(ticket.id) == (0, 2)

    response = cancel(client, customer, booking["id"])

    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    (refund,) = rows(Refund)
    assert (refund.status, refund.reason, refund.amount_paise) == (PROCESSED, RefundReason.CUSTOMER_CANCEL, 40_000)
    assert refund.provider_refund_id.startswith("rfnd_FAKE") and refund.processed_at is not None
    assert rows(Payment)[0].status == REFUNDED
    assert state(ticket.id) == (0, 0) and audit() == []
    assert fake_gateway.refunds == [
        {"payment_id": PAY, "amount_paise": 40_000, "receipt": f"eventora-refund-{refund.id}", "notes": {"refund_id": str(refund.id)}}
    ]


def test_a_refund_razorpay_is_still_processing_is_completed_by_the_webhook(client, customer, ticket, fake_gateway) -> None:
    booking, _ = paid(client, fake_gateway, customer, ticket)  # the fake answers 'pending'
    cancel(client, customer, booking["id"])
    (refund,) = rows(Refund)
    assert refund.status == PENDING and refund.provider_refund_id is not None  # submitted, awaiting the event
    assert rows(Payment)[0].status == CAPTURED
    assert run_processor(fake_gateway) == {} and fake_gateway.refund_calls == 1  # not sent twice

    done = webhook(client, refund_event("refund.processed", refund.provider_refund_id, PAY, 40_000))

    assert done.json() == {"status": "processed"}
    assert rows(Refund)[0].status == PROCESSED and rows(Payment)[0].status == REFUNDED


def test_a_second_cancel_is_refused_and_refunds_once(client, customer, ticket, fake_gateway) -> None:
    fake_gateway.refund_status = "processed"
    booking, _ = paid(client, fake_gateway, customer, ticket)
    cancel(client, customer, booking["id"])

    again = cancel(client, customer, booking["id"])

    assert again.status_code == 409
    assert len(rows(Refund)) == 1 and fake_gateway.refund_calls == 1
    assert run_processor(fake_gateway) == {} and fake_gateway.refund_calls == 1


def test_a_paid_booking_cannot_be_cancelled_once_the_event_started(client, customer, ticket, event, fake_gateway) -> None:
    booking, _ = paid(client, fake_gateway, customer, ticket)
    sql("UPDATE events SET start_datetime = now() - interval '1 hour' WHERE id = :id", id=event.id)

    response = cancel(client, customer, booking["id"])

    assert response.status_code == 409 and "already started" in response.json()["detail"]
    assert booking_status(client, customer, booking["id"]) == "confirmed"
    assert rows(Refund) == [] and state(ticket.id) == (0, 2)


def test_cancelling_an_unpaid_booking_creates_no_refund(client, customer, ticket, fake_gateway) -> None:
    booking, _ = book_and_order(client, customer, ticket)

    assert cancel(client, customer, booking["id"]).status_code == 200
    assert rows(Refund) == [] and fake_gateway.refund_calls == 0


def test_cancelling_a_free_booking_creates_no_refund(client, customer, event, make_ticket_type, fake_gateway) -> None:
    free = make_ticket_type(event, name="Free", price_paise=0)
    payload = {"items": [{"ticket_type_id": free.id, "quantity": 1}]}
    booking = client.post(f"{API}/bookings", json=payload, headers=customer.headers).json()
    client.post(f"{API}/bookings/{booking['id']}/confirm-free", headers=customer.headers)

    assert cancel(client, customer, booking["id"]).status_code == 200
    assert rows(Refund) == [] and state(free.id) == (0, 0)


# ------------------------------------------------------------ event cancellation
def test_cancelling_an_event_refunds_only_the_paid_bookings(
    client, org, customer, other_customer, event, ticket, make_ticket_type, fake_gateway
) -> None:
    fake_gateway.refund_status = "processed"
    free = make_ticket_type(event, name="Free", price_paise=0)
    paid_booking, _ = paid(client, fake_gateway, customer, ticket)
    pending_booking, _ = book_and_order(client, other_customer, ticket, 1)
    free_booking = client.post(f"{API}/bookings", json={"items": [{"ticket_type_id": free.id, "quantity": 1}]}, headers=other_customer.headers).json()
    client.post(f"{API}/bookings/{free_booking['id']}/confirm-free", headers=other_customer.headers)

    assert client.post(f"{API}/events/{event.id}/cancel", headers=org.headers).status_code == 200

    (refund,) = rows(Refund)
    assert (refund.reason, refund.status, refund.amount_paise) == (RefundReason.EVENT_CANCELLED, PROCESSED, 40_000)
    assert rows(Payment)[0].status == REFUNDED
    assert state(ticket.id) == (0, 0) and state(free.id) == (0, 0) and audit() == []
    for account, booking in ((customer, paid_booking), (other_customer, pending_booking), (other_customer, free_booking)):
        assert booking_status(client, account, booking["id"]) == "cancelled"


# -------------------------------------------------------------- late payments
def test_a_late_payment_is_refunded_automatically(client, customer, ticket, fake_gateway) -> None:
    fake_gateway.refund_status = "processed"
    booking, order = book_and_order(client, customer, ticket)
    sql("UPDATE bookings SET expires_at = now() - interval '1 minute' WHERE id = :id", id=booking["id"])

    response = verify(client, fake_gateway, customer, order)

    assert response.status_code == 409
    (refund,) = rows(Refund)
    assert (refund.reason, refund.status) == (RefundReason.LATE_PAYMENT, PROCESSED)
    assert rows(Payment)[0].status == REFUNDED and state(ticket.id) == (0, 0) and audit() == []


# ----------------------------------------------------------- gateway outcomes
def test_a_refusal_fails_the_refund_without_retrying(client, customer, ticket, fake_gateway) -> None:
    fake_gateway.refund_error = GatewayRejectedError("no")
    booking, _ = paid(client, fake_gateway, customer, ticket)

    cancel(client, customer, booking["id"])

    (refund,) = rows(Refund)
    assert refund.status == FAILED and refund.failure_reason == "Razorpay rejected the refund"
    assert rows(Payment)[0].status == CAPTURED  # the money is still ours until a human acts
    assert booking_status(client, customer, booking["id"]) == "cancelled"  # the customer's cancel stands
    run_processor(fake_gateway)
    assert fake_gateway.refund_calls == 1


def test_an_outage_is_retried_after_the_back_off(client, customer, ticket, fake_gateway) -> None:
    fake_gateway.refund_error = GatewayError("down")
    booking, _ = paid(client, fake_gateway, customer, ticket)
    cancel(client, customer, booking["id"])
    (refund,) = rows(Refund)
    assert (refund.status, refund.attempts, refund.provider_refund_id) == (PENDING, 1, None)
    assert "unavailable" in refund.failure_reason

    assert run_processor(fake_gateway) == {}  # still inside the back-off window
    assert fake_gateway.refund_calls == 1

    sql("UPDATE refunds SET updated_at = now() - interval '10 minutes' WHERE id = :id", id=refund.id)
    fake_gateway.refund_error, fake_gateway.refund_status = None, "processed"
    assert run_processor(fake_gateway) == {"processed": 1}

    refund = rows(Refund)[0]
    assert (refund.status, refund.attempts, refund.failure_reason) == (PROCESSED, 2, None)
    assert rows(Payment)[0].status == REFUNDED


def test_the_processor_gives_up_after_the_maximum_attempts(client, customer, ticket, fake_gateway) -> None:
    fake_gateway.refund_error = GatewayError("down")
    booking, _ = paid(client, fake_gateway, customer, ticket)
    cancel(client, customer, booking["id"])
    sql("UPDATE refunds SET attempts = :n, updated_at = now() - interval '10 minutes'", n=refund_service.MAX_ATTEMPTS)

    assert run_processor(fake_gateway) == {"failed": 1}

    (refund,) = rows(Refund)
    assert refund.status == FAILED and "Gave up" in refund.failure_reason
    assert fake_gateway.refund_calls == 1  # no further call was made


def test_a_payment_that_is_no_longer_captured_is_not_refunded_again(make_payment, make_refund, fake_gateway) -> None:
    refund = make_refund(make_payment(status=REFUNDED))

    assert run_processor(fake_gateway) == {"failed": 1}

    assert rows(Refund)[0].failure_reason == "Payment is not refundable" and refund.id == rows(Refund)[0].id
    assert fake_gateway.refund_calls == 0


@pytest.mark.parametrize("attempt", range(3))
def test_two_processors_never_refund_twice(attempt, make_payment, make_refund, fake_gateway) -> None:
    refund = make_refund(make_payment(status=CAPTURED))
    fake_gateway.refund_status, fake_gateway.refund_delay = "processed", 0.3  # the winner is still calling Razorpay
    barrier = threading.Barrier(2)

    def run() -> str:
        barrier.wait(timeout=15)
        with SessionLocal() as db:
            return refund_service.process_refund(db, fake_gateway, refund.id).value

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = Counter(f.result(timeout=60) for f in [pool.submit(run), pool.submit(run)])

    assert outcomes == {"processed": 1, "skipped": 1}
    assert fake_gateway.refund_calls == 1  # the customer is refunded exactly once


# ------------------------------------------------ recovery from an ambiguous retry
def test_a_failed_refund_that_really_succeeded_is_recovered_by_the_webhook(client, make_payment, make_refund) -> None:
    payment = make_payment(status=CAPTURED)
    make_refund(payment, status=FAILED)  # a retry was rejected as 'already refunded'; no provider id was stored

    done = webhook(client, refund_event("refund.processed", "rfnd_REAL000001", payment.provider_payment_id, payment.amount_paise))

    assert done.json() == {"status": "processed"}
    (refund,) = rows(Refund)
    assert refund.status == PROCESSED and refund.provider_refund_id == "rfnd_REAL000001"
    assert rows(Payment)[0].status == REFUNDED


def test_a_possible_double_refund_is_flagged_for_a_human(client, make_payment, make_refund) -> None:
    payment = make_payment(status=CAPTURED)
    make_refund(payment, status=FAILED, provider_refund_id="rfnd_OLD0000001")
    make_refund(payment)  # a newer, active refund

    done = webhook(client, refund_event("refund.processed", "rfnd_OLD0000001", payment.provider_payment_id, payment.amount_paise))

    assert done.json() == {"status": "failed"}
    assert [r.status for r in rows(Refund)] == [FAILED, PENDING]
    assert rows(Payment)[0].status == CAPTURED


# ---------------------------------------------------------------- admin listing
def test_admins_can_list_refunds_and_filter_by_status(client, admin, make_payment, make_refund) -> None:
    make_refund(make_payment(status=CAPTURED), status=FAILED)
    make_refund(make_payment(status=CAPTURED))
    make_refund(make_payment(status=CAPTURED), status=PROCESSED)

    everything = client.get(f"{API}/admin/refunds", headers=admin.headers).json()
    failed = client.get(f"{API}/admin/refunds", params={"status": "failed"}, headers=admin.headers).json()

    assert everything["total"] == 3 and [r["status"] for r in failed["items"]] == ["failed"]
    assert {"id", "payment_id", "amount_paise", "reason", "status", "provider_refund_id", "failure_reason", "attempts", "created_at", "processed_at"} == set(everything["items"][0])


def test_the_refund_list_is_admin_only_and_validates_input(client, org, customer, admin) -> None:
    assert client.get(f"{API}/admin/refunds").status_code == 401
    assert client.get(f"{API}/admin/refunds", headers=customer.headers).status_code == 403
    assert client.get(f"{API}/admin/refunds", headers=org.headers).status_code == 403
    for params in ({"status": "done"}, {"page": 0}, {"page_size": 101}):
        assert client.get(f"{API}/admin/refunds", params=params, headers=admin.headers).status_code == 422