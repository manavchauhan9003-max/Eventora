from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

API = "/api/v1"
HUGE = 99_999_999_999_999  # far beyond PostgreSQL's integer range


def event_body(category_id: int) -> dict:
    start = datetime.now(UTC) + timedelta(days=30)
    return {
        "title": "Rock Night", "description": "An evening of live rock music.",
        "category_id": category_id, "venue_name": "City Hall", "address": "1 Main Road",
        "city": "Rajkot", "state": "Gujarat", "country": "India",
        "start_datetime": start.isoformat(),
        "end_datetime": (start + timedelta(hours=3)).isoformat(),
    }


ROUTES = [
    ("GET", f"/events/{HUGE}", "anon", None),
    ("PATCH", f"/events/{HUGE}", "org", {"title": "New title"}),
    ("DELETE", f"/events/{HUGE}", "org", None),
    ("POST", f"/events/{HUGE}/submit", "org", None),
    ("POST", f"/events/{HUGE}/cancel", "org", None),
    ("POST", f"/admin/events/{HUGE}/approve", "admin", None),
    ("POST", f"/admin/events/{HUGE}/reject", "admin", {"reason": "A valid reason"}),
    ("GET", f"/events/{HUGE}/ticket-types", "anon", None),
    ("GET", f"/events/{HUGE}/ticket-types/manage", "org", None),
    ("POST", f"/events/{HUGE}/ticket-types", "org", {"name": "VIP", "price_paise": 100, "quantity_total": 5}),
    ("PATCH", f"/ticket-types/{HUGE}", "org", {"name": "Renamed"}),
    ("GET", f"/bookings/{HUGE}", "customer", None),
    ("POST", f"/bookings/{HUGE}/cancel", "customer", None),
    ("PATCH", f"/admin/users/{HUGE}/role", "admin", {"role": "organizer"}),
    ("PATCH", f"/admin/categories/{HUGE}", "admin", {"name": "Music"}),
    ("GET", f"/events?category_id={HUGE}", "anon", None),
    ("POST", "/events", "org", "create"),  # category_id in the body
    ("POST", "/bookings", "customer", {"items": [{"ticket_type_id": HUGE, "quantity": 1}]}),
]


@pytest.mark.parametrize(("method", "path", "who", "body"), ROUTES, ids=[f"{m} {p}" for m, p, _, _ in ROUTES])
def test_oversized_ids_are_rejected_cleanly(client: TestClient, org, admin, customer, method, path, who, body) -> None:
    account = {"anon": None, "org": org, "admin": admin, "customer": customer}[who]
    if body == "create":
        body = event_body(HUGE)

    response = client.request(
        method, f"{API}{path}", json=body, headers=account.headers if account else {}
    )

    # A 500 would mean the number reached PostgreSQL. (With TestClient it surfaces as an exception.)
    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])


def test_ids_at_the_limit_still_work_as_ordinary_misses(client: TestClient, customer) -> None:
    assert client.get(f"{API}/bookings/2147483647", headers=customer.headers).status_code == 404
    assert client.get(f"{API}/events/2147483647").status_code == 404