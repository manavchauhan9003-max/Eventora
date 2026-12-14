import json
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core import redis_client
from app.database.session import SessionLocal
from app.models.booking import Booking
from app.models.event import EventStatus
from app.models.ticket_type import TicketType
from app.schemas.booking import BookingCreate, BookingItemCreate
from app.services import booking_service, idempotency

API = "/api/v1"
KEY = "demo-key-0001"


@pytest.fixture
def redis_db():
    """A clean Redis DB 15. Skips (does NOT pass) when Redis is not running."""
    redis_client.reset_breaker()
    client = redis_client.get_redis()
    try:
        reachable = client is not None and client.ping()
    except redis.RedisError:
        reachable = False
    if not reachable:
        pytest.skip("Redis is not running")
    assert client.connection_pool.connection_kwargs["db"] == 15, "tests must use Redis DB 15"
    client.flushdb()
    yield client
    client.flushdb()
    redis_client.reset_breaker()


@pytest.fixture
def ticket(org, make_event, make_ticket_type):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    return make_ticket_type(event, name="General", price_paise=10_000, quantity_total=5)


def post_booking(client: TestClient, account, ticket_type, quantity: int, key: str | None = None):
    headers = dict(account.headers)
    if key is not None:
        headers["Idempotency-Key"] = key
    payload = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    return client.post(f"{API}/bookings", json=payload, headers=headers)


def booking_count() -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(Booking))


def state(ticket_type_id: int) -> tuple[int, int]:
    with SessionLocal() as db:
        t = db.get(TicketType, ticket_type_id)
        return t.quantity_reserved, t.quantity_sold


def redis_key(customer, key: str = KEY) -> str:
    return f"idem:booking:{customer.user.id}:{key}"


# ------------------------------------------------------------ fingerprints
def test_fingerprint_ignores_item_order() -> None:
    assert idempotency.fingerprint([(1, 2), (3, 4)]) == idempotency.fingerprint([(3, 4), (1, 2)])


def test_fingerprint_changes_with_quantity_or_ticket_type() -> None:
    base = idempotency.fingerprint([(1, 2)])

    assert idempotency.fingerprint([(1, 3)]) != base
    assert idempotency.fingerprint([(2, 2)]) != base


# ------------------------------------------------------------------ replay
def test_the_same_key_returns_the_same_booking(client, customer, ticket, redis_db) -> None:
    first = post_booking(client, customer, ticket, 2, KEY)
    second = post_booking(client, customer, ticket, 2, KEY)

    assert first.status_code == 201
    assert "idempotent-replay" not in first.headers
    assert second.status_code == 200
    assert second.headers["Idempotent-Replay"] == "true"
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["reference"] == first.json()["reference"]
    assert booking_count() == 1
    assert state(ticket.id) == (2, 0)  # reserved once, not twice


def test_a_replay_shows_the_bookings_current_state(client, customer, ticket, redis_db) -> None:
    first = post_booking(client, customer, ticket, 1, KEY).json()
    client.post(f"{API}/bookings/{first['id']}/cancel", headers=customer.headers)

    replay = post_booking(client, customer, ticket, 1, KEY)

    assert replay.status_code == 200
    assert replay.json()["status"] == "cancelled"


def test_the_same_key_with_a_different_request_returns_422(client, customer, ticket, redis_db) -> None:
    post_booking(client, customer, ticket, 1, KEY)

    response = post_booking(client, customer, ticket, 2, KEY)

    assert response.status_code == 422
    assert "different request" in response.json()["detail"]
    assert booking_count() == 1
    assert state(ticket.id) == (1, 0)


def test_keys_are_private_to_each_customer(client, customer, other_customer, ticket, redis_db) -> None:
    a = post_booking(client, customer, ticket, 1, KEY)
    b = post_booking(client, other_customer, ticket, 1, KEY)

    assert a.status_code == b.status_code == 201
    assert a.json()["id"] != b.json()["id"]
    assert booking_count() == 2


def test_without_a_key_nothing_is_deduplicated_or_stored(client, customer, ticket, redis_db) -> None:
    assert post_booking(client, customer, ticket, 1).status_code == 201
    assert post_booking(client, customer, ticket, 1).status_code == 201

    assert booking_count() == 2
    assert redis_db.keys("idem:*") == []


# ---------------------------------------------------------------- failures
def test_a_failed_booking_releases_the_key_so_the_client_can_retry(client, customer, ticket, redis_db) -> None:
    too_many = post_booking(client, customer, ticket, 6, KEY)  # only 5 exist

    assert too_many.status_code == 409
    assert redis_db.keys("idem:*") == []

    retry = post_booking(client, customer, ticket, 1, KEY)  # same key, now a valid request

    assert retry.status_code == 201


def test_a_request_still_in_progress_returns_409(client, customer, ticket, redis_db) -> None:
    fp = idempotency.fingerprint([(ticket.id, 1)])
    redis_db.set(redis_key(customer), json.dumps({"fp": fp, "booking_id": None}), ex=60)

    response = post_booking(client, customer, ticket, 1, KEY)

    assert response.status_code == 409
    assert "still being processed" in response.json()["detail"]
    assert booking_count() == 0


def test_a_pointer_to_someone_elses_booking_is_never_returned(client, customer, other_customer, ticket, redis_db) -> None:
    foreign = post_booking(client, other_customer, ticket, 1).json()
    fp = idempotency.fingerprint([(ticket.id, 1)])
    redis_db.set(redis_key(customer), json.dumps({"fp": fp, "booking_id": foreign["id"]}), ex=60)

    response = post_booking(client, customer, ticket, 1, KEY)

    assert response.status_code == 201  # a brand new booking, not the stranger's
    assert response.json()["id"] != foreign["id"]


@pytest.mark.parametrize("bad_key", ["short", "x" * 65, "has space!!", "bad/key/slash"])
def test_malformed_keys_are_rejected(client, customer, ticket, bad_key) -> None:
    response = post_booking(client, customer, ticket, 1, bad_key)

    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["detail"])
    assert booking_count() == 0


# -------------------------------------------------------------- what Redis holds
def test_the_stored_record_is_small_and_expires(client, customer, ticket, redis_db) -> None:
    booking = post_booking(client, customer, ticket, 1, KEY).json()

    stored = json.loads(redis_db.get(redis_key(customer)))

    assert set(stored) == {"fp", "booking_id"}  # no names, emails or prices
    assert stored["booking_id"] == booking["id"]
    assert 0 < redis_db.ttl(redis_key(customer)) <= idempotency.RESULT_TTL_SECONDS


# --------------------------------------------------------------- the race
@pytest.mark.parametrize("attempt", range(5))
def test_two_simultaneous_requests_with_one_key_create_one_booking(
    attempt, redis_db, make_user, make_event, make_ticket_type
) -> None:
    customer = make_user(f"buyer{attempt}@example.com")
    ticket_type = make_ticket_type(make_event(status=EventStatus.PUBLISHED), quantity_total=10)
    key = f"race-key-{attempt:04d}"
    barrier = threading.Barrier(2)

    def go() -> str:
        payload = BookingCreate(items=[BookingItemCreate(ticket_type_id=ticket_type.id, quantity=2)])
        barrier.wait(timeout=15)
        with SessionLocal() as db:
            try:
                _, replayed = booking_service.create_booking_idempotent(db, customer, payload, key)
            except idempotency.RequestInProgressError:
                return "in_progress"
        return "replayed" if replayed else "created"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = Counter(f.result(timeout=60) for f in [pool.submit(go), pool.submit(go)])

    assert outcomes["created"] == 1  # SET NX let exactly one request through
    assert set(outcomes) <= {"created", "replayed", "in_progress"}
    assert booking_count() == 1
    assert state(ticket_type.id) == (2, 0)