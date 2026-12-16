import hashlib
import hmac
import logging

import pytest
import razorpay
from razorpay.errors import BadRequestError

from app.core.config import Settings
from app.services import payment_gateway
from app.services.payment_gateway import (
    GatewayError,
    GatewayNotConfiguredError,
    GatewayOrder,
    GatewayRejectedError,
    RazorpayGateway,
    verify_webhook_signature,
)

SECRET = "webhook-secret-for-tests"
BODY = b'{"event":"payment.captured","payload":{"payment":{"entity":{"id":"pay_X"}}}}'


def sign(body: bytes, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def bad_request() -> BadRequestError:
    # Built without __init__ so the test does not depend on the SDK's constructor arguments.
    return BadRequestError.__new__(BadRequestError)


# ---- fake SDK pieces ---------------------------------------------------------------
class FakeOrderApi:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.error = error
        self.response = response

    def create(self, data: dict):
        self.calls.append(data)
        if self.error:
            raise self.error
        if self.response is not None:
            return self.response
        return {"id": "order_ABC123", "amount": data["amount"], "currency": data["currency"], "status": "created"}


class FakeSession:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def request(self, *args, **kwargs):
        self.calls.append(kwargs)
        return "response"


class FakeSDKClient:
    def __init__(self, order_api: FakeOrderApi, session: FakeSession | None = None) -> None:
        self.order = order_api
        if session is not None:
            self.session = session


def gateway(order_api: FakeOrderApi, session: FakeSession | None = None, secret: str = "key-secret") -> RazorpayGateway:
    return RazorpayGateway("rzp_test_abc", secret, 7.0, client=FakeSDKClient(order_api, session or FakeSession()))


def create(gw: RazorpayGateway, **overrides):
    args = {"amount_paise": 25_000, "receipt": "eventora-pay-1", "notes": {"booking": "EVT-ABCD2345"}}
    args.update(overrides)
    return gw.create_order(**args)


# ---- create_order ------------------------------------------------------------------
def test_create_order_sends_the_expected_payload_and_returns_the_order() -> None:
    api = FakeOrderApi()

    order = create(gateway(api))

    assert api.calls == [
        {"amount": 25_000, "currency": "INR", "receipt": "eventora-pay-1", "notes": {"booking": "EVT-ABCD2345"}}
    ]
    assert order == GatewayOrder(order_id="order_ABC123", amount_paise=25_000, currency="INR")


@pytest.mark.parametrize(
    "overrides",
    [{"amount_paise": 99}, {"amount_paise": 0}, {"receipt": ""}, {"receipt": "x" * 41}, {"receipt": "receipt-\u20b9"}],
)
def test_invalid_requests_never_reach_razorpay(overrides) -> None:
    api = FakeOrderApi()

    with pytest.raises(ValueError):
        create(gateway(api), **overrides)

    assert api.calls == []


def test_the_minimum_amount_and_longest_receipt_are_accepted() -> None:
    create(gateway(FakeOrderApi()), amount_paise=100, receipt="r" * 40)


def test_a_refusal_from_razorpay_becomes_gateway_rejected() -> None:
    with pytest.raises(GatewayRejectedError):
        create(gateway(FakeOrderApi(error=bad_request())))


@pytest.mark.parametrize("error", [ConnectionError("down"), TimeoutError("slow"), RuntimeError("boom")])
def test_any_other_failure_becomes_gateway_error(error) -> None:
    with pytest.raises(GatewayError) as exc_info:
        create(gateway(FakeOrderApi(error=error)))

    assert not isinstance(exc_info.value, GatewayRejectedError)


@pytest.mark.parametrize(
    "response",
    [
        None.__class__ and "not a dict",
        {},
        {"id": "pay_WRONGPREFIX", "amount": 25_000, "currency": "INR"},
        {"id": "order_X", "amount": 1, "currency": "INR"},      # amount differs from what we sent
        {"id": "order_X", "amount": 25_000, "currency": "USD"},
    ],
)
def test_a_response_that_does_not_match_is_refused(response) -> None:
    with pytest.raises(GatewayError):
        create(gateway(FakeOrderApi(response=response)))


def test_failures_leak_neither_secrets_nor_provider_text(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    api = FakeOrderApi(error=RuntimeError("detail containing super-secret-key-value"))

    with pytest.raises(GatewayError) as exc_info:
        create(gateway(api, secret="super-secret-key-value"))

    assert "super-secret-key-value" not in str(exc_info.value)
    assert "super-secret-key-value" not in caplog.text
    assert exc_info.value.__cause__ is None  # raised `from None`: no chained provider text


# ---- timeout -----------------------------------------------------------------------
def test_every_http_call_gets_a_default_timeout() -> None:
    session = FakeSession()
    gateway(FakeOrderApi(), session)

    session.request("POST", "https://example.invalid")  # the wrapper replaced this method

    assert session.calls == [{"timeout": 7.0}]


def test_an_explicit_timeout_is_not_overridden() -> None:
    session = FakeSession()
    gateway(FakeOrderApi(), session)

    session.request("GET", "https://example.invalid", timeout=2)

    assert session.calls == [{"timeout": 2}]


def test_a_client_without_a_session_still_builds_but_warns(caplog) -> None:
    caplog.set_level(logging.WARNING)
    client = FakeSDKClient(FakeOrderApi())  # no .session attribute

    RazorpayGateway("rzp_test_abc", "s", 5.0, client=client)

    assert "NO timeout" in caplog.text


# ---- webhook signatures ------------------------------------------------------------
def test_a_correct_signature_is_accepted() -> None:
    assert verify_webhook_signature(BODY, sign(BODY), SECRET) is True


@pytest.mark.parametrize(
    "signature",
    [None, "", "   ", "0" * 64, "z" * 64, "caf\u00e9" * 16, "\u2713"],
)
def test_wrong_missing_or_odd_signatures_are_rejected_without_crashing(signature) -> None:
    assert verify_webhook_signature(BODY, signature, SECRET) is False


def test_a_signature_from_another_secret_is_rejected() -> None:
    assert verify_webhook_signature(BODY, sign(BODY, "another-secret"), SECRET) is False


def test_a_tampered_body_is_rejected() -> None:
    assert verify_webhook_signature(BODY + b" ", sign(BODY), SECRET) is False
    assert verify_webhook_signature(BODY.replace(b"captured", b"failed__"), sign(BODY), SECRET) is False


def test_the_signature_covers_the_exact_bytes_not_the_parsed_json() -> None:
    compact = b'{"a":1}'
    spaced = b'{"a": 1}'  # the same JSON, different bytes

    assert verify_webhook_signature(spaced, sign(compact), SECRET) is False


def test_surrounding_whitespace_in_the_header_is_tolerated() -> None:
    assert verify_webhook_signature(BODY, f"  {sign(BODY)}\n", SECRET) is True


def test_our_check_agrees_with_the_official_sdk() -> None:
    """An independent implementation as a cross-check (it may accept str only; tell me if it errors)."""
    sdk = razorpay.Client(auth=("rzp_test_abc", "secret")).utility
    body_text = BODY.decode()

    def sdk_accepts(signature: str) -> bool:
        try:
            return sdk.verify_webhook_signature(body_text, signature, SECRET) is not False
        except Exception:
            return False

    good, bad = sign(BODY), "0" * 64
    assert sdk_accepts(good) is True and verify_webhook_signature(BODY, good, SECRET) is True
    assert sdk_accepts(bad) is False and verify_webhook_signature(BODY, bad, SECRET) is False


# ---- get_gateway -------------------------------------------------------------------
def test_get_gateway_builds_one_shared_razorpay_gateway() -> None:
    first, second = payment_gateway.get_gateway(), payment_gateway.get_gateway()

    assert isinstance(first, RazorpayGateway)
    assert first is second  # conftest supplies fake test keys, so nothing is called


def test_get_gateway_without_keys_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    unconfigured = Settings(_env_file=None, postgres_user="u", postgres_password="p", postgres_db="d", secret_key="k" * 40)
    monkeypatch.setattr(payment_gateway, "get_settings", lambda: unconfigured)

    with pytest.raises(GatewayNotConfiguredError):
        payment_gateway.get_gateway()


# ---- the test double ---------------------------------------------------------------
def test_the_fake_gateway_records_calls_and_numbers_orders(fake_gateway) -> None:
    first = fake_gateway.create_order(amount_paise=500, receipt="r1", notes={})
    second = fake_gateway.create_order(amount_paise=700, receipt="r2", notes={})

    assert first.order_id != second.order_id
    assert [o["receipt"] for o in fake_gateway.orders] == ["r1", "r2"]


def test_the_fake_gateway_can_simulate_an_outage(fake_gateway) -> None:
    fake_gateway.error = GatewayError("down")

    with pytest.raises(GatewayError):
        fake_gateway.create_order(amount_paise=500, receipt="r1", notes={})
    assert fake_gateway.orders == []


def test_the_fixture_replaces_get_gateway_for_direct_callers(fake_gateway) -> None:
    assert payment_gateway.get_gateway() is fake_gateway