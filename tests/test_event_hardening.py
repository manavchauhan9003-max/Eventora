import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.event import EventStatus

HTTP_METHODS = {"get", "post", "put", "patch", "delete"}

# The ONLY routes an anonymous caller may reach. Adding a route here is a deliberate decision.
PUBLIC = {
    ("GET", "/"),
    ("GET", "/health"),
    ("GET", "/health/ready"),
    ("POST", "/api/v1/auth/register"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
    ("POST", "/api/v1/auth/forgot-password"),
    ("POST", "/api/v1/auth/reset-password"),
    ("POST", "/api/v1/auth/verify-email"),
    ("GET", "/api/v1/auth/google/start"),
    ("GET", "/api/v1/auth/google/callback"),
    ("POST", "/api/v1/auth/google/exchange"),
    ("GET", "/api/v1/categories"),
    ("GET", "/api/v1/events"),
    ("GET", "/api/v1/events/banners/{filename}"),
    ("GET", "/api/v1/events/{event_id}"),
    ("GET", "/api/v1/events/{event_id}/ticket-types"),
    ("POST", "/api/v1/webhooks/razorpay"),
}


def all_routes() -> set[tuple[str, str]]:
    paths = app.openapi()["paths"]
    return {(m.upper(), p) for p, item in paths.items() for m in item if m in HTTP_METHODS}


def test_public_allowlist_has_no_stale_entries() -> None:
    assert PUBLIC <= all_routes()


@pytest.mark.parametrize(("method", "path"), sorted(all_routes() - PUBLIC))
def test_every_non_public_route_rejects_anonymous_callers(client: TestClient, method: str, path: str) -> None:
    url = re.sub(r"\{[^}]+\}", "1", path)

    response = client.request(method, url, json={})

    assert response.status_code == 401, f"{method} {path} is reachable without authentication"


def test_public_listing_hides_internal_fields(client: TestClient, make_event) -> None:
    make_event(status=EventStatus.PUBLISHED)

    item = client.get("/api/v1/events").json()["items"][0]

    assert not {"organizer_id", "rejection_reason", "submitted_at", "reviewed_by_id"} & set(item)
    assert item["category"]["name"]


def test_owner_view_keeps_the_extra_fields(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user, status=EventStatus.REJECTED)

    body = client.get(f"/api/v1/events/{event.id}", headers=org.headers).json()

    assert body["organizer_id"] == org.user.id
    assert body["rejection_reason"]