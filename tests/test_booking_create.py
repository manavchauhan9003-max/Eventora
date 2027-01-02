import re
from datetime import UTC, datetime, timedelta  # you already have this line; make sure datetime is imported
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.models.event import EventStatus

API = "/api/v1"
settings = get_settings()
DRAFT, PENDING, PUBLISHED = EventStatus.DRAFT, EventStatus.PENDING_APPROVAL, EventStatus.PUBLISHED
REJECTED, CANCELLED, COMPLETED = EventStatus.REJECTED, EventStatus.CANCELLED, EventStatus.COMPLETED


def book(client: TestClient, account, *items):
    payload = {"items": [{"ticket_type_id": tt.id, "quantity": qty} for tt, qty in items]}
    return client.post(f"{API}/bookings", json=payload, headers=account.headers if account else {})


def counters(client: TestClient, org, event) -> dict[str, tuple[int, int]]:
    rows = client.get(f"{API}/events/{event.id}/ticket-types/manage", headers=org.headers).json()
    return {t["name"]: (t["quantity_reserved"], t["quantity_sold"]) for t in rows}


@pytest.fixture
def event(org, make_event):
    return make_event(organizer=org.user, status=PUBLISHED)


@pytest.fixture
def general(event, make_ticket_type):
    return make_ticket_type(event, name="General", price_paise=20_000, quantity_total=10)


@pytest.fixture
def vip(event, make_ticket_type):
    return make_ticket_type(event, name="VIP", price_paise=100_000, quantity_total=5)


# ------------------------------------------------------------------ success
def test_customer_books_tickets(client: TestClient, customer, org, event, general) -> None:
    before = datetime.now(UTC)

    response = book(client, customer, (general, 2))

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"
    assert body["event_id"] == event.id
    assert body["total_paise"] == 40_000
    assert re.fullmatch(r"EVT-[A-HJ-NP-Z2-9]{8}", body["reference"])
    assert body["items"] == [
        {"ticket_type_id": general.id, "ticket_type_name": "General", "quantity": 2,
         "unit_price_paise": 20_000, "line_total_paise": 40_000}
    ]
    hold = timedelta(minutes=settings.booking_hold_minutes)
    held_for = datetime.fromisoformat(body["expires_at"]) - before
    assert hold - timedelta(seconds=30) < held_for < hold + timedelta(seconds=30)
    assert counters(client, org, event)["General"] == (2, 0)


def test_multiple_ticket_types_in_one_booking(client: TestClient, customer, org, event, general, vip) -> None:
    response = book(client, customer, (general, 3), (vip, 1))

    assert response.status_code == 201
    body = response.json()
    assert body["total_paise"] == 3 * 20_000 + 100_000
    assert {i["ticket_type_name"]: i["quantity"] for i in body["items"]} == {"General": 3, "VIP": 1}
    assert counters(client, org, event) == {"General": (3, 0), "VIP": (1, 0)}


def test_each_booking_gets_its_own_reference(client: TestClient, customer, general) -> None:
    first = book(client, customer, (general, 1)).json()
    second = book(client, customer, (general, 1)).json()

    assert first["reference"] != second["reference"]


def test_price_changes_after_booking_do_not_change_the_booking(client: TestClient, customer, org, vip) -> None:
    booking = book(client, customer, (vip, 1)).json()

    client.patch(f"{API}/ticket-types/{vip.id}", json={"price_paise": 1}, headers=org.headers)
    stored = client.get(f"{API}/bookings/{booking['id']}", headers=customer.headers).json()

    assert stored["total_paise"] == 100_000
    assert stored["items"][0]["unit_price_paise"] == 100_000


# ---------------------------------------------------------------- inventory
def test_insufficient_inventory_returns_409_with_details(client: TestClient, customer, org, event, vip) -> None:
    response = book(client, customer, (vip, 6))  # only 5 exist

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["message"] == "Not enough tickets available"
    assert detail["shortages"] == [{"ticket_type_id": vip.id, "name": "VIP", "requested": 6, "available": 5}]
    assert counters(client, org, event)["VIP"] == (0, 0)


def test_booking_exactly_the_remaining_tickets_works_then_sells_out(client: TestClient, customer, other_customer, org, event, vip) -> None:
    assert book(client, customer, (vip, 5)).status_code == 201

    response = book(client, other_customer, (vip, 1))

    assert response.status_code == 409
    assert response.json()["detail"]["shortages"][0]["available"] == 0
    assert counters(client, org, event)["VIP"] == (5, 0)


def test_a_failed_line_rolls_back_the_whole_booking(client: TestClient, customer, org, event, general, vip) -> None:
    response = book(client, customer, (general, 2), (vip, 6))  # General fine, VIP short

    assert response.status_code == 409
    assert counters(client, org, event) == {"General": (0, 0), "VIP": (0, 0)}
    assert client.get(f"{API}/bookings", headers=customer.headers).json()["total"] == 0


# ------------------------------------------------------------ business rules
@pytest.mark.parametrize("status", [DRAFT, PENDING, REJECTED, CANCELLED, COMPLETED])
def test_events_that_are_not_published_cannot_be_booked(client: TestClient, customer, org, make_event, make_ticket_type, status) -> None:
    event = make_event(organizer=org.user, status=status)
    ticket_type = make_ticket_type(event)

    assert book(client, customer, (ticket_type, 1)).status_code == 409


def test_an_event_that_already_ended_cannot_be_booked(client: TestClient, customer, org, make_event, make_ticket_type) -> None:
    start = datetime.now(UTC) - timedelta(days=2)
    event = make_event(organizer=org.user, status=PUBLISHED, start_datetime=start)
    ticket_type = make_ticket_type(event)

    assert book(client, customer, (ticket_type, 1)).status_code == 409


@pytest.mark.parametrize(
    "overrides",
    [
        {"is_active": False},
        {"sale_starts_at": datetime.now(UTC) + timedelta(days=2)},
        {"sale_ends_at": datetime.now(UTC) - timedelta(days=2)},
    ],
)
def test_ticket_types_that_are_not_on_sale_are_refused(client: TestClient, customer, org, event, make_ticket_type, overrides) -> None:
    closed = make_ticket_type(event, name="Closed", **overrides)

    response = book(client, customer, (closed, 1))

    assert response.status_code == 409
    assert "Closed" in response.json()["detail"]
    assert counters(client, org, event)["Closed"] == (0, 0)


def test_unknown_ticket_type_returns_422(client: TestClient, customer) -> None:
    response = client.post(f"{API}/bookings", json={"items": [{"ticket_type_id": 9999, "quantity": 1}]}, headers=customer.headers)

    assert response.status_code == 422


def test_ticket_types_from_different_events_cannot_be_mixed(client: TestClient, customer, general, make_ticket_type) -> None:
    other = make_ticket_type()  # its own event

    response = book(client, customer, (general, 1), (other, 1))

    assert response.status_code == 422
    assert "same event" in response.json()["detail"]


def test_too_many_ticket_types_in_one_booking(client: TestClient, customer, event, make_ticket_type) -> None:
    types = [make_ticket_type(event) for _ in range(settings.booking_max_items + 1)]

    assert book(client, customer, *[(t, 1) for t in types]).status_code == 422


def test_quantity_above_the_per_item_limit(client: TestClient, customer, general) -> None:
    assert book(client, customer, (general, settings.booking_max_quantity_per_item + 1)).status_code == 422


# ---------------------------------------------------------- request validation
def test_a_ticket_type_cannot_appear_twice(client: TestClient, customer, general) -> None:
    payload = {"items": [{"ticket_type_id": general.id, "quantity": 1}, {"ticket_type_id": general.id, "quantity": 2}]}

    assert client.post(f"{API}/bookings", json=payload, headers=customer.headers).status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"items": []},
        {"items": [{"ticket_type_id": 1, "quantity": 0}]},
        {"items": [{"ticket_type_id": 1, "quantity": -2}]},
        {"items": [{"ticket_type_id": 1, "quantity": 1.5}]},
        {"items": [{"ticket_type_id": 1}]},
        {"items": [{"ticket_type_id": 0, "quantity": 1}]},
        {"items": [{"ticket_type_id": "abc", "quantity": 1}]},
        {"items": [{"ticket_type_id": 2**40, "quantity": 1}]},
    ],
)
def test_invalid_bodies_are_rejected(client: TestClient, customer, payload) -> None:
    response = client.post(f"{API}/bookings", json=payload, headers=customer.headers)

    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])


@pytest.mark.parametrize(
    "extra",
    [{"status": "confirmed"}, {"customer_id": 99}, {"total_paise": 1}, {"reference": "EVT-HACKED1"}, {"expires_at": "2099-01-01T00:00:00Z"}],
)
def test_client_cannot_set_server_controlled_fields(client: TestClient, customer, general, extra) -> None:
    payload = {"items": [{"ticket_type_id": general.id, "quantity": 1}], **extra}

    response = client.post(f"{API}/bookings", json=payload, headers=customer.headers)

    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "extra_forbidden"


def test_client_cannot_set_a_price(client: TestClient, customer, general) -> None:
    payload = {"items": [{"ticket_type_id": general.id, "quantity": 1, "price_paise": 1}]}

    response = client.post(f"{API}/bookings", json=payload, headers=customer.headers)

    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "extra_forbidden"


# ------------------------------------------------------------------- roles
def test_only_customers_can_book(client: TestClient, org, admin, general) -> None:
    assert book(client, None, (general, 1)).status_code == 401
    assert book(client, org, (general, 1)).status_code == 403  # not even the event's owner
    assert book(client, admin, (general, 1)).status_code == 403


# ------------------------------------------------------------------ reading
def test_customer_reads_their_own_booking(client: TestClient, customer, general) -> None:
    created = book(client, customer, (general, 2)).json()

    response = client.get(f"{API}/bookings/{created['id']}", headers=customer.headers)

    assert response.status_code == 200
    fetched = response.json()
    # Same instant, possibly written with different UTC offsets: compare as datetimes.
    for field in ("expires_at", "created_at"):
        assert datetime.fromisoformat(fetched.pop(field)) == datetime.fromisoformat(created.pop(field))
    assert fetched == created


def test_another_customer_cannot_read_a_booking(client: TestClient, customer, other_customer, general) -> None:
    created = book(client, customer, (general, 1)).json()

    assert client.get(f"{API}/bookings/{created['id']}", headers=other_customer.headers).status_code == 404


def test_reading_bookings_needs_the_customer_role(client: TestClient, customer, org, general) -> None:
    created = book(client, customer, (general, 1)).json()

    assert client.get(f"{API}/bookings/{created['id']}").status_code == 401
    assert client.get(f"{API}/bookings/{created['id']}", headers=org.headers).status_code == 403


def test_unknown_and_malformed_booking_ids(client: TestClient, customer) -> None:
    assert client.get(f"{API}/bookings/9999", headers=customer.headers).status_code == 404
    assert client.get(f"{API}/bookings/abc", headers=customer.headers).status_code == 422


def test_my_bookings_lists_only_my_own_newest_first(client: TestClient, customer, other_customer, general,monkeypatch) -> None:
    monkeypatch.setattr("app.services.booking_service.MAX_PENDING_BOOKINGS_PER_EVENT", 100)
    mine = [book(client, customer, (general, 1)).json()["id"] for _ in range(3)]
    book(client, other_customer, (general, 1))

    body = client.get(f"{API}/bookings", headers=customer.headers).json()

    assert body["total"] == 3
    assert [b["id"] for b in body["items"]] == sorted(mine, reverse=True)


def test_my_bookings_paginates(client: TestClient, customer, general,monkeypatch) -> None:
    monkeypatch.setattr("app.services.booking_service.MAX_PENDING_BOOKINGS_PER_EVENT", 100)
    for _ in range(5):
        book(client, customer, (general, 1))

    page = client.get(f"{API}/bookings", params={"page": 3, "page_size": 2}, headers=customer.headers).json()

    assert (len(page["items"]), page["total"], page["page"]) == (1, 5, 3)


@pytest.mark.parametrize("params", [{"page": 0}, {"page_size": 0}, {"page_size": 101}])
def test_my_bookings_rejects_bad_parameters(client: TestClient, customer, params) -> None:
    assert client.get(f"{API}/bookings", params=params, headers=customer.headers).status_code == 422