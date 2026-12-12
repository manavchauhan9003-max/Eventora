from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.models.event import EventStatus

URL = "/api/v1/events"
PUBLISHED = EventStatus.PUBLISHED


def now() -> datetime:
    return datetime.now(UTC)


def ids(response) -> list[int]:
    return [item["id"] for item in response.json()["items"]]


def test_anonymous_sees_only_published_events(client: TestClient, make_event) -> None:
    visible = make_event(status=PUBLISHED)
    for status in (EventStatus.DRAFT, EventStatus.PENDING_APPROVAL, EventStatus.REJECTED, EventStatus.CANCELLED):
        make_event(status=status)

    response = client.get(URL)

    assert response.status_code == 200
    assert ids(response) == [visible.id]
    assert response.json()["total"] == 1


def test_empty_catalogue(client: TestClient) -> None:
    assert client.get(URL).json() == {"items": [], "total": 0, "page": 1, "page_size": 20}


def test_ended_events_are_hidden_and_ongoing_ones_shown(client: TestClient, make_event) -> None:
    make_event(status=PUBLISHED, start_datetime=now() - timedelta(days=2))  # ended
    ongoing = make_event(
        status=PUBLISHED, start_datetime=now() - timedelta(hours=1), end_datetime=now() + timedelta(hours=2)
    )
    upcoming = make_event(status=PUBLISHED)

    assert set(ids(client.get(URL))) == {ongoing.id, upcoming.id}


# ------------------------------------------------------------------- search
def test_search_is_case_insensitive_and_matches_substrings(client: TestClient, make_event) -> None:
    rock = make_event(status=PUBLISHED, title="Rock Night")
    make_event(status=PUBLISHED, title="Jazz Evening")

    assert ids(client.get(URL, params={"q": "rock"})) == [rock.id]
    assert ids(client.get(URL, params={"q": "OCK NIG"})) == [rock.id]
    assert client.get(URL, params={"q": "nothing"}).json()["total"] == 0


@pytest.mark.parametrize(("term", "expected_title"), [("100%", "100% Rock"), ("a_b", "a_b party")])
def test_search_wildcards_are_taken_literally(client: TestClient, make_event, term, expected_title) -> None:
    wanted = make_event(status=PUBLISHED, title=expected_title)
    make_event(status=PUBLISHED, title="1000 Rock")
    make_event(status=PUBLISHED, title="aXb party")

    assert ids(client.get(URL, params={"q": term})) == [wanted.id]


def test_search_never_reveals_unpublished_events(client: TestClient, make_event) -> None:
    make_event(status=EventStatus.DRAFT, title="Secret Launch")

    assert client.get(URL, params={"q": "Secret"}).json()["total"] == 0


def test_whitespace_only_search_is_ignored(client: TestClient, make_event) -> None:
    make_event(status=PUBLISHED)

    assert client.get(URL, params={"q": "   "}).json()["total"] == 1


# ----------------------------------------------------------------- filters
def test_filter_by_category(client: TestClient, make_event, make_category) -> None:
    music, sports = make_category("Music"), make_category("Sports")
    a = make_event(status=PUBLISHED, category=music)
    make_event(status=PUBLISHED, category=sports)

    assert ids(client.get(URL, params={"category_id": music.id})) == [a.id]
    assert client.get(URL, params={"category_id": 9999}).json()["total"] == 0


def test_filter_by_city_is_case_insensitive_and_exact(client: TestClient, make_event) -> None:
    rajkot = make_event(status=PUBLISHED, city="Rajkot")
    make_event(status=PUBLISHED, city="Ahmedabad")

    assert ids(client.get(URL, params={"city": "rAjKoT"})) == [rajkot.id]
    assert client.get(URL, params={"city": "Raj"}).json()["total"] == 0  # not a prefix search


def test_filter_by_date_range_is_inclusive(client: TestClient, make_event) -> None:
    base = now()
    early = make_event(status=PUBLISHED, start_datetime=base + timedelta(days=10))
    middle = make_event(status=PUBLISHED, start_datetime=base + timedelta(days=20))
    late = make_event(status=PUBLISHED, start_datetime=base + timedelta(days=30))

    inside = client.get(URL, params={"date_from": (base + timedelta(days=15)).isoformat(), "date_to": (base + timedelta(days=25)).isoformat()})
    only_from = client.get(URL, params={"date_from": (base + timedelta(days=20)).isoformat()})
    only_to = client.get(URL, params={"date_to": (base + timedelta(days=10)).isoformat()})

    assert ids(inside) == [middle.id]
    assert ids(only_from) == [middle.id, late.id]  # boundary included
    assert ids(only_to) == [early.id]


def test_date_from_after_date_to_returns_422(client: TestClient) -> None:
    base = now()

    response = client.get(URL, params={"date_from": (base + timedelta(days=5)).isoformat(), "date_to": base.isoformat()})

    assert response.status_code == 422


def test_filters_combine_with_and(client: TestClient, make_event, make_category) -> None:
    music = make_category("Music")
    match = make_event(status=PUBLISHED, category=music, city="Rajkot", title="Rock Night")
    make_event(status=PUBLISHED, category=music, city="Surat", title="Rock Night")
    make_event(status=PUBLISHED, category=music, city="Rajkot", title="Jazz")

    response = client.get(URL, params={"category_id": music.id, "city": "rajkot", "q": "rock"})

    assert ids(response) == [match.id]


# ----------------------------------------------------------------- sorting
def test_default_sort_is_soonest_first(client: TestClient, make_event) -> None:
    base = now()
    later = make_event(status=PUBLISHED, start_datetime=base + timedelta(days=20))
    sooner = make_event(status=PUBLISHED, start_datetime=base + timedelta(days=5))

    assert ids(client.get(URL)) == [sooner.id, later.id]


def test_sort_direction_and_column(client: TestClient, make_event) -> None:
    base = now()
    first_created = make_event(status=PUBLISHED, start_datetime=base + timedelta(days=20))
    second_created = make_event(status=PUBLISHED, start_datetime=base + timedelta(days=5))

    assert ids(client.get(URL, params={"order": "desc"})) == [first_created.id, second_created.id]
    assert ids(client.get(URL, params={"sort_by": "created_at"})) == [first_created.id, second_created.id]
    assert ids(client.get(URL, params={"sort_by": "created_at", "order": "desc"})) == [second_created.id, first_created.id]


@pytest.mark.parametrize("params", [{"sort_by": "title"}, {"sort_by": "id; DROP TABLE events"}, {"order": "sideways"}])
def test_sort_values_outside_the_whitelist_are_rejected(client: TestClient, params) -> None:
    assert client.get(URL, params=params).status_code == 422


# -------------------------------------------------------------- pagination
def test_pagination_returns_every_event_exactly_once(client: TestClient, make_event) -> None:
    base = now()
    created = [make_event(status=PUBLISHED, start_datetime=base + timedelta(days=d)).id for d in range(1, 6)]

    pages = [client.get(URL, params={"page": p, "page_size": 2}).json() for p in (1, 2, 3)]

    assert [len(p["items"]) for p in pages] == [2, 2, 1]
    assert all(p["total"] == 5 for p in pages)
    assert [i["id"] for p in pages for i in p["items"]] == created  # ordered, no duplicates, none skipped


def test_events_with_identical_start_times_paginate_stably(client: TestClient, make_event) -> None:
    same = now() + timedelta(days=10)
    for _ in range(3):
        make_event(status=PUBLISHED, start_datetime=same)

    seen = [ids(client.get(URL, params={"page": p, "page_size": 1}))[0] for p in (1, 2, 3)]

    assert len(set(seen)) == 3


def test_page_beyond_the_end_is_empty_but_reports_the_total(client: TestClient, make_event) -> None:
    make_event(status=PUBLISHED)

    body = client.get(URL, params={"page": 9}).json()

    assert body["items"] == [] and body["total"] == 1 and body["page"] == 9


@pytest.mark.parametrize(
    "params",
    [{"page": 0}, {"page_size": 0}, {"page_size": 101}, {"page": "x"}, {"category_id": 0}, {"q": ""}, {"city": ""}, {"q": "x" * 101}, {"date_from": "2026-12-25T10:00:00"}],
)
def test_invalid_query_parameters_return_422(client: TestClient, params) -> None:
    response = client.get(URL, params=params)

    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])


def test_listing_exposes_category_and_no_review_data(client: TestClient, make_event, make_category) -> None:
    make_event(status=PUBLISHED, category=make_category("Music"))

    item = client.get(URL).json()["items"][0]

    assert item["category"]["name"] == "Music"
    assert "reviewed_by_id" not in item