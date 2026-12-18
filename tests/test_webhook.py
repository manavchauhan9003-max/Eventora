import hashlib
import hmac
import json
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import Settings, get_settings
from app.database.session import SessionLocal
from app.main import app
from app.models.event import EventStatus
from app.models.payment import Payment, PaymentStatus, PaymentWebhookEvent, Refund, RefundReason, RefundStatus
from app.models.ticket_type import TicketType
from app.routers import webhooks as webhook_router
from app.schemas.booking import BookingCreate, BookingItemCreate
from app.services import booking_service, payment_service, webhook_service

API = "/api/v1"
URL = f"{API}/webhooks/razorpay"
PAY, EVT = "pay_TEST0000000001", "evt_TEST0000000001"


# ------------------------------------------------------------------ helpers
def sign(raw: bytes, secret: str | None = None) -> str:
    secret = secret or get_settings().razorpay_webhook_secret.get_secret_value()
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def compact(payload: dict) -> bytes:
    return json.dumps(payload, separators=(",", ":")).encode()


def post(client: TestClient, payload: dict | None = None, *, event_id: str | None = EVT,
         raw: bytes | None = None, signature: str | None = None, sign_it: bool = True):
    raw = compact(payload) if raw is None else raw
    headers = {"Content-Type": "application/json"}
    if sign_it:
        headers["X-Razorpay-Signature"] = signature or sign(raw)
    if event_id is not None:
        headers["X-Razorpay-Event-Id"] = event_id
    return client.post(URL, content=raw, headers=headers)


def payment_event(kind: str, order_id: str, payment_id: str = PAY, amount: int = 0, **entity) -> dict:
    return {"entity": "event", "event": kind, "payload": {"payment": {"entity": {
        "id": payment_id, "entity": "payment", "amount": amount, "currency": "INR",
        "status": "captured", "order_id": order_id, **entity}}}}


def captured(order: dict, payment_id: str = PAY, **entity) -> dict:
    amount = entity.pop("amount", order["amount_paise"])
    return payment_event(
        "payment.captured",
        order["razorpay_order_id"],
        payment_id,
        amount,
        **entity,
    )

def refund_event(kind: str, refund_id: str, provider_payment_id: str, amount: int, status: str = "processed") -> dict:
    return {"entity": "event", "event": kind, "payload": {
        "refund": {"entity": {"id": refund_id, "entity": "refund", "amount": amount, "currency": "INR",
                              "payment_id": provider_payment_id, "status": status}},
        "payment": {"entity": {"id": provider_payment_id, "entity": "payment"}}}}


def start(client: TestClient, account, ticket_type, quantity: int = 2) -> tuple[dict, dict]:
    payload = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    booking = client.post(f"{API}/bookings", json=payload, headers=account.headers).json()
    order = client.post(f"{API}/bookings/{booking['id']}/payments", headers=account.headers)
    assert order.status_code == 201, order.text
    return booking, order.json()


def state(ticket_type_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        t = db.get(TicketType, ticket_type_id)
        return t.quantity_reserved, t.quantity_sold


def rows(model) -> list:
    with SessionLocal() as db:
        return list(db.scalars(select(model).order_by(model.id)))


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


# ------------------------------------------------------ payment.captured
def test_a_captured_event_confirms_the_booking(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)

    response = post(client, captured(order))

    assert response.status_code == 200 and response.json() == {"status": "processed"}
    assert booking_status(client, customer, booking["id"]) == "confirmed"
    assert state(ticket.id) == (0, 2)
    (payment,) = rows(Payment)
    assert payment.status == PaymentStatus.CAPTURED and payment.provider_payment_id == PAY
    (event,) = rows(PaymentWebhookEvent)
    assert (event.provider_event_id, event.event_type, event.attempts) == (EVT, "payment.captured", 1)
    assert event.status.value == "processed" and event.processed_at is not None


def test_a_duplicate_delivery_is_ignored(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)
    post(client, captured(order))

    again = post(client, captured(order))

    assert again.json() == {"status": "duplicate"}
    assert state(ticket.id) == (0, 2)  # sold once
    (event,) = rows(PaymentWebhookEvent)
    assert event.attempts == 2


def test_two_events_for_one_payment_confirm_only_once(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)
    post(client, captured(order), event_id="evt_TEST0000000001")

    second = post(client, {**captured(order), "event": "order.paid"}, event_id="evt_TEST0000000002")

    assert second.json() == {"status": "processed"}  # idempotent, not an error
    assert state(ticket.id) == (0, 2)
    assert len(rows(PaymentWebhookEvent)) == 2 and rows(Refund) == []


def test_order_paid_confirms_like_captured(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)

    post(client, {**captured(order), "event": "order.paid"})

    assert booking_status(client, customer, booking["id"]) == "confirmed"


def test_the_webhook_confirms_even_if_the_browser_never_calls_verify(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)  # the customer closed the tab right after paying

    post(client, captured(order))

    assert booking_status(client, customer, booking["id"]) == "confirmed"


# --------------------------------------------------------- signatures etc.
def test_a_bad_signature_is_rejected_and_changes_nothing(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)

    response = post(client, captured(order), signature="0" * 64)

    assert response.status_code == 400
    assert rows(PaymentWebhookEvent) == [] and state(ticket.id) == (2, 0)
    assert booking_status(client, customer, booking["id"]) == "pending"


def test_missing_wrong_secret_and_tampered_bodies_are_rejected(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)
    raw = compact(captured(order))

    assert post(client, raw=raw, sign_it=False).status_code == 400
    assert post(client, raw=raw, signature=sign(raw, "another-secret")).status_code == 400
    assert post(client, raw=raw + b" ", signature=sign(raw)).status_code == 400
    spaced = json.dumps(captured(order)).encode()  # the same JSON, different bytes
    assert post(client, raw=spaced, signature=sign(raw)).status_code == 400
    assert rows(PaymentWebhookEvent) == [] and state(ticket.id) == (2, 0)


def test_a_missing_event_id_is_rejected(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)

    assert post(client, captured(order), event_id=None).status_code == 400
    assert rows(PaymentWebhookEvent) == []


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2]", b'"text"', b"null"])
def test_signed_but_malformed_payloads_are_rejected(client, raw) -> None:
    assert post(client, raw=raw).status_code == 400


def test_an_oversized_body_is_rejected(client) -> None:
    assert post(client, raw=b"x" * 200_000).status_code == 413


def test_an_unconfigured_webhook_answers_503(client, monkeypatch) -> None:
    unconfigured = Settings(
    _env_file=None,
    postgres_user="u",
    postgres_password="p",
    postgres_db="d",
    secret_key="k" * 40,
    razorpay_webhook_secret=None,
)
    monkeypatch.setattr(webhook_router, "get_settings", lambda: unconfigured)

    assert post(client, {"event": "payment.captured"}).status_code == 503


# ------------------------------------------------- what is not ours / not true
def test_an_unknown_order_is_acknowledged_and_ignored(client) -> None:
    response = post(client, payment_event("payment.captured", "order_NOTOURS00001", amount=100))

    assert response.status_code == 200 and response.json() == {"status": "ignored"}
    assert rows(PaymentWebhookEvent)[0].status.value == "ignored"


@pytest.mark.parametrize("kind", ["payment.authorized", "refund.created", "refund.speed_changed", "something.else"])
def test_other_event_types_are_acknowledged_and_ignored(client, customer, ticket, fake_gateway, kind) -> None:
    booking, order = start(client, customer, ticket)

    response = post(client, {**captured(order), "event": kind})

    assert response.json() == {"status": "ignored"}
    assert booking_status(client, customer, booking["id"]) == "pending" and state(ticket.id) == (2, 0)


def test_a_captured_event_whose_entity_is_not_captured_is_ignored(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)

    response = post(client, captured(order, status="authorized"))

    assert response.json() == {"status": "ignored"} and state(ticket.id) == (2, 0)


@pytest.mark.parametrize("overrides", [{"amount": 1}, {"currency": "USD"}])
def test_mismatched_data_is_recorded_and_never_confirms(client, customer, ticket, fake_gateway, overrides) -> None:
    booking, order = start(client, customer, ticket)

    response = post(client, captured(order, **overrides))

    assert response.status_code == 200 and response.json() == {"status": "failed"}  # acknowledged: no endless retries
    assert booking_status(client, customer, booking["id"]) == "pending" and state(ticket.id) == (2, 0)
    (event,) = rows(PaymentWebhookEvent)
    assert event.status.value == "failed" and "does not match" in event.error
    assert rows(Refund) == []


def test_a_different_payment_id_for_a_paid_order_is_an_anomaly(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)
    post(client, captured(order), event_id="evt_TEST0000000001")

    response = post(client, captured(order, "pay_TEST0000000002"), event_id="evt_TEST0000000002")

    assert response.json() == {"status": "failed"}
    assert rows(Payment)[0].provider_payment_id == PAY and state(ticket.id) == (0, 2)


# ------------------------------------------------------------ late payments
def test_a_late_capture_queues_one_refund_and_does_not_confirm(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)
    sql("UPDATE bookings SET expires_at = now() - interval '1 minute' WHERE id = :id", id=booking["id"])

    post(client, captured(order))
    post(client, captured(order))  # the same event again

    assert booking_status(client, customer, booking["id"]) == "expired"
    assert state(ticket.id) == (0, 0)
    (refund,) = rows(Refund)
    assert (refund.status, refund.reason) == (RefundStatus.PENDING, RefundReason.LATE_PAYMENT)


# ------------------------------------------------------------ payment.failed
def test_a_failed_attempt_is_recorded_without_ending_the_payment(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)

    response = post(client, payment_event("payment.failed", order["razorpay_order_id"], status="failed",
                                          error_description="Card declined by the bank"))

    assert response.json() == {"status": "processed"}
    (payment,) = rows(Payment)
    assert payment.status == PaymentStatus.CREATED and payment.failure_reason == "Card declined by the bank"
    assert booking_status(client, customer, booking["id"]) == "pending"


def test_a_failure_text_is_truncated(client, customer, ticket, fake_gateway) -> None:
    _, order = start(client, customer, ticket)

    post(client, payment_event("payment.failed", order["razorpay_order_id"], status="failed", error_description="x" * 900))

    assert len(rows(Payment)[0].failure_reason) == 200


def test_a_later_success_still_confirms_after_a_failed_attempt(client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)
    post(client, payment_event("payment.failed", order["razorpay_order_id"], status="failed"), event_id="evt_F")

    post(client, captured(order), event_id="evt_C")

    assert booking_status(client, customer, booking["id"]) == "confirmed"
    assert rows(Payment)[0].failure_reason is None


def test_a_failure_arriving_after_a_capture_changes_nothing(client, customer, ticket, fake_gateway) -> None:  # out-of-order delivery
    booking, order = start(client, customer, ticket)
    post(client, captured(order), event_id="evt_C")

    response = post(client, payment_event("payment.failed", order["razorpay_order_id"], status="failed"), event_id="evt_F")

    assert response.json() == {"status": "ignored"}
    (payment,) = rows(Payment)
    assert payment.status == PaymentStatus.CAPTURED and payment.failure_reason is None
    assert booking_status(client, customer, booking["id"]) == "confirmed"


def test_a_failure_for_an_unknown_order_is_ignored(client) -> None:
    assert post(client, payment_event("payment.failed", "order_NOTOURS00001", status="failed")).json() == {"status": "ignored"}


# ---------------------------------------------------------- retry on failure
def test_a_processing_crash_returns_500_and_the_retry_succeeds(client, customer, ticket, fake_gateway, monkeypatch) -> None:
    booking, order = start(client, customer, ticket)
    real_dispatch = webhook_service._dispatch

    def explode(*args, **kwargs):
        raise RuntimeError("database went away")

    monkeypatch.setattr(webhook_service, "_dispatch", explode)
    first = post(client, captured(order))
    monkeypatch.setattr(webhook_service, "_dispatch", real_dispatch)

    assert first.status_code == 500
    (event,) = rows(PaymentWebhookEvent)
    assert event.status.value == "failed" and booking_status(client, customer, booking["id"]) == "pending"

    retry = post(client, captured(order))  # Razorpay retries the same event id

    assert retry.status_code == 200 and retry.json() == {"status": "processed"}
    assert booking_status(client, customer, booking["id"]) == "confirmed"
    (event,) = rows(PaymentWebhookEvent)
    assert event.status.value == "processed" and event.attempts == 2


# -------------------------------------------------------------- refund events
@pytest.fixture
def refundable(make_payment, make_refund):
    payment = make_payment(status=PaymentStatus.CAPTURED)
    return payment, make_refund(payment)


def test_refund_processed_completes_our_refund(client, refundable) -> None:
    payment, refund = refundable

    response = post(client, refund_event("refund.processed", "rfnd_TEST0000001", payment.provider_payment_id, refund.amount_paise))

    assert response.json() == {"status": "processed"}
    (stored,) = rows(Refund)
    assert stored.status == RefundStatus.PROCESSED and stored.provider_refund_id == "rfnd_TEST0000001"
    assert stored.processed_at is not None
    assert rows(Payment)[0].status == PaymentStatus.REFUNDED


def test_a_duplicate_refund_event_is_harmless(client, refundable) -> None:
    payment, refund = refundable
    event = refund_event("refund.processed", "rfnd_TEST0000001", payment.provider_payment_id, refund.amount_paise)
    post(client, event, event_id="evt_R1")

    assert post(client, event, event_id="evt_R1").json() == {"status": "duplicate"}
    assert post(client, event, event_id="evt_R2").json() == {"status": "processed"}  # a new event, same refund
    assert rows(Payment)[0].status == PaymentStatus.REFUNDED


def test_refund_processed_with_a_different_amount_is_an_anomaly(client, refundable) -> None:
    payment, refund = refundable

    response = post(client, refund_event("refund.processed", "rfnd_TEST0000001", payment.provider_payment_id, refund.amount_paise - 1))

    assert response.json() == {"status": "failed"}
    assert rows(Refund)[0].status == RefundStatus.PENDING and rows(Payment)[0].status == PaymentStatus.CAPTURED


def test_refund_failed_marks_our_refund_failed(client, refundable) -> None:
    payment, refund = refundable

    post(client, refund_event("refund.failed", "rfnd_TEST0000001", payment.provider_payment_id, refund.amount_paise, "failed"))

    (stored,) = rows(Refund)
    assert stored.status == RefundStatus.FAILED and stored.failure_reason == "Refund failed at the provider"
    assert rows(Payment)[0].status == PaymentStatus.CAPTURED


def test_a_failure_after_a_processed_refund_changes_nothing(client, refundable) -> None:
    payment, refund = refundable
    post(client, refund_event("refund.processed", "rfnd_TEST0000001", payment.provider_payment_id, refund.amount_paise), event_id="evt_R1")

    response = post(client, refund_event("refund.failed", "rfnd_TEST0000001", payment.provider_payment_id, refund.amount_paise, "failed"), event_id="evt_R2")

    assert response.json() == {"status": "ignored"} and rows(Refund)[0].status == RefundStatus.PROCESSED


def test_refunds_we_did_not_issue_are_ignored(client, make_payment) -> None:
    payment = make_payment(status=PaymentStatus.CAPTURED)  # no refund row: refunded from the Dashboard

    assert post(client, refund_event("refund.processed", "rfnd_DASH0000001", payment.provider_payment_id, 100)).json() == {"status": "ignored"}
    assert post(client, refund_event("refund.processed", "rfnd_X", "pay_UNKNOWN0001", 100), event_id="evt_2").json() == {"status": "ignored"}
    assert rows(Payment)[0].status == PaymentStatus.CAPTURED


# ----------------------------------------------------------------- the race
@pytest.mark.parametrize("attempt", range(3))
def test_simultaneous_identical_deliveries_confirm_once(attempt, make_user, make_event, make_ticket_type, fake_gateway) -> None:
    customer = make_user(f"buyer{attempt}@example.com")
    ticket = make_ticket_type(make_event(status=EventStatus.PUBLISHED), price_paise=20_000, quantity_total=10)
    with SessionLocal() as db:
        booking = booking_service.create_booking(
            db, customer, BookingCreate(items=[BookingItemCreate(ticket_type_id=ticket.id, quantity=3)])
        )
        payment = payment_service.create_payment_order(db, fake_gateway, customer, booking.id).payment
        order = {"razorpay_order_id": payment.provider_order_id, "amount_paise": payment.amount_paise}
    raw = compact(captured(order))
    barrier = threading.Barrier(2)

    def deliver() -> str:
        with TestClient(app) as own_client:
            barrier.wait(timeout=15)
            return post(own_client, raw=raw).json()["status"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = Counter(f.result(timeout=60) for f in [pool.submit(deliver), pool.submit(deliver)])

    assert set(outcomes) <= {"processed", "duplicate"} and outcomes["processed"] >= 1
    assert state(ticket.id) == (0, 3)  # sold once, however the two deliveries interleaved
    assert len(rows(PaymentWebhookEvent)) == 1 and rows(Refund) == []


