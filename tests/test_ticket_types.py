from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.models.event import EventStatus

API = "/api/v1"
DRAFT, PENDING, PUBLISHED = EventStatus.DRAFT, EventStatus.PENDING_APPROVAL, EventStatus.PUBLISHED
REJECTED, CANCELLED, COMPLETED = EventStatus.REJECTED, EventStatus.CANCELLED, EventStatus.COMPLETED


def url(event_id: int, suffix: str = "") -> str:
    return f"{API}/events/{event_id}/ticket-types{suffix}"


def body(**overrides) -> dict:
    data = {"name": "General", "price_paise": 50_000, "quantity_total": 100}
    data.update(overrides)
    return data


def iso(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).isoformat()


@pytest.fixture
def event(org, make_event):
    return make_event(organizer=org.user, status=PUBLISHED)


# ------------------------------------------------------------------- create
def test_owner_creates_a_ticket_type(client: TestClient, org, event) -> None:
    response = client.post(url(event.id), json=body(description="Entry only"), headers=org.headers)

    assert response.status_code == 201
    created = response.json()
    assert created["name"] == "General"
    assert created["price_paise"] == 50_000
    assert created["quantity_total"] == 100
    assert (created["quantity_reserved"], created["quantity_sold"]) == (0, 0)
    assert created["quantity_available"] == 100
    assert created["is_active"] is True
    assert created["on_sale"] is True
    assert created["event_id"] == event.id


def test_free_tickets_are_allowed(client: TestClient, org, event) -> None:
    assert client.post(url(event.id), json=body(price_paise=0), headers=org.headers).status_code == 201


def test_sale_window_inside_the_event_dates_is_accepted(client: TestClient, org, event) -> None:
    data = body(sale_starts_at=iso(timedelta(days=1)), sale_ends_at=iso(timedelta(days=20)))

    response = client.post(url(event.id), json=data, headers=org.headers)

    assert response.status_code == 201
    assert response.json()["on_sale"] is False  # sales have not opened yet


@pytest.mark.parametrize("status", [DRAFT, PENDING, REJECTED, CANCELLED, COMPLETED])
def test_ticket_types_need_a_published_event(client: TestClient, org, make_event, status) -> None:
    event = make_event(organizer=org.user, status=status)

    response = client.post(url(event.id), json=body(), headers=org.headers)

    assert response.status_code == 409
    assert client.get(url(event.id, "/manage"), headers=org.headers).json() == []


def test_an_event_that_already_ended_is_refused(client: TestClient, org, make_event) -> None:
    start = datetime.now(UTC) - timedelta(days=2)
    event = make_event(organizer=org.user, status=PUBLISHED, start_datetime=start, end_datetime=start + timedelta(hours=3))

    assert client.post(url(event.id), json=body(), headers=org.headers).status_code == 409


def test_another_organizers_event_returns_404(client: TestClient, other_org, event) -> None:
    response = client.post(url(event.id), json=body(), headers=other_org.headers)

    assert response.status_code == 404


def test_unknown_event_returns_404(client: TestClient, org) -> None:
    assert client.post(url(9999), json=body(), headers=org.headers).status_code == 404


def test_only_organizers_can_create(client: TestClient, customer, admin, event) -> None:
    assert client.post(url(event.id), json=body()).status_code == 401
    assert client.post(url(event.id), json=body(), headers=customer.headers).status_code == 403
    assert client.post(url(event.id), json=body(), headers=admin.headers).status_code == 403


def test_duplicate_name_is_rejected_case_insensitively(client: TestClient, org, event) -> None:
    client.post(url(event.id), json=body(name="VIP"), headers=org.headers)

    response = client.post(url(event.id), json=body(name="vip"), headers=org.headers)

    assert response.status_code == 409
    assert len(client.get(url(event.id, "/manage"), headers=org.headers).json()) == 1


def test_the_same_name_is_allowed_on_different_events(client: TestClient, org, event, make_event) -> None:
    other_event = make_event(organizer=org.user, status=PUBLISHED)
    client.post(url(event.id), json=body(name="VIP"), headers=org.headers)

    assert client.post(url(other_event.id), json=body(name="VIP"), headers=org.headers).status_code == 201


@pytest.mark.parametrize(
    "extra",
    [{"quantity_sold": 50}, {"quantity_reserved": 5}, {"is_active": False}, {"event_id": 2}, {"id": 7}],
)
def test_server_controlled_fields_cannot_be_sent(client: TestClient, org, event, extra) -> None:
    response = client.post(url(event.id), json=body(**extra), headers=org.headers)

    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "extra_forbidden"


@pytest.mark.parametrize(
    "overrides",
    [
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 101},
        {"description": "x" * 1001},
        {"price_paise": -1},
        {"price_paise": 100_000_001},
        {"price_paise": 10.5},
        {"quantity_total": 0},
        {"quantity_total": 100_001},
        {"sale_starts_at": "2030-01-01T10:00:00"},  # naive datetime
    ],
)
def test_invalid_ticket_data_is_rejected(client: TestClient, org, event, overrides) -> None:
    response = client.post(url(event.id), json=body(**overrides), headers=org.headers)

    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])


def test_sale_end_before_start_is_rejected(client: TestClient, org, event) -> None:
    data = body(sale_starts_at=iso(timedelta(days=5)), sale_ends_at=iso(timedelta(days=2)))

    assert client.post(url(event.id), json=data, headers=org.headers).status_code == 422


def test_sales_cannot_end_after_the_event_ends(client: TestClient, org, event) -> None:
    response = client.post(url(event.id), json=body(sale_ends_at=iso(timedelta(days=60))), headers=org.headers)

    assert response.status_code == 422
    assert "before the event ends" in response.json()["detail"]


def test_missing_fields_are_reported(client: TestClient, org, event) -> None:
    response = client.post(url(event.id), json={}, headers=org.headers)

    assert {e["loc"][-1] for e in response.json()["detail"]} == {"name", "price_paise", "quantity_total"}


# --------------------------------------------------------------- public list
def test_public_list_needs_no_login_and_hides_counters(client: TestClient, event, make_ticket_type) -> None:
    make_ticket_type(event, name="General", quantity_total=10, quantity_reserved=3, quantity_sold=2)

    response = client.get(url(event.id))

    assert response.status_code == 200
    item = response.json()[0]
    assert item["quantity_available"] == 5
    assert item["on_sale"] is True
    assert not {"quantity_total", "quantity_reserved", "quantity_sold", "is_active"} & set(item)


def test_public_list_hides_inactive_types(client: TestClient, event, make_ticket_type) -> None:
    make_ticket_type(event, name="Visible")
    make_ticket_type(event, name="Hidden", is_active=False)

    assert [t["name"] for t in client.get(url(event.id)).json()] == ["Visible"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"quantity_total": 5, "quantity_sold": 5},
        {"quantity_total": 5, "quantity_reserved": 5},
        {"sale_starts_at": datetime.now(UTC) + timedelta(days=2)},
        {"sale_ends_at": datetime.now(UTC) - timedelta(days=2)},
    ],
)
def test_on_sale_is_false_when_not_purchasable(client: TestClient, event, make_ticket_type, overrides) -> None:
    make_ticket_type(event, **overrides)

    assert client.get(url(event.id)).json()[0]["on_sale"] is False


def test_unpublished_events_hide_their_ticket_types_from_the_public(client: TestClient, org, make_event, make_ticket_type) -> None:
    event = make_event(organizer=org.user, status=CANCELLED)
    make_ticket_type(event)

    assert client.get(url(event.id)).status_code == 404
    assert client.get(url(event.id), headers=org.headers).status_code == 200  # the owner still can


def test_public_list_for_unknown_event_returns_404(client: TestClient) -> None:
    assert client.get(url(9999)).status_code == 404


def test_public_list_is_empty_when_there_are_no_ticket_types(client: TestClient, event) -> None:
    assert client.get(url(event.id)).json() == []


# ---------------------------------------------------------------- manage list
def test_owner_sees_inactive_types_and_counters(client: TestClient, org, event, make_ticket_type) -> None:
    make_ticket_type(event, name="Active", quantity_total=10, quantity_reserved=1, quantity_sold=2)
    make_ticket_type(event, name="Paused", is_active=False)

    items = client.get(url(event.id, "/manage"), headers=org.headers).json()

    assert [t["name"] for t in items] == ["Active", "Paused"]
    assert (items[0]["quantity_reserved"], items[0]["quantity_sold"]) == (1, 2)
    assert items[1]["is_active"] is False


def test_manage_is_owner_only(client: TestClient, other_org, customer, admin, event) -> None:
    assert client.get(url(event.id, "/manage")).status_code == 401
    assert client.get(url(event.id, "/manage"), headers=other_org.headers).status_code == 404
    assert client.get(url(event.id, "/manage"), headers=customer.headers).status_code == 403
    assert client.get(url(event.id, "/manage"), headers=admin.headers).status_code == 403


# --------------------------------------------------------------------- update
def test_owner_updates_a_ticket_type_partially(client: TestClient, org, event, make_ticket_type) -> None:
    tt = make_ticket_type(event, name="General", price_paise=50_000, quantity_total=100)

    response = client.patch(f"{API}/ticket-types/{tt.id}", json={"price_paise": 75_000, "quantity_total": 150}, headers=org.headers)

    assert response.status_code == 200
    updated = response.json()
    assert (updated["price_paise"], updated["quantity_total"]) == (75_000, 150)
    assert updated["name"] == "General"  # untouched


def test_owner_can_clear_description_and_sale_window(client: TestClient, org, event, make_ticket_type) -> None:
    tt = make_ticket_type(event, description="Old", sale_starts_at=datetime.now(UTC) + timedelta(days=1))

    response = client.patch(
        f"{API}/ticket-types/{tt.id}",
        json={"description": None, "sale_starts_at": None},
        headers=org.headers,
    )

    assert response.status_code == 200
    assert response.json()["description"] is None
    assert response.json()["sale_starts_at"] is None


def test_deactivating_hides_the_type_publicly(client: TestClient, org, event, make_ticket_type) -> None:
    tt = make_ticket_type(event)

    client.patch(f"{API}/ticket-types/{tt.id}", json={"is_active": False}, headers=org.headers)

    assert client.get(url(event.id)).json() == []
    assert len(client.get(url(event.id, "/manage"), headers=org.headers).json()) == 1


def test_total_cannot_drop_below_reserved_plus_sold(client: TestClient, org, event, make_ticket_type) -> None:
    tt = make_ticket_type(event, quantity_total=20, quantity_reserved=5, quantity_sold=10)

    too_low = client.patch(f"{API}/ticket-types/{tt.id}", json={"quantity_total": 14}, headers=org.headers)
    exact = client.patch(f"{API}/ticket-types/{tt.id}", json={"quantity_total": 15}, headers=org.headers)

    assert too_low.status_code == 409
    assert exact.status_code == 200
    assert exact.json()["quantity_available"] == 0


def test_rename_to_an_existing_name_is_rejected(client: TestClient, org, event, make_ticket_type) -> None:
    make_ticket_type(event, name="VIP")
    other = make_ticket_type(event, name="General")

    response = client.patch(f"{API}/ticket-types/{other.id}", json={"name": "vip"}, headers=org.headers)

    assert response.status_code == 409


def test_merged_sale_window_must_stay_valid(client: TestClient, org, event, make_ticket_type) -> None:
    tt = make_ticket_type(event, sale_starts_at=datetime.now(UTC) + timedelta(days=5))

    # Only the end is sent, but it lands before the stored start.
    response = client.patch(f"{API}/ticket-types/{tt.id}", json={"sale_ends_at": iso(timedelta(days=2))}, headers=org.headers)

    assert response.status_code == 422


def test_non_owner_cannot_edit(client: TestClient, other_org, org, event, make_ticket_type) -> None:
    tt = make_ticket_type(event, name="General")

    response = client.patch(f"{API}/ticket-types/{tt.id}", json={"name": "Hijacked"}, headers=other_org.headers)

    assert response.status_code == 404
    assert client.get(url(event.id, "/manage"), headers=org.headers).json()[0]["name"] == "General"


def test_only_organizers_can_edit(client: TestClient, customer, admin, event, make_ticket_type) -> None:
    tt = make_ticket_type(event)
    path = f"{API}/ticket-types/{tt.id}"

    assert client.patch(path, json={"name": "X"}).status_code == 401
    assert client.patch(path, json={"name": "X"}, headers=customer.headers).status_code == 403
    assert client.patch(path, json={"name": "X"}, headers=admin.headers).status_code == 403


def test_editing_after_the_event_is_cancelled_is_refused(client: TestClient, org, make_event, make_ticket_type) -> None:
    event = make_event(organizer=org.user, status=CANCELLED)
    tt = make_ticket_type(event)

    assert client.patch(f"{API}/ticket-types/{tt.id}", json={"name": "Late"}, headers=org.headers).status_code == 409


def test_unknown_ticket_type_returns_404(client: TestClient, org) -> None:
    assert client.patch(f"{API}/ticket-types/9999", json={"name": "X"}, headers=org.headers).status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"name": None},
        {"price_paise": None},
        {"quantity_total": None},
        {"is_active": None},
        {"name": ""},
        {"price_paise": -5},
        {"quantity_total": 0},
        {"quantity_sold": 1},
        {"quantity_reserved": 1},
        {"event_id": 3},
    ],
)
def test_invalid_update_bodies_are_rejected(client: TestClient, org, event, make_ticket_type, payload) -> None:
    tt = make_ticket_type(event)

    response = client.patch(f"{API}/ticket-types/{tt.id}", json=payload, headers=org.headers)

    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])