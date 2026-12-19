import hashlib
import hmac
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.core import redis_client
from app.core.config import get_settings
from app.database.session import SessionLocal
from app.main import app
from app.models.event import EventStatus
from app.models.payment import Payment, PaymentStatus, Refund, RefundStatus
from app.models.ticket_type import TicketType
from app.repositories import payment_repository
from app.services import booking_service, payment_service, refund_service
from app.services.payment_gateway import GatewayError, GatewayRejectedError

API = "/api/v1"
PAY = "pay_TEST0000000001"
CREATED, CANCELLED, CAPTURED, REFUNDED = (
    PaymentStatus.CREATED, PaymentStatus.CANCELLED, PaymentStatus.CAPTURED, PaymentStatus.REFUNDED,
)


# ------------------------------------------------------------------ helpers
def outage(statement: str = "SELECT 1") -> OperationalError:
    return OperationalError(statement, {}, Exception("simulated outage"))


def sign(order_id: str, payment_id: str = PAY) -> str:
    secret = get_settings().razorpay_key_secret.get_secret_value()
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def start(client: TestClient, account, ticket_type, quantity: int = 2) -> tuple[dict, dict]:
    payload = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    booking = client.post(f"{API}/bookings", json=payload, headers=account.headers).json()
    order = client.post(f"{API}/bookings/{booking['id']}/payments", headers=account.headers)
    assert order.status_code == 201, order.text
    return booking, order.json()


def verify(client: TestClient, account, order: dict, payment_id: str = PAY, signature: str | None = None):
    body = {
        "razorpay_order_id": order["razorpay_order_id"],
        "razorpay_payment_id": payment_id,
        "razorpay_signature": signature or sign(order["razorpay_order_id"], payment_id),
    }
    return client.post(f"{API}/payments/verify", json=body, headers=account.headers)


def webhook(client: TestClient, payload: dict, event_id: str = "evt_F1", signature: str | None = None):
    raw = json.dumps(payload, separators=(",", ":")).encode()
    secret = get_settings().razorpay_webhook_secret.get_secret_value()
    signature = signature or hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post(
        f"{API}/webhooks/razorpay", content=raw,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": event_id},
    )


def captured_payload(order: dict, payment_id: str = PAY) -> dict:
    return {"entity": "event", "event": "payment.captured", "payload": {"payment": {"entity": {
        "id": payment_id, "entity": "payment", "amount": order["amount_paise"], "currency": "INR",
        "status": "captured", "order_id": order["razorpay_order_id"]}}}}


def refund_payload(refund_id: str, provider_payment_id: str, amount: int) -> dict:
    return {"entity": "event", "event": "refund.processed", "payload": {
        "refund": {"entity": {"id": refund_id, "entity": "refund", "amount": amount, "currency": "INR",
                              "payment_id": provider_payment_id, "status": "processed"}}}}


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


def booking_status(client: TestClient, account, booking_id: int) -> str:
    return client.get(f"{API}/bookings/{booking_id}", headers=account.headers).json()["status"]


@pytest.fixture(autouse=True)
def fresh_breaker():
    redis_client.reset_breaker()
    yield
    redis_client.reset_breaker()


@pytest.fixture
def quiet_client(clean_db):
    """Returns the 500 a real client would see, instead of re-raising the server's exception."""
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def ticket(org, make_event, make_ticket_type):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    return make_ticket_type(event, name="General", price_paise=20_000, quantity_total=10)


# ===================================================== database failures
def test_a_database_error_while_settling_changes_nothing_and_the_retry_works(
    client, quiet_client, customer, ticket, fake_gateway, monkeypatch
) -> None:
    booking, order = start(client, customer, ticket)
    fake_gateway.add_payment(PAY, order["razorpay_order_id"], order["amount_paise"], "captured")
    real = booking_service.confirm_locked

    def explode(*args, **kwargs):
        raise outage("UPDATE ticket_types")

    monkeypatch.setattr(booking_service, "confirm_locked", explode)
    failed = verify(quiet_client, customer, order)

    assert failed.status_code == 500 and "simulated outage" not in failed.text  # no internals leak
    assert booking_status(client, customer, booking["id"]) == "pending"
    assert state(ticket.id) == (2, 0) and rows(Payment)[0].status == CREATED and rows(Refund) == []

    monkeypatch.setattr(booking_service, "confirm_locked", real)
    retry = verify(quiet_client, customer, order)

    assert retry.status_code == 200 and retry.json()["booking_status"] == "confirmed"
    assert state(ticket.id) == (0, 2) and audit() == []


def test_a_database_error_after_razorpay_created_the_order_is_recoverable(
    client, quiet_client, customer, ticket, fake_gateway, monkeypatch
) -> None:
    booking = client.post(
        f"{API}/bookings", json={"items": [{"ticket_type_id": ticket.id, "quantity": 1}]}, headers=customer.headers
    ).json()
    real = payment_service._store_order

    def explode(*args, **kwargs):
        raise outage("UPDATE payments")

    monkeypatch.setattr(payment_service, "_store_order", explode)
    failed = quiet_client.post(f"{API}/bookings/{booking['id']}/payments", headers=customer.headers)

    assert failed.status_code == 500
    assert len(fake_gateway.orders) == 1  # the order exists at Razorpay but we never recorded it
    (payment,) = rows(Payment)
    assert payment.status == PaymentStatus.INITIATED and payment.provider_order_id is None

    immediate = quiet_client.post(f"{API}/bookings/{booking['id']}/payments", headers=customer.headers)
    assert immediate.status_code == 409 and len(fake_gateway.orders) == 1  # still "being set up": no second order

    monkeypatch.setattr(payment_service, "_store_order", real)
    sql("UPDATE payments SET updated_at = now() - interval '10 minutes'")  # the crashed attempt goes stale
    retry = quiet_client.post(f"{API}/bookings/{booking['id']}/payments", headers=customer.headers)

    assert retry.status_code == 201
    assert [p.status for p in rows(Payment)] == [PaymentStatus.FAILED, CREATED]
    assert len(fake_gateway.orders) == 2  # one orphaned unpaid order, one real one


def test_a_database_error_in_the_webhook_returns_500_and_the_retry_succeeds(
    client, customer, ticket, fake_gateway, monkeypatch
) -> None:
    booking, order = start(client, customer, ticket)
    real = payment_service.settle_captured_payment

    def explode(*args, **kwargs):
        raise outage("UPDATE bookings")

    monkeypatch.setattr(payment_service, "settle_captured_payment", explode)
    first = webhook(client, captured_payload(order))

    assert first.status_code == 500
    assert booking_status(client, customer, booking["id"]) == "pending" and state(ticket.id) == (2, 0)

    monkeypatch.setattr(payment_service, "settle_captured_payment", real)
    retry = webhook(client, captured_payload(order))  # Razorpay redelivers the same event id

    assert retry.json() == {"status": "processed"}
    assert booking_status(client, customer, booking["id"]) == "confirmed" and audit() == []


def test_a_refund_whose_result_was_lost_is_reconciled_by_the_webhook(
    client, make_payment, make_refund, fake_gateway, monkeypatch
) -> None:
    """Razorpay refunded, but our database failed before recording it. The whole ambiguity, end to end."""
    payment = make_payment(status=CAPTURED)
    refund = make_refund(payment)
    real, calls = payment_repository.get_refund_for_update, {"n": 0}

    def flaky(db, refund_id):
        calls["n"] += 1
        if calls["n"] == 2:  # the 2nd lookup is "record the result", after the Razorpay call
            raise outage("SELECT refunds")
        return real(db, refund_id)

    monkeypatch.setattr(payment_repository, "get_refund_for_update", flaky)
    with pytest.raises(OperationalError):
        with SessionLocal() as db:
            refund_service.process_refund(db, fake_gateway, refund.id)

    stored = rows(Refund)[0]
    assert (stored.status, stored.attempts, stored.provider_refund_id) == (RefundStatus.PENDING, 1, None)
    assert fake_gateway.refund_calls == 1  # the refund exists at Razorpay; we do not know it

    monkeypatch.setattr(payment_repository, "get_refund_for_update", real)
    with SessionLocal() as db:
        assert refund_service.process_pending_refunds(db, fake_gateway) == {}  # inside the back-off: not re-sent
    assert fake_gateway.refund_calls == 1

    sql("UPDATE refunds SET updated_at = now() - interval '10 minutes'")
    fake_gateway.refund_error = GatewayRejectedError("already refunded")  # what the retry would really get
    with SessionLocal() as db:
        assert dict(refund_service.process_pending_refunds(db, fake_gateway)) == {"failed": 1}
    assert rows(Refund)[0].status == RefundStatus.FAILED

    done = webhook(client, refund_payload("rfnd_REAL000001", payment.provider_payment_id, payment.amount_paise))

    assert done.json() == {"status": "processed"}
    assert rows(Refund)[0].status == RefundStatus.PROCESSED and rows(Payment)[0].status == REFUNDED


# =========================================================== redis failures
class SpyRedis:
    """Fails loudly if anything at all calls it."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __getattr__(self, name: str):
        def record(*args, **kwargs):
            self.calls.append(name)
            raise AssertionError(f"Redis.{name} was called")

        return record


class DeadRedis:
    def set(self, *args, **kwargs):
        raise redis.exceptions.TimeoutError("simulated outage")

    get = delete = set


def test_the_payment_flow_never_touches_redis(client, customer, ticket, fake_gateway, monkeypatch) -> None:
    spy = SpyRedis()
    monkeypatch.setattr(redis_client, "_client", lambda: spy)
    fake_gateway.refund_status = "processed"

    booking, order = start(client, customer, ticket)
    fake_gateway.add_payment(PAY, order["razorpay_order_id"], order["amount_paise"], "captured")
    assert verify(client, customer, order).status_code == 200
    assert client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers).status_code == 200

    assert spy.calls == []  # payments are exact without Redis: the database decides everything
    assert rows(Refund)[0].status == RefundStatus.PROCESSED


def test_a_dead_redis_does_not_stop_a_booking_payment_or_confirmation(
    client, customer, ticket, fake_gateway, monkeypatch
) -> None:
    monkeypatch.setattr(redis_client, "_client", lambda: DeadRedis())
    payload = {"items": [{"ticket_type_id": ticket.id, "quantity": 2}]}

    booking = client.post(
        f"{API}/bookings", json=payload, headers={**customer.headers, "Idempotency-Key": "outage-key-0001"}
    )
    assert booking.status_code == 201  # idempotency is best effort and fails open

    order = client.post(f"{API}/bookings/{booking.json()['id']}/payments", headers=customer.headers).json()
    fake_gateway.add_payment(PAY, order["razorpay_order_id"], order["amount_paise"], "captured")

    assert verify(client, customer, order).status_code == 200
    assert booking_status(client, customer, booking.json()["id"]) == "confirmed"
    assert state(ticket.id) == (0, 2) and audit() == []


# ====================================================== races and mid-flight
@pytest.mark.parametrize("how", ["cancel", "expire"])
def test_a_booking_that_dies_during_order_creation_leaves_no_live_payment(
    how, client, customer, ticket, fake_gateway
) -> None:
    booking = client.post(
        f"{API}/bookings", json={"items": [{"ticket_type_id": ticket.id, "quantity": 2}]}, headers=customer.headers
    ).json()

    def die() -> None:  # runs while the request is inside the Razorpay call, holding no locks
        with SessionLocal() as db:
            if how == "cancel":
                booking_service.cancel_booking(db, customer.user, booking["id"])
            else:
                db.execute(text("UPDATE bookings SET expires_at = now() - interval '1 minute' WHERE id = :id"), {"id": booking["id"]})
                db.commit()
                booking_service.expire_stale_bookings(db)

    fake_gateway.during_create_order = die
    response = client.post(f"{API}/bookings/{booking['id']}/payments", headers=customer.headers)
    fake_gateway.during_create_order = None

    assert response.status_code == 409
    (payment,) = rows(Payment)
    assert payment.status == CANCELLED  # not left 'created' on a dead booking
    assert payment.provider_order_id.startswith("order_FAKE")  # but the order is recorded
    assert booking_status(client, customer, booking["id"]) == ("cancelled" if how == "cancel" else "expired")

    # The order exists at Razorpay: if the customer pays it anyway, the money comes back.
    order = {"razorpay_order_id": payment.provider_order_id, "amount_paise": payment.amount_paise}
    fake_gateway.add_payment(PAY, order["razorpay_order_id"], order["amount_paise"], "captured")
    late = verify(client, customer, order)

    assert late.status_code == 409 and "refund" in late.json()["detail"]
    assert rows(Payment)[0].status == CAPTURED and len(rows(Refund)) == 1
    assert state(ticket.id) == (0, 0) and audit() == []


@pytest.mark.parametrize("attempt", range(3))
def test_the_browser_and_the_webhook_racing_confirm_exactly_once(attempt, client, customer, ticket, fake_gateway) -> None:
    booking, order = start(client, customer, ticket)
    fake_gateway.add_payment(PAY, order["razorpay_order_id"], order["amount_paise"], "captured")
    barrier = threading.Barrier(2)

    def browser() -> int:
        with TestClient(app) as own:
            barrier.wait(timeout=15)
            return verify(own, customer, order).status_code

    def razorpay() -> int:
        with TestClient(app) as own:
            barrier.wait(timeout=15)
            return webhook(own, captured_payload(order), event_id=f"evt_RACE{attempt}").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [f.result(timeout=60) for f in [pool.submit(browser), pool.submit(razorpay)]]

    assert results == [200, 200]  # neither is an error: the second finds the work done
    assert booking_status(client, customer, booking["id"]) == "confirmed"
    assert state(ticket.id) == (0, 2) and rows(Refund) == [] and audit() == []
    assert rows(Payment)[0].provider_payment_id == PAY


# ============================================================ log hygiene
def test_secrets_and_signatures_never_appear_in_logs(client, customer, ticket, fake_gateway, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    booking, order = start(client, customer, ticket)
    fake_gateway.add_payment(PAY, order["razorpay_order_id"], order["amount_paise"], "captured")

    verify(client, customer, order, signature="a1b2" * 16)          # a forged signature
    webhook(client, captured_payload(order), signature="c3d4" * 16)  # a forged webhook
    fake_gateway.error = GatewayError("provider-detail-xyz")
    client.post(  # an outage during order creation
        f"{API}/bookings/{client.post(f'{API}/bookings', json={'items': [{'ticket_type_id': ticket.id, 'quantity': 1}]}, headers=customer.headers).json()['id']}/payments",
        headers=customer.headers,
    )
    assert verify(client, customer, order).status_code == 200      # and a real success

    settings = get_settings()
    for secret in (settings.razorpay_key_secret.get_secret_value(), settings.razorpay_webhook_secret.get_secret_value()):
        assert secret not in caplog.text
    for forged in ("a1b2" * 16, "c3d4" * 16, "provider-detail-xyz"):
        assert forged not in caplog.text