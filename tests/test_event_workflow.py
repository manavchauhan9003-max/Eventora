from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.models.event import EventStatus

API = "/api/v1"
DRAFT, PENDING, PUBLISHED = EventStatus.DRAFT, EventStatus.PENDING_APPROVAL, EventStatus.PUBLISHED
REJECTED, CANCELLED, COMPLETED = EventStatus.REJECTED, EventStatus.CANCELLED, EventStatus.COMPLETED


def submit(client, acct, event_id):
    return client.post(f"{API}/events/{event_id}/submit", headers=acct.headers if acct else {})


def cancel(client, acct, event_id):
    return client.post(f"{API}/events/{event_id}/cancel", headers=acct.headers if acct else {})


def approve(client, acct, event_id):
    return client.post(f"{API}/admin/events/{event_id}/approve", headers=acct.headers if acct else {})


def reject(client, acct, event_id, body=None):
    body = {"reason": "Venue details are missing"} if body is None else body
    return client.post(f"{API}/admin/events/{event_id}/reject", json=body, headers=acct.headers if acct else {})


def status_of(client, viewer, event_id) -> str:
    return client.get(f"{API}/events/{event_id}", headers=viewer.headers).json()["status"]


def new_event_body(category_id: int) -> dict:
    start = datetime.now(UTC) + timedelta(days=30)
    return {
        "title": "Rock Night", "description": "An evening of live rock music.",
        "category_id": category_id, "venue_name": "City Hall", "address": "1 Main Road",
        "city": "Rajkot", "state": "Gujarat", "country": "India",
        "start_datetime": start.isoformat(),
        "end_datetime": (start + timedelta(hours=3)).isoformat(),
    }


# ------------------------------------------------------------------- submit
def test_owner_submits_a_draft(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user)

    response = submit(client, org, event.id)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "pending_approval"
    assert body["submitted_at"] is not None
    assert "reviewed_by_id" not in body  # audit fields are admin-only


def test_submitting_does_not_make_an_event_public(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user)
    submit(client, org, event.id)

    assert client.get(f"{API}/events/{event.id}").status_code == 404


def test_resubmitting_a_rejected_event_clears_the_old_rejection(client: TestClient, org, admin, make_event) -> None:
    event = make_event(organizer=org.user, status=REJECTED, reviewed_by_id=admin.user.id)

    body = submit(client, org, event.id).json()

    assert body["status"] == "pending_approval"
    assert body["rejection_reason"] is None


@pytest.mark.parametrize("status", [PENDING, PUBLISHED, CANCELLED, COMPLETED])
def test_submit_from_other_states_returns_409(client: TestClient, org, make_event, status) -> None:
    event = make_event(organizer=org.user, status=status)

    response = submit(client, org, event.id)

    assert response.status_code == 409
    assert status_of(client, org, event.id) == status.value


def test_submit_with_a_start_in_the_past_returns_422(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user, start_datetime=datetime.now(UTC) - timedelta(days=1))

    response = submit(client, org, event.id)

    assert response.status_code == 422
    assert status_of(client, org, event.id) == "draft"


def test_submit_is_owner_only(client: TestClient, org, other_org, admin, customer, make_event) -> None:
    event = make_event(organizer=org.user)

    assert submit(client, other_org, event.id).status_code == 404
    assert submit(client, customer, event.id).status_code == 403
    assert submit(client, admin, event.id).status_code == 403
    assert submit(client, None, event.id).status_code == 401
    assert status_of(client, org, event.id) == "draft"


def test_submit_unknown_event_returns_404(client: TestClient, org) -> None:
    assert submit(client, org, 9999).status_code == 404


# ------------------------------------------------------------------ approve
def test_admin_approves_a_pending_event(client: TestClient, org, admin, make_event) -> None:
    event = make_event(organizer=org.user, status=PENDING)

    response = approve(client, admin, event.id)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "published"
    assert body["published_at"] is not None
    assert body["reviewed_by_id"] == admin.user.id
    assert body["reviewed_at"] is not None
    assert client.get(f"{API}/events/{event.id}").status_code == 200  # now public


@pytest.mark.parametrize("status", [DRAFT, PUBLISHED, REJECTED, CANCELLED])
def test_approve_from_other_states_returns_409(client: TestClient, org, admin, make_event, status) -> None:
    event = make_event(organizer=org.user, status=status)

    assert approve(client, admin, event.id).status_code == 409
    assert status_of(client, admin, event.id) == status.value


def test_approve_refuses_an_event_that_already_started(client: TestClient, org, admin, make_event) -> None:
    event = make_event(organizer=org.user, status=PENDING, start_datetime=datetime.now(UTC) - timedelta(days=1))

    assert approve(client, admin, event.id).status_code == 409
    assert status_of(client, admin, event.id) == "pending_approval"


def test_only_admins_can_approve(client: TestClient, org, other_org, customer, make_event) -> None:
    event = make_event(organizer=org.user, status=PENDING)

    assert approve(client, org, event.id).status_code == 403  # not even the owner
    assert approve(client, other_org, event.id).status_code == 403
    assert approve(client, customer, event.id).status_code == 403
    assert approve(client, None, event.id).status_code == 401
    assert status_of(client, org, event.id) == "pending_approval"


def test_approve_unknown_event_returns_404(client: TestClient, admin) -> None:
    assert approve(client, admin, 9999).status_code == 404


# ------------------------------------------------------------------- reject
def test_admin_rejects_with_a_reason(client: TestClient, org, admin, make_event) -> None:
    event = make_event(organizer=org.user, status=PENDING)

    response = reject(client, admin, event.id, {"reason": "  Please add a venue address.  "})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rejected"
    assert body["rejection_reason"] == "Please add a venue address."
    assert body["reviewed_by_id"] == admin.user.id
    # The organizer can read why.
    assert client.get(f"{API}/events/{event.id}", headers=org.headers).json()["rejection_reason"] == "Please add a venue address."


@pytest.mark.parametrize(
    "body",
    [{}, {"reason": ""}, {"reason": "     "}, {"reason": "ab"}, {"reason": "x" * 1001}, {"reason": "A valid reason", "status": "published"}],
)
def test_reject_requires_a_proper_reason(client: TestClient, org, admin, make_event, body) -> None:
    event = make_event(organizer=org.user, status=PENDING)

    response = reject(client, admin, event.id, body)

    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])
    assert status_of(client, admin, event.id) == "pending_approval"


@pytest.mark.parametrize("status", [DRAFT, PUBLISHED, REJECTED, CANCELLED])
def test_reject_from_other_states_returns_409(client: TestClient, org, admin, make_event, status) -> None:
    event = make_event(organizer=org.user, status=status)

    assert reject(client, admin, event.id).status_code == 409


def test_only_admins_can_reject(client: TestClient, org, customer, make_event) -> None:
    event = make_event(organizer=org.user, status=PENDING)

    assert reject(client, org, event.id).status_code == 403
    assert reject(client, customer, event.id).status_code == 403
    assert reject(client, None, event.id).status_code == 401
    assert status_of(client, org, event.id) == "pending_approval"


# --------------------------------------------------------------- full cycle
def test_reject_edit_resubmit_approve_publishes_the_event(client: TestClient, org, admin, make_category) -> None:
    created = client.post(f"{API}/events", json=new_event_body(make_category().id), headers=org.headers).json()
    event_id = created["id"]

    assert submit(client, org, event_id).status_code == 200
    assert reject(client, admin, event_id, {"reason": "Add more detail please"}).status_code == 200
    assert client.get(f"{API}/events/{event_id}").status_code == 404  # still hidden

    edit = client.patch(f"{API}/events/{event_id}", json={"description": "A much longer, detailed description."}, headers=org.headers)
    assert edit.status_code == 200

    assert submit(client, org, event_id).json()["rejection_reason"] is None
    final = approve(client, admin, event_id).json()

    assert final["status"] == "published"
    assert final["rejection_reason"] is None
    assert client.get(f"{API}/events/{event_id}").status_code == 200


def test_an_organizer_cannot_publish_by_any_route(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user)

    assert client.patch(f"{API}/events/{event.id}", json={"status": "published"}, headers=org.headers).status_code == 422
    assert submit(client, org, event.id).json()["status"] == "pending_approval"
    assert approve(client, org, event.id).status_code == 403


# ------------------------------------------------------------------- cancel
@pytest.mark.parametrize("status", [DRAFT, PENDING, REJECTED, PUBLISHED])
def test_owner_cancels_from_any_active_state(client: TestClient, org, make_event, status) -> None:
    event = make_event(organizer=org.user, status=status)

    response = cancel(client, org, event.id)

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


def test_admin_can_cancel_any_event(client: TestClient, org, admin, make_event) -> None:
    event = make_event(organizer=org.user, status=PUBLISHED)

    assert cancel(client, admin, event.id).json()["status"] == "cancelled"


def test_a_cancelled_event_disappears_from_public_view(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user, status=PUBLISHED)
    assert client.get(f"{API}/events/{event.id}").status_code == 200

    cancel(client, org, event.id)

    assert client.get(f"{API}/events/{event.id}").status_code == 404


@pytest.mark.parametrize("status", [CANCELLED, COMPLETED])
def test_terminal_events_cannot_be_cancelled(client: TestClient, org, make_event, status) -> None:
    event = make_event(organizer=org.user, status=status)

    assert cancel(client, org, event.id).status_code == 409


def test_cancelled_events_cannot_be_edited_or_deleted(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user, status=CANCELLED)

    assert client.patch(f"{API}/events/{event.id}", json={"title": "Revive"}, headers=org.headers).status_code == 409
    assert client.delete(f"{API}/events/{event.id}", headers=org.headers).status_code == 409


def test_cancel_is_limited_to_the_owner_or_an_admin(client: TestClient, org, other_org, customer, make_event) -> None:
    event = make_event(organizer=org.user, status=PUBLISHED)

    assert cancel(client, other_org, event.id).status_code == 404
    assert cancel(client, customer, event.id).status_code == 403
    assert cancel(client, None, event.id).status_code == 401
    assert status_of(client, org, event.id) == "published"


def test_cancel_unknown_event_returns_404(client: TestClient, admin, org) -> None:
    assert cancel(client, admin, 9999).status_code == 404
    assert cancel(client, org, 9999).status_code == 404


# ------------------------------------------------------------ admin listing
def test_pending_queue_is_oldest_submission_first(client: TestClient, org, admin, make_event) -> None:
    now = datetime.now(UTC)
    newest = make_event(organizer=org.user, status=PENDING, submitted_at=now - timedelta(hours=1))
    oldest = make_event(organizer=org.user, status=PENDING, submitted_at=now - timedelta(hours=3))
    middle = make_event(organizer=org.user, status=PENDING, submitted_at=now - timedelta(hours=2))
    make_event(organizer=org.user, status=DRAFT)
    make_event(organizer=org.user, status=PUBLISHED)

    response = client.get(f"{API}/admin/events/pending", headers=admin.headers)

    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert [i["id"] for i in response.json()["items"]] == [oldest.id, middle.id, newest.id]
    assert "reviewed_by_id" in response.json()["items"][0]


def test_admin_lists_every_event_and_can_filter_by_status(client: TestClient, org, other_org, admin, make_event) -> None:
    a = make_event(organizer=org.user, status=DRAFT)
    b = make_event(organizer=other_org.user, status=PUBLISHED)
    c = make_event(organizer=other_org.user, status=CANCELLED)

    everything = client.get(f"{API}/admin/events", headers=admin.headers).json()
    only_published = client.get(f"{API}/admin/events", params={"status": "published"}, headers=admin.headers).json()

    assert {i["id"] for i in everything["items"]} == {a.id, b.id, c.id}
    assert [i["id"] for i in only_published["items"]] == [b.id]
    assert only_published["total"] == 1


def test_admin_listing_paginates(client: TestClient, org, admin, make_event) -> None:
    for _ in range(5):
        make_event(organizer=org.user)

    page = client.get(f"{API}/admin/events", params={"page": 3, "page_size": 2}, headers=admin.headers).json()

    assert (len(page["items"]), page["total"], page["page"]) == (1, 5, 3)


@pytest.mark.parametrize("path", ["/admin/events", "/admin/events/pending"])
def test_admin_listings_are_admin_only(client: TestClient, org, customer, path) -> None:
    assert client.get(f"{API}{path}").status_code == 401
    assert client.get(f"{API}{path}", headers=org.headers).status_code == 403
    assert client.get(f"{API}{path}", headers=customer.headers).status_code == 403


def test_admin_listing_rejects_bad_parameters(client: TestClient, admin) -> None:
    for params in ({"status": "archived"}, {"page": 0}, {"page_size": 101}):
        assert client.get(f"{API}/admin/events", params=params, headers=admin.headers).status_code == 422