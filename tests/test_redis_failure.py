import time

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core import redis_client
from app.database.session import SessionLocal
from app.models.booking import Booking
from app.models.event import EventStatus
from app.services import idempotency

API = "/api/v1"
KEY = "outage-key-0001"


class DeadRedis:
    """Every command times out, like the container you stopped in Step 1."""

    def __init__(self) -> None:
        self.calls = 0

    def _fail(self, *args, **kwargs):
        self.calls += 1
        raise redis.exceptions.TimeoutError("simulated outage")

    set = get = delete = _fail


class DiesAfterClaim:
    """The first command (the claim) works, then Redis disappears."""

    def __init__(self) -> None:
        self.calls = 0

    def set(self, *args, **kwargs):
        self.calls += 1
        if self.calls == 1:
            return True
        raise redis.exceptions.TimeoutError("simulated outage")

    def _fail(self, *args, **kwargs):
        raise redis.exceptions.TimeoutError("simulated outage")

    get = delete = _fail


@pytest.fixture(autouse=True)
def fresh_breaker():
    redis_client.reset_breaker()
    yield
    redis_client.reset_breaker()


@pytest.fixture
def ticket(org, make_event, make_ticket_type):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    return make_ticket_type(event, quantity_total=5)


def install(monkeypatch: pytest.MonkeyPatch, fake) -> None:
    monkeypatch.setattr(redis_client, "_client", lambda: fake)


def post_booking(client: TestClient, account, ticket_type, quantity: int, key: str | None = KEY):
    headers = dict(account.headers)
    if key is not None:
        headers["Idempotency-Key"] = key
    payload = {"items": [{"ticket_type_id": ticket_type.id, "quantity": quantity}]}
    return client.post(f"{API}/bookings", json=payload, headers=headers)


def booking_count() -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(Booking))


def test_redis_errors_share_one_base_class() -> None:
    # The reason we catch RedisError and not ConnectionError: a dead Docker port raises TimeoutError.
    for error in (
        redis.exceptions.ConnectionError,
        redis.exceptions.TimeoutError,
        redis.exceptions.AuthenticationError,
    ):
        assert issubclass(error, redis.exceptions.RedisError)


def test_booking_still_works_when_redis_times_out(client, customer, ticket, monkeypatch) -> None:
    fake = DeadRedis()
    install(monkeypatch, fake)

    response = post_booking(client, customer, ticket, 2)

    assert response.status_code == 201
    assert booking_count() == 1
    assert fake.calls == 1
    assert time.monotonic() < redis_client._down_until  # the breaker opened


def test_the_breaker_stops_later_requests_from_touching_redis(client, customer, ticket, monkeypatch) -> None:
    fake = DeadRedis()
    install(monkeypatch, fake)

    first = post_booking(client, customer, ticket, 1, "outage-key-0001")
    second = post_booking(client, customer, ticket, 1, "outage-key-0002")

    assert first.status_code == second.status_code == 201
    assert fake.calls == 1  # the second request never waited on a dead Redis


def test_redis_is_tried_again_after_the_breaker_closes(client, customer, ticket, monkeypatch) -> None:
    fake = DeadRedis()
    install(monkeypatch, fake)
    post_booking(client, customer, ticket, 1, "outage-key-0001")

    redis_client.reset_breaker()  # stands in for the 30 seconds passing
    post_booking(client, customer, ticket, 1, "outage-key-0002")

    assert fake.calls == 2


def test_redis_dying_after_the_claim_does_not_fail_the_booking(client, customer, ticket, monkeypatch) -> None:
    install(monkeypatch, DiesAfterClaim())  # the claim works, storing the result does not

    response = post_booking(client, customer, ticket, 1)

    assert response.status_code == 201
    assert booking_count() == 1


def test_a_failed_booking_stays_a_clean_409_when_releasing_the_key_fails(client, customer, ticket, monkeypatch) -> None:
    install(monkeypatch, DiesAfterClaim())

    response = post_booking(client, customer, ticket, 6)  # only 5 exist

    assert response.status_code == 409
    assert response.json()["detail"]["message"] == "Not enough tickets available"


def test_with_redis_disabled_the_header_is_ignored(client, customer, ticket, monkeypatch) -> None:
    monkeypatch.setattr(idempotency, "get_redis", lambda: None)

    first = post_booking(client, customer, ticket, 1)
    second = post_booking(client, customer, ticket, 1)

    # Documents the accepted trade-off: without Redis, retries are NOT deduplicated.
    assert first.status_code == second.status_code == 201
    assert booking_count() == 2


def test_get_redis_respects_the_breaker() -> None:
    redis_client.mark_redis_failure(RuntimeError("boom"))
    assert redis_client.get_redis() is None

    redis_client.reset_breaker()
    assert redis_client.get_redis() is not None  # lazy client: no connection is made here