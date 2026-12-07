from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.models.event import EventStatus
from app.models.user import User, UserRole

API = "/api/v1"
DRAFT, PENDING = EventStatus.DRAFT, EventStatus.PENDING_APPROVAL
PUBLISHED, REJECTED = EventStatus.PUBLISHED, EventStatus.REJECTED


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@dataclass
class Account:
    user: User
    headers: dict[str, str]


@pytest.fixture
def make_account(make_user, login):
    def _make(email: str, role: UserRole = UserRole.ORGANIZER) -> Account:
        user = make_user(email, role=role)
        return Account(user, bearer(login(email).json()["access_token"]))

    return _make


@pytest.fixture
def org(make_account) -> Account:
    return make_account("org@example.com")


@pytest.fixture
def other_org(make_account) -> Account:
    return make_account("other@example.com")


def body(category_id: int, / , **overrides) -> dict:
    start = datetime.now(UTC) + timedelta(days=30)
    data = {
        "title": "Rock Night",
        "description": "An evening of live rock music.",
        "category_id": category_id,
        "venue_name": "City Hall",
        "address": "1 Main Road",
        "city": "Rajkot",
        "state": "Gujarat",
        "country": "India",
        "start_datetime": start.isoformat(),
        "end_datetime": (start + timedelta(hours=3)).isoformat(),
    }
    data.update(overrides)
    return data


# ------------------------------------------------------------------- create
def test_organizer_creates_a_draft_event(client: TestClient, org, make_category) -> None:
    category = make_category("Music")

    response = client.post(f"{API}/events", json=body(category.id), headers=org.headers)

    assert response.status_code == 201
    event = response.json()
    assert event["status"] == "draft"
    assert event["organizer_id"] == org.user.id
    assert event["category"] == {"id": category.id, "name": "Music", "slug": "music"}
    assert event["slug"].startswith("rock-night-")
    assert event["rejection_reason"] is None
    assert event["published_at"] is None


def test_events_with_the_same_title_get_different_slugs(client: TestClient, org, make_category) -> None:
    category = make_category()

    first = client.post(f"{API}/events", json=body(category.id), headers=org.headers).json()
    second = client.post(f"{API}/events", json=body(category.id), headers=org.headers).json()

    assert first["slug"] != second["slug"]


@pytest.mark.parametrize(
    "extra",
    [{"status": "published"}, {"organizer_id": 999}, {"slug": "mine"}, {"published_at": "2030-01-01T00:00:00Z"}],
)
def test_client_cannot_set_server_controlled_fields(client: TestClient, org, make_category, extra) -> None:
    response = client.post(f"{API}/events", json=body(make_category().id, **extra), headers=org.headers)

    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "extra_forbidden"
    assert client.get(f"{API}/events/my-events", headers=org.headers).json()["total"] == 0


def test_anonymous_cannot_create_an_event(client: TestClient, make_category) -> None:
    response = client.post(f"{API}/events", json=body(make_category().id))

    assert response.status_code == 401


@pytest.mark.parametrize("role", [UserRole.CUSTOMER, UserRole.ADMIN])
def test_only_organizers_can_create_events(client: TestClient, make_account, make_category, role) -> None:
    account = make_account("someone@example.com", role)

    response = client.post(f"{API}/events", json=body(make_category().id), headers=account.headers)

    assert response.status_code == 403


def test_unknown_category_is_rejected(client: TestClient, org) -> None:
    response = client.post(f"{API}/events", json=body(9999), headers=org.headers)

    assert response.status_code == 422
    assert response.json() == {"detail": "Category does not exist"}


def test_end_before_start_is_rejected(client: TestClient, org, make_category) -> None:
    start = datetime.now(UTC) + timedelta(days=5)
    data = body(make_category().id, start_datetime=start.isoformat(), end_datetime=(start - timedelta(hours=1)).isoformat())

    assert client.post(f"{API}/events", json=data, headers=org.headers).status_code == 422


def test_naive_datetimes_are_rejected(client: TestClient, org, make_category) -> None:
    naive = (datetime.now() + timedelta(days=5)).replace(tzinfo=None)
    data = body(make_category().id, start_datetime=naive.isoformat(), end_datetime=(naive + timedelta(hours=2)).isoformat())

    response = client.post(f"{API}/events", json=data, headers=org.headers)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "start_datetime"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"title": "ab"},
        {"title": "x" * 201},
        {"description": "short"},
        {"city": ""},
        {"city": "   "},
        {"banner_image_url": "javascript:alert(1)"},
        {"banner_image_url": "ftp://example.com/a.png"},
        {"banner_image_url": "not a url"},
        {"category_id": 0},
    ],
)
def test_invalid_event_data_is_rejected(client: TestClient, org, make_category, overrides) -> None:
    response = client.post(f"{API}/events", json=body(make_category().id, **overrides), headers=org.headers)

    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])


def test_missing_fields_are_reported(client: TestClient, org) -> None:
    response = client.post(f"{API}/events", json={}, headers=org.headers)

    assert response.status_code == 422
    assert {e["loc"][-1] for e in response.json()["detail"]} >= {"title", "category_id", "start_datetime"}


def test_valid_banner_url_is_stored(client: TestClient, org, make_category) -> None:
    data = body(make_category().id, banner_image_url="https://cdn.example.com/banner.png")

    response = client.post(f"{API}/events", json=data, headers=org.headers)

    assert response.status_code == 201
    assert response.json()["banner_image_url"] == "https://cdn.example.com/banner.png"


# ---------------------------------------------------------------- my-events
def test_my_events_route_is_not_captured_by_the_id_route(client: TestClient, org) -> None:
    response = client.get(f"{API}/events/my-events", headers=org.headers)

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "page": 1, "page_size": 20}


def test_my_events_lists_only_own_events_of_any_status(client: TestClient, org, other_org, make_event) -> None:
    mine = [make_event(organizer=org.user, status=s) for s in (DRAFT, PENDING, PUBLISHED, REJECTED)]
    make_event(organizer=other_org.user)

    response = client.get(f"{API}/events/my-events", headers=org.headers)

    assert response.json()["total"] == 4
    assert {item["id"] for item in response.json()["items"]} == {e.id for e in mine}


def test_my_events_is_newest_first(client: TestClient, org, make_event) -> None:
    ids = [make_event(organizer=org.user).id for _ in range(3)]

    items = client.get(f"{API}/events/my-events", headers=org.headers).json()["items"]

    assert [item["id"] for item in items] == sorted(ids, reverse=True)


def test_my_events_filters_by_status(client: TestClient, org, make_event) -> None:
    make_event(organizer=org.user, status=DRAFT)
    published = make_event(organizer=org.user, status=PUBLISHED)

    response = client.get(f"{API}/events/my-events", params={"status": "published"}, headers=org.headers)

    assert [item["id"] for item in response.json()["items"]] == [published.id]
    assert response.json()["total"] == 1


def test_my_events_paginates(client: TestClient, org, make_event) -> None:
    for _ in range(5):
        make_event(organizer=org.user)

    page1 = client.get(f"{API}/events/my-events", params={"page": 1, "page_size": 2}, headers=org.headers).json()
    page3 = client.get(f"{API}/events/my-events", params={"page": 3, "page_size": 2}, headers=org.headers).json()
    page9 = client.get(f"{API}/events/my-events", params={"page": 9, "page_size": 2}, headers=org.headers).json()

    assert (len(page1["items"]), page1["total"]) == (2, 5)
    assert len(page3["items"]) == 1
    assert page9["items"] == [] and page9["total"] == 5
    assert not {i["id"] for i in page1["items"]} & {i["id"] for i in page3["items"]}


@pytest.mark.parametrize("params", [{"page": 0}, {"page_size": 0}, {"page_size": 101}, {"status": "archived"}])
def test_my_events_rejects_bad_query_parameters(client: TestClient, org, params) -> None:
    assert client.get(f"{API}/events/my-events", params=params, headers=org.headers).status_code == 422


def test_my_events_requires_the_organizer_role(client: TestClient, make_account) -> None:
    assert client.get(f"{API}/events/my-events").status_code == 401
    customer = make_account("cust@example.com", UserRole.CUSTOMER)
    assert client.get(f"{API}/events/my-events", headers=customer.headers).status_code == 403


# ------------------------------------------------------------------ get one
def test_owner_sees_their_draft(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user, status=DRAFT)

    response = client.get(f"{API}/events/{event.id}", headers=org.headers)

    assert response.status_code == 200
    assert response.json()["id"] == event.id


@pytest.mark.parametrize("status", [DRAFT, PENDING, REJECTED])
def test_anonymous_cannot_see_unpublished_events(client: TestClient, org, make_event, status) -> None:
    event = make_event(organizer=org.user, status=status)

    assert client.get(f"{API}/events/{event.id}").status_code == 404


def test_anonymous_can_see_a_published_event(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user, status=PUBLISHED)

    assert client.get(f"{API}/events/{event.id}").status_code == 200


def test_other_users_cannot_see_someones_draft(client: TestClient, org, other_org, make_account, make_event) -> None:
    event = make_event(organizer=org.user, status=DRAFT)
    customer = make_account("cust@example.com", UserRole.CUSTOMER)

    assert client.get(f"{API}/events/{event.id}", headers=other_org.headers).status_code == 404
    assert client.get(f"{API}/events/{event.id}", headers=customer.headers).status_code == 404


def test_admin_can_see_any_event(client: TestClient, org, make_account, make_event) -> None:
    admin = make_account("boss@example.com", UserRole.ADMIN)
    event = make_event(organizer=org.user, status=PENDING)

    assert client.get(f"{API}/events/{event.id}", headers=admin.headers).status_code == 200


def test_unknown_event_returns_404(client: TestClient) -> None:
    assert client.get(f"{API}/events/9999").status_code == 404


def test_non_numeric_event_id_returns_422(client: TestClient) -> None:
    assert client.get(f"{API}/events/abc").status_code == 422


def test_a_bad_token_on_a_public_route_is_rejected(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user, status=PUBLISHED)
    expired = create_access_token(org.user.id, "organizer", expires_delta=timedelta(seconds=-1))

    response = client.get(f"{API}/events/{event.id}", headers=bearer(expired))

    assert response.status_code == 401


# ------------------------------------------------------------------- update
def test_owner_updates_a_draft_partially(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user)

    response = client.patch(f"{API}/events/{event.id}", json={"title": "New Title", "city": "Ahmedabad"}, headers=org.headers)

    assert response.status_code == 200
    updated = response.json()
    assert (updated["title"], updated["city"]) == ("New Title", "Ahmedabad")
    assert updated["venue_name"] == event.venue_name  # untouched
    assert updated["slug"] == event.slug  # stable URL
    assert updated["status"] == "draft"


def test_owner_can_change_category_and_clear_the_banner(client: TestClient, org, make_event, make_category) -> None:
    event = make_event(organizer=org.user, banner_image_url="https://example.com/a.png")
    other = make_category("Sports")

    response = client.patch(
        f"{API}/events/{event.id}", json={"category_id": other.id, "banner_image_url": None}, headers=org.headers
    )

    assert response.status_code == 200
    assert response.json()["category"]["name"] == "Sports"
    assert response.json()["banner_image_url"] is None


def test_rejected_events_can_be_edited(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user, status=REJECTED)

    response = client.patch(f"{API}/events/{event.id}", json={"description": "Now with a full description."}, headers=org.headers)

    assert response.status_code == 200


@pytest.mark.parametrize("status", [PENDING, PUBLISHED])
def test_pending_and_published_events_cannot_be_edited(client: TestClient, org, make_event, status) -> None:
    event = make_event(organizer=org.user, status=status)

    response = client.patch(f"{API}/events/{event.id}", json={"title": "Sneaky edit"}, headers=org.headers)

    assert response.status_code == 409
    assert client.get(f"{API}/events/my-events", headers=org.headers).json()["items"][0]["title"] == event.title


def test_organizer_cannot_modify_another_organizers_event(client: TestClient, org, other_org, make_event) -> None:
    event = make_event(organizer=org.user)

    response = client.patch(f"{API}/events/{event.id}", json={"title": "Hijacked"}, headers=other_org.headers)

    assert response.status_code == 404
    assert client.get(f"{API}/events/{event.id}", headers=org.headers).json()["title"] == event.title


@pytest.mark.parametrize(
    "payload",
    [{}, {"title": None}, {"city": None}, {"status": "published"}, {"organizer_id": 5}, {"slug": "x"}, {"title": "ab"}],
)
def test_invalid_update_bodies_are_rejected(client: TestClient, org, make_event, payload) -> None:
    event = make_event(organizer=org.user)

    assert client.patch(f"{API}/events/{event.id}", json=payload, headers=org.headers).status_code == 422


def test_update_that_makes_dates_inconsistent_is_rejected(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user)
    too_early = (event.start_datetime - timedelta(days=1)).isoformat()

    response = client.patch(f"{API}/events/{event.id}", json={"end_datetime": too_early}, headers=org.headers)

    assert response.status_code == 422
    assert client.get(f"{API}/events/{event.id}", headers=org.headers).json()["end_datetime"] != too_early


def test_update_with_unknown_category_is_rejected(client: TestClient, org, make_event) -> None:
    event = make_event(organizer=org.user)

    response = client.patch(f"{API}/events/{event.id}", json={"category_id": 9999}, headers=org.headers)

    assert response.status_code == 422


def test_update_requires_authentication_and_the_organizer_role(client: TestClient, org, make_account, make_event) -> None:
    event = make_event(organizer=org.user)
    customer = make_account("cust@example.com", UserRole.CUSTOMER)

    assert client.patch(f"{API}/events/{event.id}", json={"title": "Nope"}).status_code == 401
    assert client.patch(f"{API}/events/{event.id}", json={"title": "Nope"}, headers=customer.headers).status_code == 403


# ------------------------------------------------------------------- delete
@pytest.mark.parametrize("status", [DRAFT, REJECTED])
def test_owner_deletes_a_draft_or_rejected_event(client: TestClient, org, make_event, status) -> None:
    event = make_event(organizer=org.user, status=status)

    response = client.delete(f"{API}/events/{event.id}", headers=org.headers)

    assert response.status_code == 204
    assert client.get(f"{API}/events/{event.id}", headers=org.headers).status_code == 404


@pytest.mark.parametrize("status", [PENDING, PUBLISHED])
def test_pending_and_published_events_cannot_be_deleted(client: TestClient, org, make_event, status) -> None:
    event = make_event(organizer=org.user, status=status)

    assert client.delete(f"{API}/events/{event.id}", headers=org.headers).status_code == 409
    assert client.get(f"{API}/events/{event.id}", headers=org.headers).status_code == 200


def test_organizer_cannot_delete_another_organizers_event(client: TestClient, org, other_org, make_event) -> None:
    event = make_event(organizer=org.user)

    assert client.delete(f"{API}/events/{event.id}", headers=other_org.headers).status_code == 404
    assert client.get(f"{API}/events/{event.id}", headers=org.headers).status_code == 200


def test_delete_requires_authentication_and_the_organizer_role(client: TestClient, org, make_account, make_event) -> None:
    event = make_event(organizer=org.user)
    customer = make_account("cust@example.com", UserRole.CUSTOMER)

    assert client.delete(f"{API}/events/{event.id}").status_code == 401
    assert client.delete(f"{API}/events/{event.id}", headers=customer.headers).status_code == 403