import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.database.session import SessionLocal
from app.models.event import EventStatus
from app.models.ticket_type import TicketType

API = "/api/v1"


def state(ticket_type_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        t = db.get(TicketType, ticket_type_id)
        return t.quantity_reserved, t.quantity_sold


def book(client: TestClient, account, ticket_type, quantity: int = 1) -> dict:
    payload = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    response = client.post(f"{API}/bookings", json=payload, headers=account.headers)
    assert response.status_code == 201, response.text
    return response.json()


def confirm_free(client: TestClient, account, booking_id: int):
    return client.post(f"{API}/bookings/{booking_id}/confirm-free", headers=account.headers if account else {})


@pytest.fixture
def free(org, make_event, make_ticket_type):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    return make_ticket_type(event, name="Free", price_paise=0, quantity_total=5)


def test_a_free_booking_is_confirmed_and_tickets_are_sold(client: TestClient, customer, free) -> None:
    booking = book(client, customer, free, 2)
    assert state(free.id) == (2, 0)

    response = confirm_free(client, customer, booking["id"])

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "confirmed" and body["confirmed_at"] is not None
    assert state(free.id) == (0, 2)


def test_confirming_twice_is_harmless(client: TestClient, customer, free) -> None:
    booking = book(client, customer, free, 2)
    confirm_free(client, customer, booking["id"])

    again = confirm_free(client, customer, booking["id"])

    assert again.status_code == 200 and again.json()["status"] == "confirmed"
    assert state(free.id) == (0, 2)  # sold once


def test_a_paid_booking_cannot_be_confirmed_this_way(client: TestClient, customer, org, make_event, make_ticket_type) -> None:
    paid = make_ticket_type(make_event(organizer=org.user, status=EventStatus.PUBLISHED), price_paise=10_000)
    booking = book(client, customer, paid)

    response = confirm_free(client, customer, booking["id"])

    assert response.status_code == 409
    assert client.get(f"{API}/bookings/{booking['id']}", headers=customer.headers).json()["status"] == "pending"


def test_a_free_booking_whose_hold_ran_out_is_expired_not_confirmed(client: TestClient, customer, free) -> None:
    booking = book(client, customer, free, 2)
    with SessionLocal() as db:
        db.execute(text("UPDATE bookings SET expires_at = now() - interval '1 minute' WHERE id = :id"), {"id": booking["id"]})
        db.commit()

    response = confirm_free(client, customer, booking["id"])

    assert response.status_code == 409
    assert client.get(f"{API}/bookings/{booking['id']}", headers=customer.headers).json()["status"] == "expired"
    assert state(free.id) == (0, 0)


def test_a_cancelled_free_booking_cannot_be_confirmed(client: TestClient, customer, free) -> None:
    booking = book(client, customer, free)
    client.post(f"{API}/bookings/{booking['id']}/cancel", headers=customer.headers)

    assert confirm_free(client, customer, booking["id"]).status_code == 409


def test_only_the_owner_can_confirm(client: TestClient, customer, other_customer, org, admin, free) -> None:
    booking = book(client, customer, free)

    assert confirm_free(client, None, booking["id"]).status_code == 401
    assert confirm_free(client, org, booking["id"]).status_code == 403
    assert confirm_free(client, admin, booking["id"]).status_code == 403
    assert confirm_free(client, other_customer, booking["id"]).status_code == 404
    assert confirm_free(client, customer, 9999).status_code == 404
    assert confirm_free(client, customer, 99_999_999_999_999).status_code == 422
    assert state(free.id) == (1, 0)