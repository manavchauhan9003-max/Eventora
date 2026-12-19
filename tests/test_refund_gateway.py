import pytest
from razorpay.errors import BadRequestError

from app.services.payment_gateway import GatewayError, GatewayRefund, GatewayRejectedError, RazorpayGateway


class FakeSession:
    def request(self, *args, **kwargs):
        return None


class FakePaymentApi:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.calls: list[tuple] = []
        self.response, self.error = response, error

    def refund(self, payment_id: str, data: dict):
        self.calls.append((payment_id, data))
        if self.error:
            raise self.error
        if self.response is not None:
            return self.response
        return {"id": "rfnd_ABC123", "entity": "refund", "amount": data["amount"], "payment_id": payment_id, "status": "processed"}


class FakeSDK:
    def __init__(self, api: FakePaymentApi) -> None:
        self.payment, self.session = api, FakeSession()


def gateway(api: FakePaymentApi) -> RazorpayGateway:
    return RazorpayGateway("rzp_test_abc", "secret", 5.0, client=FakeSDK(api))


def refund(gw: RazorpayGateway, **overrides):
    args = {"payment_id": "pay_ABC123", "amount_paise": 40_000, "receipt": "eventora-refund-1", "notes": {"refund_id": "1"}}
    args.update(overrides)
    return gw.create_refund(**args)


def bad_request() -> BadRequestError:
    return BadRequestError.__new__(BadRequestError)  # independent of the SDK constructor's arguments


def test_the_expected_payload_is_sent_and_the_refund_returned() -> None:
    api = FakePaymentApi()

    result = refund(gateway(api))

    assert api.calls == [("pay_ABC123", {"amount": 40_000, "speed": "normal", "receipt": "eventora-refund-1", "notes": {"refund_id": "1"}})]
    assert result == GatewayRefund("rfnd_ABC123", 40_000, "processed")


def test_a_pending_refund_is_passed_through() -> None:
    api = FakePaymentApi(response={"id": "rfnd_ABC123", "amount": 40_000, "status": "pending"})

    assert refund(gateway(api)).status == "pending"


@pytest.mark.parametrize("overrides", [{"amount_paise": 0}, {"amount_paise": -5}, {"payment_id": ""}])
def test_invalid_requests_never_reach_razorpay(overrides) -> None:
    api = FakePaymentApi()

    with pytest.raises(ValueError):
        refund(gateway(api), **overrides)

    assert api.calls == []


def test_a_refusal_becomes_gateway_rejected() -> None:
    with pytest.raises(GatewayRejectedError):
        refund(gateway(FakePaymentApi(error=bad_request())))


@pytest.mark.parametrize("error", [ConnectionError("down"), TimeoutError("slow"), RuntimeError("boom")])
def test_any_other_failure_is_an_unknown_outcome(error) -> None:
    with pytest.raises(GatewayError) as exc_info:
        refund(gateway(FakePaymentApi(error=error)))

    assert not isinstance(exc_info.value, GatewayRejectedError)


@pytest.mark.parametrize(
    "response",
    [
        "not a dict",
        {},
        {"id": "pay_WRONGPREFIX", "amount": 40_000, "status": "processed"},
        {"id": "rfnd_X", "amount": 1, "status": "processed"},   # the amount differs from what we sent
        {"id": "rfnd_X", "amount": 40_000},                      # no status
    ],
)
def test_an_unexpected_response_is_refused(response) -> None:
    with pytest.raises(GatewayError):
        refund(gateway(FakePaymentApi(response=response)))