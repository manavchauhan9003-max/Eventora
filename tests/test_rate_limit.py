import threading
from starlette.requests import Request

import pytest
import redis

from app.core import rate_limit, redis_client
from app.core.config import get_settings
from app.dependencies.rate_limit import client_ip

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


# ----------------------------------------- Phase B4: eviction, proxy IP & OAuth buckets
def _make_request(peer_host: str | None, xff_headers: list[str] | None = None) -> Request:
    raw_headers = [
        (b"x-forwarded-for", value.encode("latin-1"))
        for value in (xff_headers or [])
    ]
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": raw_headers,
        "client": (peer_host, 12345) if peer_host is not None else None,
    }
    return Request(scope)


def test_local_fallback_evicts_expired_entries_first(monkeypatch):
    monkeypatch.setattr(rate_limit, "get_redis", lambda: None)
    monkeypatch.setattr(rate_limit, "_MAX_LOCAL_KEYS", 3)
    clock = [1_000.0]
    monkeypatch.setattr(rate_limit.time, "time", lambda: clock[0])

    # Create one expired key (register? No, login=60s) and two newer active keys.
    assert rate_limit.seconds_to_wait("login", "old-key") == 0
    clock[0] += 50
    assert rate_limit.seconds_to_wait("login", "active-1") == 0
    assert rate_limit.seconds_to_wait("login", "active-1") == 0  # now at limit (2/60)
    assert rate_limit.seconds_to_wait("login", "active-2") == 0
    assert rate_limit.seconds_to_wait("login", "active-2") == 0  # now at limit (2/60)

    # Advance past old-key's window while active-1 and active-2 remain active.
    clock[0] += 20
    assert rate_limit.seconds_to_wait("login", "new-key") == 0

    assert "ratelimit:login:old-key" not in rate_limit._local
    assert "ratelimit:login:active-1" in rate_limit._local
    assert "ratelimit:login:active-2" in rate_limit._local
    assert rate_limit.seconds_to_wait("login", "active-1") > 0
    assert rate_limit.seconds_to_wait("login", "active-2") > 0


def test_local_fallback_capacity_eviction_preserves_other_active_counters(monkeypatch):
    monkeypatch.setattr(rate_limit, "get_redis", lambda: None)
    monkeypatch.setattr(rate_limit, "_MAX_LOCAL_KEYS", 3)
    clock = [1_000.0]
    monkeypatch.setattr(rate_limit.time, "time", lambda: clock[0])

    # Fill capacity: lru-victim (oldest), active-1 (refreshed/limited), active-2 (limited).
    assert rate_limit.seconds_to_wait("login", "lru-victim") == 0
    clock[0] += 1
    assert rate_limit.seconds_to_wait("login", "active-1") == 0
    assert rate_limit.seconds_to_wait("login", "active-1") == 0
    clock[0] += 1
    assert rate_limit.seconds_to_wait("login", "active-2") == 0
    assert rate_limit.seconds_to_wait("login", "active-2") == 0

    # Adding a 4th distinct key must evict ONLY the oldest entry (lru-victim), NOT clear all.
    clock[0] += 1
    assert rate_limit.seconds_to_wait("login", "new-key") == 0
    assert len(rate_limit._local) == 3
    assert "ratelimit:login:lru-victim" not in rate_limit._local
    assert rate_limit.seconds_to_wait("login", "active-1") > 0
    assert rate_limit.seconds_to_wait("login", "active-2") > 0


def test_local_fallback_is_thread_safe_under_concurrency(monkeypatch):
    monkeypatch.setattr(rate_limit, "get_redis", lambda: None)
    monkeypatch.setattr(get_settings(), "rate_limit_login", "10/60")
    monkeypatch.setattr(rate_limit, "_MAX_LOCAL_KEYS", 50)

    barrier = threading.Barrier(20)
    results: list[int] = []
    results_lock = threading.Lock()

    def worker():
        barrier.wait()
        wait = rate_limit.seconds_to_wait("login", "shared-concurrent")
        with results_lock:
            results.append(wait)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sum(1 for w in results if w == 0) == 10
    assert sum(1 for w in results if w > 0) == 10
    assert len(rate_limit._local["ratelimit:login:shared-concurrent"][0]) == 10


def test_client_ip_ignores_untrusted_forwarded_headers(monkeypatch):
    settings = get_settings()
    # Default: no trusted proxies -> always ignore X-Forwarded-For.
    monkeypatch.setattr(settings, "trusted_proxy_ips", "")
    req = _make_request("203.0.113.50", ["1.2.3.4, 5.6.7.8"])
    assert client_ip(req) == "203.0.113.50"

    # Untrusted direct peer cannot spoof even when TRUSTED_PROXY_IPS is set.
    monkeypatch.setattr(settings, "trusted_proxy_ips", "10.0.0.0/8")
    assert client_ip(req) == "203.0.113.50"
    assert client_ip(_make_request(None, ["1.2.3.4"])) == "unknown"


def test_client_ip_resolves_trusted_proxy_chain_right_to_left(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "trusted_proxy_ips", "10.0.0.0/8,172.16.0.1/32")

    # Spoofed leading hop (1.2.3.4) is ignored; rightmost untrusted hop wins.
    req = _make_request("10.0.0.2", ["1.2.3.4, 198.51.100.7, 172.16.0.1"])
    assert client_ip(req) == "198.51.100.7"

    # Multiple X-Forwarded-For header lines are combined in order (proxy-appended last wins).
    multi = _make_request("10.0.0.2", ["1.2.3.4", "198.51.100.9, 10.0.0.3"])
    assert client_ip(multi) == "198.51.100.9"

    # Invalid hop or only trusted hops fall back safely to the trusted proxy peer IP.
    assert client_ip(_make_request("10.0.0.2", ["not-an-ip"])) == "10.0.0.2"
    assert client_ip(_make_request("10.0.0.2", ["10.0.0.3, 172.16.0.1"])) == "10.0.0.2"
    assert client_ip(_make_request("10.0.0.2")) == "10.0.0.2"


def test_client_ip_normalizes_ipv4_mapped_ipv6_addresses(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "trusted_proxy_ips", "10.0.0.0/8")

    # Dual-stack proxy ::ffff:10.0.0.2 matches IPv4 trusted CIDR and normalizes client IP.
    req = _make_request("::ffff:10.0.0.2", ["1.2.3.4, ::ffff:198.51.100.7"])
    assert client_ip(req) == "198.51.100.7"

    # Direct dual-stack client normalizes to bare IPv4 (no duplicate bucket split).
    monkeypatch.setattr(settings, "trusted_proxy_ips", "")
    assert client_ip(_make_request("::ffff:203.0.113.50", ["1.2.3.4"])) == "203.0.113.50"


def test_uvicorn_proxy_headers_middleware_interaction(monkeypatch):
    import asyncio
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    settings = get_settings()

    async def run_through_uvicorn(
        trusted_uvicorn: str,
        peer: str,
        xff: str | None,
    ) -> tuple[str | None, str]:
        seen: dict[str, object] = {}

        async def inner_app(scope, receive, send):
            req = Request(scope)
            seen["scope_client"] = req.client.host if req.client else None
            seen["resolved_ip"] = client_ip(req)

        mw = ProxyHeadersMiddleware(inner_app, trusted_hosts=trusted_uvicorn)
        headers = [(b"x-forwarded-for", xff.encode("latin-1"))] if xff is not None else []
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": headers,
            "client": (peer, 54321),
        }
        await mw(scope, lambda: None, lambda _msg: None)
        return seen["scope_client"], seen["resolved_ip"]  # type: ignore[return-value]

    # Option B: Uvicorn trusts 10.0.0.1, app leaves TRUSTED_PROXY_IPS empty.
    monkeypatch.setattr(settings, "trusted_proxy_ips", "")
    # Trusted proxy: Uvicorn overwrites scope["client"] (proxy peer IP is NOT preserved).
    scope_ip, resolved = asyncio.run(
        run_through_uvicorn("10.0.0.1", "10.0.0.1", "1.2.3.4, 203.0.113.9")
    )
    assert scope_ip == "203.0.113.9"
    assert resolved == "203.0.113.9"
    # Untrusted direct peer: Uvicorn leaves scope["client"] untouched; XFF ignored.
    scope_ip, resolved = asyncio.run(
        run_through_uvicorn("10.0.0.1", "198.51.100.5", "1.2.3.4")
    )
    assert scope_ip == "198.51.100.5"
    assert resolved == "198.51.100.5"

    # Matching single-proxy trust on both layers still yields the real client IP.
    monkeypatch.setattr(settings, "trusted_proxy_ips", "10.0.0.1")
    scope_ip, resolved = asyncio.run(
        run_through_uvicorn("10.0.0.1", "10.0.0.1", "1.2.3.4, 203.0.113.9")
    )
    assert scope_ip == "203.0.113.9"
    assert resolved == "203.0.113.9"

    # Multi-hop with mismatched trust lists shows why proxy trust must live in ONE layer:
    # Uvicorn trusts only 10.0.0.1 so it rewrites scope["client"] to 10.0.0.2;
    # app trusting 10.0.0.2 then re-walks XFF right-to-left and picks up spoofed 1.2.3.4.
    monkeypatch.setattr(settings, "trusted_proxy_ips", "10.0.0.1,10.0.0.2")
    scope_ip, resolved = asyncio.run(
        run_through_uvicorn("10.0.0.1", "10.0.0.1", "1.2.3.4, 10.0.0.2")
    )
    assert scope_ip == "10.0.0.2"
    assert resolved == "1.2.3.4"


def _disable_google_oidc(monkeypatch):
    from app.routers import google_auth as google_auth_router
    from app.services.google_oidc import GoogleOAuthNotConfiguredError

    def raise_unconfigured():
        raise GoogleOAuthNotConfiguredError

    monkeypatch.setattr(google_auth_router, "get_google_oidc_client", raise_unconfigured)


def test_auth_refresh_and_oauth_endpoints_use_separate_buckets(client, monkeypatch):
    _disable_google_oidc(monkeypatch)
    settings = get_settings()
    for bucket in ("token", "oauth_start", "oauth_callback", "oauth_exchange", "oauth_link"):
        monkeypatch.setattr(settings, f"rate_limit_{bucket}", "2/60")

    # Exhausting /auth/refresh ("token") must NOT block Google OAuth start/callback/exchange.
    for _ in range(2):
        assert client.post(f"{API}/auth/refresh", json={"refresh_token": "invalid"}).status_code == 401
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": "invalid"}).status_code == 429
    # /auth/logout shares the "token" bucket with /auth/refresh.
    assert client.post(f"{API}/auth/logout", json={"refresh_token": "invalid"}).status_code == 429

    # Google OAuth start, callback, and exchange have independent buckets (503 = passed limiter).
    assert [
        client.get(f"{API}/auth/google/start", follow_redirects=False).status_code
        for _ in range(3)
    ] == [503, 503, 429]
    assert [
        client.get(
            f"{API}/auth/google/callback",
            params={"code": "x", "state": "y"},
            follow_redirects=False,
        ).status_code
        for _ in range(3)
    ] == [503, 503, 429]
    assert [
        client.post(f"{API}/auth/google/exchange", json={"code": "invalid"}).status_code
        for _ in range(3)
    ] == [401, 401, 429]


def test_oauth_link_bucket_is_per_user_and_separate_from_token_bucket(
    client, monkeypatch, customer, other_customer
):
    _disable_google_oidc(monkeypatch)
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_limit_token", "2/60")
    monkeypatch.setattr(settings, "rate_limit_oauth_link", "2/60")

    # Exhaust "token" bucket for this IP.
    for _ in range(3):
        client.post(f"{API}/auth/refresh", json={"refresh_token": "invalid"})

    # oauth_link is unaffected by "token" and isolated per authenticated user.
    assert [
        client.post(f"{API}/auth/google/link/start", headers=customer.headers).status_code
        for _ in range(3)
    ] == [503, 503, 429]
    assert (
        client.post(f"{API}/auth/google/link/start", headers=other_customer.headers).status_code
        == 503
    )