from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.config import Settings, get_settings
from app.database.session import SessionLocal
from app.models.booking import Booking
from app.models.event import EventStatus
from app.models.payment import Payment, PaymentStatus
from app.services import booking_service, payment_gateway
from app.services.payment_gateway import GatewayError, GatewayRejectedError

API = "/api/v1"
PUBLISHED = EventStatus.PUBLISHED
CREATED, CANCELLED, FAILED, INITIATED = (
    PaymentStatus.CREATED, PaymentStatus.CANCELLED, PaymentStatus.FAILED, PaymentStatus.INITIATED,
)


def book(client: TestClient, account, ticket_type, quantity: int = 1) -> dict:
    payload = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    response = client.post(f"{API}/bookings", json=payload, headers=account.headers)
    assert response.status_code == 201, response.text
    return response.json()


def pay(client: TestClient, account, booking_id: int, **kwargs):
    return client.post(
        f"{API}/bookings/{booking_id}/payments", headers=account.headers if account else {}, **kwargs
    )


def payments() -> list[Payment]:
    with SessionLocal() as db:
        return list(db.scalars(select(Payment).order_by(Payment.id)))


def booking_row(booking_id: int) -> Booking:
    with SessionLocal() as db:
        return db.get(Booking, booking_id)


def sql(statement: str, **params) -> None:
    with SessionLocal() as db:
        db.execute(text(statement), params)
        db.commit()


@pytest.fixture
def event(org, make_event):
    return make_event(organizer=org.user, status=PUBLISHED)


@pytest.fixture
def ticket(event, make_ticket_type):
    return make_ticket_type(event, name="General", price_paise=20_000, quantity_total=10)


# ----------------------------------------------------------------- success
def test_customer_creates_a_payment_order(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket, 2)

    response = pay(client, customer, booking["id"])

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {
        "payment_id", "booking_id", "booking_reference", "status", "amount_paise", "currency",
        "razorpay_key_id", "razorpay_order_id", "hold_expires_at",
    }
    assert body["amount_paise"] == booking["total_paise"] == 40_000
    assert (body["status"], body["currency"]) == ("created", "INR")
    assert body["razorpay_key_id"] == get_settings().razorpay_key_id
    assert body["razorpay_order_id"].startswith("order_")
    assert body["booking_reference"] == booking["reference"]
    assert response.headers["cache-control"] == "no-store"
    assert fake_gateway.orders == [
        {
            "amount_paise": 40_000,
            "receipt": f"eventora-pay-{body['payment_id']}",
            "notes": {"booking_reference": booking["reference"], "payment_id": str(body["payment_id"])},
        }
    ]
    (row,) = payments()
    assert (row.status, row.provider_order_id, row.amount_paise) == (CREATED, body["razorpay_order_id"], 40_000)
    assert row.customer_id == customer.user.id


def test_the_response_never_contains_a_secret(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)

    text_ = pay(client, customer, booking["id"]).text

    assert get_settings().razorpay_key_secret.get_secret_value() not in text_
    assert get_settings().razorpay_webhook_secret.get_secret_value() not in text_


def test_an_amount_sent_by_the_client_is_ignored(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)

    response = pay(client, customer, booking["id"], json={"amount_paise": 1, "amount": 1, "currency": "USD"})

    assert response.status_code == 201
    assert response.json()["amount_paise"] == 20_000
    assert fake_gateway.orders[0]["amount_paise"] == 20_000


def test_asking_twice_returns_the_same_order(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)

    first = pay(client, customer, booking["id"])
    second = pay(client, customer, booking["id"])

    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json()["payment_id"] == first.json()["payment_id"]
    assert second.json()["razorpay_order_id"] == first.json()["razorpay_order_id"]
    assert len(fake_gateway.orders) == 1  # Razorpay was called once
    assert len(payments()) == 1


def test_the_smallest_payable_amount_is_accepted(client: TestClient, customer, event, make_ticket_type, fake_gateway) -> None:
    cheap = make_ticket_type(event, name="Cheap", price_paise=100)

    response = pay(client, customer, book(client, customer, cheap)["id"])

    assert response.status_code == 201
    assert response.json()["amount_paise"] == 100


# ----------------------------------------------------------------- the hold
def set_hold(booking_id: int, *, expires_in: timedelta, created_ago: timedelta | None = None) -> None:
    sql("UPDATE bookings SET expires_at = :e WHERE id = :id", e=datetime.now(UTC) + expires_in, id=booking_id)
    if created_ago is not None:
        sql("UPDATE bookings SET created_at = :c WHERE id = :id", c=datetime.now(UTC) - created_ago, id=booking_id)


def test_creating_an_order_extends_a_short_hold(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)
    set_hold(booking["id"], expires_in=timedelta(minutes=2))
    window = min(get_settings().payment_window_minutes, 60)

    pay(client, customer, booking["id"])

    remaining = booking_row(booking["id"]).expires_at - datetime.now(UTC)
    assert abs(remaining - timedelta(minutes=window)) < timedelta(minutes=1)


def test_a_long_hold_is_never_shortened(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)
    set_hold(booking["id"], expires_in=timedelta(minutes=50))

    pay(client, customer, booking["id"])

    remaining = booking_row(booking["id"]).expires_at - datetime.now(UTC)
    assert remaining > timedelta(minutes=49)


def test_the_total_hold_is_capped_an_hour_after_the_booking(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)
    set_hold(booking["id"], expires_in=timedelta(minutes=1), created_ago=timedelta(minutes=55))

    pay(client, customer, booking["id"])

    remaining = booking_row(booking["id"]).expires_at - datetime.now(UTC)
    assert timedelta(minutes=4) < remaining < timedelta(minutes=6)  # created_at + 60 min, not now + window


# ------------------------------------------------------------------ retries
def test_after_a_recorded_failure_the_customer_gets_a_new_order(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)
    first = pay(client, customer, booking["id"]).json()
    sql("UPDATE payments SET failure_reason = 'card declined' WHERE id = :id", id=first["payment_id"])

    second = pay(client, customer, booking["id"])

    assert second.status_code == 201
    assert second.json()["razorpay_order_id"] != first["razorpay_order_id"]
    old, new = payments()
    assert (old.status, old.failure_reason) == (CANCELLED, "card declined")
    assert new.status == CREATED
    assert len(fake_gateway.orders) == 2


def test_an_abandoned_setup_is_retired_and_replaced(client: TestClient, customer, ticket, make_payment, fake_gateway) -> None:
    booking = book(client, customer, ticket)
    stuck = make_payment(booking_row(booking["id"]), status=INITIATED)
    sql("UPDATE payments SET updated_at = now() - interval '10 minutes' WHERE id = :id", id=stuck.id)

    response = pay(client, customer, booking["id"])

    assert response.status_code == 201
    old, new = payments()
    assert old.status == FAILED and "abandoned" in old.failure_reason
    assert new.status == CREATED


def test_a_setup_that_is_still_in_flight_returns_409(client: TestClient, customer, ticket, make_payment, fake_gateway) -> None:
    booking = book(client, customer, ticket)
    make_payment(booking_row(booking["id"]), status=INITIATED)

    response = pay(client, customer, booking["id"])

    assert response.status_code == 409
    assert "being set up" in response.json()["detail"]
    assert fake_gateway.orders == []


# --------------------------------------------------------- who and what state
def test_unauthenticated_and_wrong_roles_are_refused(client: TestClient, customer, org, admin, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)

    assert pay(client, None, booking["id"]).status_code == 401
    assert pay(client, org, booking["id"]).status_code == 403
    assert pay(client, admin, booking["id"]).status_code == 403
    assert fake_gateway.orders == [] and payments() == []


def test_another_customers_booking_returns_404_and_no_order(client: TestClient, customer, other_customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)

    response = pay(client, other_customer, booking["id"])

    assert response.status_code == 404
    assert fake_gateway.orders == [] and payments() == []


def test_unknown_and_oversized_booking_ids(client: TestClient, customer, fake_gateway) -> None:
    assert pay(client, customer, 9999).status_code == 404
    assert pay(client, customer, 99_999_999_999_999).status_code == 422


def test_a_confirmed_booking_cannot_be_paid_again(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)
    with SessionLocal() as db:
        booking_service.confirm_booking(db, booking["id"])

    response = pay(client, customer, booking["id"])

    assert response.status_code == 409
    assert "confirmed" in response.json()["detail"]
    assert fake_gateway.orders == []


def test_a_cancelled_booking_cannot_be_paid(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)
    client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    assert pay(client, customer, booking["id"]).status_code == 409
    assert fake_gateway.orders == []


def test_a_booking_whose_hold_ran_out_cannot_be_paid(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)
    set_hold(booking["id"], expires_in=timedelta(minutes=-1))

    response = pay(client, customer, booking["id"])

    assert response.status_code == 409
    assert "expired" in response.json()["detail"]
    assert fake_gateway.orders == [] and payments() == []


def test_a_free_booking_cannot_be_paid(client: TestClient, customer, event, make_ticket_type, fake_gateway) -> None:
    free = make_ticket_type(event, name="Free", price_paise=0)

    response = pay(client, customer, book(client, customer, free)["id"])

    assert response.status_code == 409
    assert "free" in response.json()["detail"]
    assert fake_gateway.orders == []


def test_a_total_below_the_minimum_cannot_be_paid(client: TestClient, customer, event, make_ticket_type, fake_gateway) -> None:
    tiny = make_ticket_type(event, name="Tiny", price_paise=50)

    response = pay(client, customer, book(client, customer, tiny)["id"])

    assert response.status_code == 409
    assert "minimum" in response.json()["detail"]


# ---------------------------------------------------------- gateway problems
@pytest.mark.parametrize("error", [GatewayError("secret-provider-detail"), GatewayRejectedError("secret-provider-detail")])
def test_a_gateway_failure_returns_502_and_is_recorded(client: TestClient, customer, ticket, fake_gateway, error) -> None:
    booking = book(client, customer, ticket)
    fake_gateway.error = error

    response = pay(client, customer, booking["id"])

    assert response.status_code == 502
    assert "secret-provider-detail" not in response.text
    (row,) = payments()
    assert row.status == FAILED and row.failure_reason.startswith("Razorpay")
    assert row.provider_order_id is None
    assert client.get(f"{API}/bookings/{booking['id']}", headers=customer.headers).json()["status"] == "pending"


def test_after_an_outage_the_customer_can_simply_try_again(client: TestClient, customer, ticket, fake_gateway) -> None:
    booking = book(client, customer, ticket)
    fake_gateway.error = GatewayError("down")
    assert pay(client, customer, booking["id"]).status_code == 502

    fake_gateway.error = None
    retry = pay(client, customer, booking["id"])

    assert retry.status_code == 201
    assert [p.status for p in payments()] == [FAILED, CREATED]


def test_payments_answer_503_when_razorpay_is_not_configured(client: TestClient, customer, ticket, monkeypatch) -> None:
    for name in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    unconfigured = Settings(_env_file=None, postgres_user="u", postgres_password="p", postgres_db="d", secret_key="k" * 40)
    monkeypatch.setattr(payment_gateway, "get_settings", lambda: unconfigured)
    booking = book(client, customer, ticket)

    response = pay(client, customer, booking["id"])

    assert response.status_code == 503
    assert response.json() == {"detail": "Payments are not configured"}
    assert payments() == []