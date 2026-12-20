from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.models.booking import BookingStatus
from app.models.event import EventStatus
from app.models.ticket import TicketStatus
from app.schemas.ticket import AdminTicketStatsRead, CheckInStatsRead, OrganizerTicketRead
from app.services import ticket_qr
from app.utils.reference import generate_ticket_code

API = "/api/v1"
NOW = datetime.now(UTC)
PAST = {"start_datetime": NOW - timedelta(days=2), "end_datetime": NOW - timedelta(days=1)}


# ------------------------------------------------------------------ helpers
@pytest.fixture
def event(org, make_event):
    return make_event(organizer=org.user, status=EventStatus.PUBLISHED)


@pytest.fixture
def staff_user(make_user):
    return make_user("gate@example.com", role="organizer")


@pytest.fixture
def issue(make_ticket_type, make_booking, make_ticket):
    """Create one ticket (with its real token) for `buyer` on `event`."""

    def _issue(event, buyer, ticket_type=None, **overrides):
        ticket_type = ticket_type or make_ticket_type(event)
        booking = make_booking(customer=buyer.user, items=[(ticket_type, 1)], status=BookingStatus.CONFIRMED)
        code = generate_ticket_code()
        token = ticket_qr.derive_qr_token(code)
        ticket = make_ticket(booking, token=token, ticket_code=code, **overrides)
        return SimpleNamespace(ticket=ticket, token=token, ticket_type=ticket_type)

    return _issue


def get(client: TestClient, account, path: str, **params):
    return client.get(f"{API}{path}", params=params, headers=account.headers if account else {})


# =============================================================== ticket list
def test_an_organizer_lists_the_tickets_of_their_event(client, org, customer, event, issue, make_event) -> None:
    mine = [issue(event, customer) for _ in range(3)]
    issue(make_event(organizer=org.user, status=EventStatus.PUBLISHED), customer)  # another event: excluded

    response = get(client, org, f"/events/{event.id}/tickets")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3 and {i["id"] for i in body["items"]} == {m.ticket.id for m in mine}
    assert body["page"] == 1 and body["page_size"] == 20


def test_the_list_exposes_nothing_about_the_buyer_or_the_token(client, org, customer, event, issue) -> None:
    item = issue(event, customer)

    response = get(client, org, f"/events/{event.id}/tickets")

    assert set(response.json()["items"][0]) == set(OrganizerTicketRead.model_fields)
    for secret in (customer.user.email, item.token, item.ticket.qr_token_hash, "customer_id", "booking"):
        assert secret not in response.text


def test_the_list_is_paginated(client, org, customer, event, issue) -> None:
    for _ in range(3):
        issue(event, customer)

    first = get(client, org, f"/events/{event.id}/tickets", page=1, page_size=2).json()
    second = get(client, org, f"/events/{event.id}/tickets", page=2, page_size=2).json()

    assert (len(first["items"]), len(second["items"]), first["total"]) == (2, 1, 3)
    assert not {i["id"] for i in first["items"]} & {i["id"] for i in second["items"]}


def test_the_list_can_be_filtered_by_status(client, org, customer, event, issue, staff_user) -> None:
    issue(event, customer)
    issue(event, customer, status=TicketStatus.CHECKED_IN, checked_in_at=NOW, checked_in_by_id=staff_user.id)
    issue(event, customer, status=TicketStatus.CANCELLED, cancelled_at=NOW)

    def count(status: str) -> int:
        return get(client, org, f"/events/{event.id}/tickets", status=status).json()["total"]

    assert (count("valid"), count("checked_in"), count("cancelled"), count("expired")) == (1, 1, 1, 0)


def test_valid_tickets_of_an_ended_event_filter_as_expired(client, org, customer, make_event, issue) -> None:
    ended = make_event(organizer=org.user, status=EventStatus.PUBLISHED, **PAST)
    issue(ended, customer)

    expired = get(client, org, f"/events/{ended.id}/tickets", status="expired").json()
    valid = get(client, org, f"/events/{ended.id}/tickets", status="valid").json()

    assert expired["total"] == 1 and expired["items"][0]["status"] == "expired"
    assert valid["total"] == 0


def test_an_unknown_status_filter_is_a_422(client, org, event) -> None:
    assert get(client, org, f"/events/{event.id}/tickets", status="bogus").status_code == 422


@pytest.mark.parametrize("suffix", ["tickets", "check-in-stats", "check-ins"])
def test_another_organizer_gets_a_404_not_a_403(client, other_org, event, suffix) -> None:
    assert get(client, other_org, f"/events/{event.id}/{suffix}").status_code == 404


@pytest.mark.parametrize("suffix", ["tickets", "check-in-stats", "check-ins"])
def test_customers_and_anonymous_callers_are_refused(client, customer, event, suffix) -> None:
    assert get(client, customer, f"/events/{event.id}/{suffix}").status_code == 403
    assert get(client, None, f"/events/{event.id}/{suffix}").status_code == 401


@pytest.mark.parametrize("suffix", ["tickets", "check-in-stats", "check-ins"])
def test_an_admin_may_view_any_event(client, admin, event, suffix) -> None:
    assert get(client, admin, f"/events/{event.id}/{suffix}").status_code == 200


@pytest.mark.parametrize("suffix", ["tickets", "check-in-stats", "check-ins"])
def test_an_unknown_event_is_a_404(client, org, suffix) -> None:
    assert get(client, org, f"/events/999999/{suffix}").status_code == 404


# ============================================================ check-in stats
def test_stats_count_every_status_in_total_and_per_ticket_type(
    client, org, customer, event, issue, make_ticket_type, staff_user
) -> None:
    general = make_ticket_type(event, name="General")
    vip = make_ticket_type(event, name="VIP")
    issue(event, customer, general)
    issue(event, customer, general)
    issue(event, customer, general, status=TicketStatus.CHECKED_IN, checked_in_at=NOW, checked_in_by_id=staff_user.id)
    issue(event, customer, vip, status=TicketStatus.CANCELLED, cancelled_at=NOW)

    response = get(client, org, f"/events/{event.id}/check-in-stats")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == set(CheckInStatsRead.model_fields)
    assert (body["total_tickets"], body["valid"], body["checked_in"], body["cancelled"], body["expired"]) == (4, 2, 1, 1, 0)
    assert body["attendance_rate"] == pytest.approx(1 / 3, abs=1e-4)  # cancelled seats are not expected
    by_type = {t["ticket_type_name"]: t for t in body["by_ticket_type"]}
    assert (by_type["General"]["issued"], by_type["General"]["checked_in"]) == (3, 1)
    assert (by_type["VIP"]["issued"], by_type["VIP"]["checked_in"]) == (1, 0)


def test_stats_move_valid_tickets_to_expired_when_the_event_has_ended(client, org, customer, make_event, issue) -> None:
    ended = make_event(organizer=org.user, status=EventStatus.PUBLISHED, **PAST)
    issue(ended, customer)
    issue(ended, customer)

    body = get(client, org, f"/events/{ended.id}/check-in-stats").json()

    assert (body["valid"], body["expired"], body["total_tickets"]) == (0, 2, 2)


def test_stats_for_an_event_without_tickets_are_all_zero(client, org, event) -> None:
    body = get(client, org, f"/events/{event.id}/check-in-stats").json()

    assert (body["total_tickets"], body["valid"], body["checked_in"], body["attendance_rate"]) == (0, 0, 0, 0.0)
    assert body["by_ticket_type"] == []


# ============================================================== check-in history
def scan(client: TestClient, account, token: str):
    return client.post(f"{API}/tickets/check-in", json={"qr_token": token}, headers=account.headers)


def test_history_lists_every_scan_newest_first_with_who_scanned(client, org, customer, event, issue) -> None:
    item = issue(event, customer)
    assert scan(client, org, item.token).status_code == 200
    assert scan(client, org, item.token).status_code == 409

    response = get(client, org, f"/events/{event.id}/check-ins")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [i["result"] for i in body["items"]] == ["already_checked_in", "checked_in"]
    first = body["items"][1]
    assert first["ticket_id"] == item.ticket.id and first["ticket_code"] == item.ticket.ticket_code
    assert first["scanned_by_id"] == org.user.id and first["scanned_by_name"] == "Test User"
    assert customer.user.email not in response.text and item.token not in response.text


def test_history_leaves_out_scans_of_unknown_tokens(client, org, event) -> None:
    scan(client, org, "EVT1." + "A" * 43)  # well-formed but unknown: audited without an event

    assert get(client, org, f"/events/{event.id}/check-ins").json()["total"] == 0


def test_history_only_shows_scans_of_that_event(client, org, customer, event, issue, make_event) -> None:
    other = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    scan(client, org, issue(other, customer).token)

    assert get(client, org, f"/events/{event.id}/check-ins").json()["total"] == 0


def test_history_is_paginated(client, org, customer, event, issue) -> None:
    for _ in range(3):
        scan(client, org, issue(event, customer).token)

    page = get(client, org, f"/events/{event.id}/check-ins", page=2, page_size=2).json()

    assert (len(page["items"]), page["total"]) == (1, 3)


# ================================================================= admin stats
def test_admin_stats_cover_the_whole_system(client, org, admin, customer, event, issue, make_event, staff_user) -> None:
    ended = make_event(organizer=org.user, status=EventStatus.PUBLISHED, **PAST)
    live = issue(event, customer)
    issue(event, customer, status=TicketStatus.CANCELLED, cancelled_at=NOW)
    issue(ended, customer)  # valid ticket of an ended event: counts as expired
    scan(client, org, live.token)
    scan(client, org, live.token)  # a duplicate scan

    response = get(client, admin, "/admin/tickets/stats")

    assert response.status_code == 200
    body = response.json()
    assert set(body) == set(AdminTicketStatsRead.model_fields)
    assert (body["total_tickets"], body["valid"], body["checked_in"], body["cancelled"], body["expired"]) == (3, 0, 1, 1, 1)
    assert body["scans_by_result"] == {"checked_in": 1, "already_checked_in": 1}


def test_admin_stats_are_for_admins_only(client, org, customer) -> None:
    assert get(client, org, "/admin/tickets/stats").status_code == 403
    assert get(client, customer, "/admin/tickets/stats").status_code == 403
    assert get(client, None, "/admin/tickets/stats").status_code == 401