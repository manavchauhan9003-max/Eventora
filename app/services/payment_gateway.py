"""All Razorpay access lives here, behind a small interface so tests never call the real API."""
import hashlib
import hmac
import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol

import razorpay
from razorpay.errors import BadRequestError

from app.core.config import get_settings

logger = logging.getLogger(__name__)

MIN_ORDER_PAISE = 100    # Razorpay: the amount must be at least INR 1.00
MAX_RECEIPT_LENGTH = 40  # Razorpay: at most 40 characters, unique per order
CURRENCY = "INR"


class GatewayError(Exception):
    """Razorpay was unreachable, timed out, or returned something unusable."""


class GatewayRejectedError(GatewayError):
    """Razorpay understood the request and refused it (a 400-class answer)."""


class GatewayNotConfiguredError(Exception):
    """No Razorpay keys are configured."""


@dataclass(frozen=True)
class GatewayOrder:
    order_id: str
    amount_paise: int
    currency: str


class PaymentGateway(Protocol):
    def create_order(
        self, *, amount_paise: int, receipt: str, notes: dict[str, str]
    ) -> GatewayOrder: ...


class RazorpayGateway:
    def __init__(
        self,
        key_id: str,
        key_secret: str,
        timeout_seconds: float,
        *,
        base_url: str | None = None,  # only for tests and experiments
        client: Any = None,           # lets tests inject a fake SDK client
    ) -> None:
        if client is None:
            options = {"base_url": base_url} if base_url else {}
            client = razorpay.Client(auth=(key_id, key_secret), **options)
            client.set_app_details({"title": "Eventora", "version": "0.1.0"})
        self._client = client
        self._apply_timeout(timeout_seconds)

    def _apply_timeout(self, timeout_seconds: float) -> None:
        """Give every HTTP call a default timeout, whatever the SDK does internally."""
        session = getattr(self._client, "session", None)
        original = getattr(session, "request", None)
        if original is None:
            logger.warning("Razorpay client exposes no HTTP session: calls have NO timeout")
            return

        def request_with_timeout(*args: Any, **kwargs: Any) -> Any:
            if kwargs.get("timeout") is None:
                kwargs["timeout"] = timeout_seconds
            return original(*args, **kwargs)

        session.request = request_with_timeout

    def create_order(
        self, *, amount_paise: int, receipt: str, notes: dict[str, str]
    ) -> GatewayOrder:
        # Programming errors, not gateway errors: fail loudly before any network call.
        if amount_paise < MIN_ORDER_PAISE:
            raise ValueError(f"Razorpay needs at least {MIN_ORDER_PAISE} paise")
        if not receipt or len(receipt) > MAX_RECEIPT_LENGTH or not receipt.isascii():
            raise ValueError("receipt must be 1-40 ASCII characters")

        try:
            data = self._client.order.create(
                {"amount": amount_paise, "currency": CURRENCY, "receipt": receipt, "notes": notes}
            )
        except BadRequestError as exc:
            # Also what a wrong key looks like ("Authentication failed"), so it is logged loudly.
            logger.error("Razorpay rejected order creation (%s)", type(exc).__name__)
            raise GatewayRejectedError("Razorpay rejected the request") from None
        except Exception as exc:  # network errors, timeouts, 5xx: all arrive as different types
            logger.warning("Razorpay order creation failed (%s)", type(exc).__name__)
            raise GatewayError("Razorpay is unavailable") from None

        order_id = data.get("id") if isinstance(data, dict) else None
        if (
            not isinstance(order_id, str)
            or not order_id.startswith("order_")
            or data.get("amount") != amount_paise
            or data.get("currency") != CURRENCY
        ):
            logger.error("Razorpay returned an unexpected order response")
            raise GatewayError("Unexpected response from Razorpay")
        return GatewayOrder(order_id=order_id, amount_paise=amount_paise, currency=CURRENCY)


def verify_webhook_signature(raw_body: bytes, signature: str | None, secret: str) -> bool:
    """HMAC-SHA256 of the RAW body with the webhook secret, compared in constant time.

    Never pass a parsed-and-reserialized body: the signature covers the exact bytes."""
    if not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    # Bytes on both sides: compare_digest raises TypeError for non-ASCII str.
    return hmac.compare_digest(expected.encode("ascii"), signature.strip().encode("utf-8", "replace"))


@lru_cache
def _build_gateway(key_id: str, key_secret: str, timeout_seconds: float) -> RazorpayGateway:
    return RazorpayGateway(key_id, key_secret, timeout_seconds)


def get_gateway() -> PaymentGateway:
    """One shared gateway. Also used as a FastAPI dependency, so tests can override it."""
    settings = get_settings()
    if not settings.razorpay_enabled:
        raise GatewayNotConfiguredError
    return _build_gateway(
        settings.razorpay_key_id,
        settings.razorpay_key_secret.get_secret_value(),
        settings.razorpay_timeout_seconds,
    )