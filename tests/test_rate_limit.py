import pytest
import redis

from app.core import rate_limit, redis_client
from app.core.config import get_settings

API = "/api/v1"


@pytest.fixture(autouse=True)
def limits_on(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    for bucket in ("login", "register", "booking", "webhook_invalid"):
        monkeypatch.setattr(settings, f"rate_limit_{bucket}", "2/60")

    def clean():
        redis_client.reset_breaker()
        rate_limit.reset_local()
        client = redis_client.get_redis()
        try:
            for key in client.scan_iter("ratelimit:*"):
                client.delete(key)
        except redis.RedisError:
            pass

    clean()
    yield
    clean()


def login(client, email="ann@example.com"):
    return client.post(f"{API}/auth/login", data={"username": email, "password": "wrong-pass1"})


def test_login_is_limited_per_email_with_retry_after(client):
    assert [login(client).status_code for _ in range(2)] == [401, 401]
    blocked = login(client, "ANN@example.com")  # changing the case does not help
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 60
    assert login(client, "bob@example.com").status_code == 401


def test_each_endpoint_category_has_its_own_count(client):
    for _ in range(3):
        login(client)
    body = {"full_name": "Ann", "email": "new@example.com", "password": "Sup3rSecret9"}
    assert client.post(f"{API}/auth/register", json=body).status_code == 201


def test_booking_limit_is_per_user(client, customer, other_customer):
    def book(account):
        return client.post(f"{API}/bookings", json={"items": []}, headers=account.headers)

    assert [book(customer).status_code for _ in range(3)] == [422, 422, 429]
    assert book(other_customer).status_code == 422


def test_slots_free_up_as_the_window_slides(monkeypatch):
    clock = [1_000.0]
    monkeypatch.setattr(rate_limit.time, "time", lambda: clock[0])
    assert [rate_limit.seconds_to_wait("login", "x") for _ in range(3)] == [0, 0, 60]
    clock[0] += 61
    assert rate_limit.seconds_to_wait("login", "x") == 0


@pytest.mark.parametrize("broken", [True, False])
def test_without_redis_the_limit_still_applies(client, monkeypatch, broken):
    class Down:
        def eval(self, *args):
            raise redis.ConnectionError("down")

    monkeypatch.setattr(rate_limit, "get_redis", (lambda: Down()) if broken else (lambda: None))
    assert [login(client).status_code for _ in range(3)] == [401, 401, 429]


def test_signed_webhooks_are_never_limited(client, monkeypatch):
    from app.services import payment_gateway

    monkeypatch.setattr(get_settings(), "razorpay_webhook_secret", get_settings().secret_key)
    url = f"{API}/webhooks/razorpay"
    assert [client.post(url, content=b"{}").status_code for _ in range(3)] == [400, 400, 429]

    monkeypatch.setattr(payment_gateway, "verify_webhook_signature", lambda *args: True)
    # 400 here means "missing event id": it got past the limiter.
    assert client.post(url, content=b"{}").status_code == 400


def test_disabled_limits_allow_everything(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", False)
    assert {login(client).status_code for _ in range(5)} == {401}