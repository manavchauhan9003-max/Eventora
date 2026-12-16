"""Create ONE Rs 1 order in Razorpay TEST mode to prove the keys work. No payment is made.

Usage (from the project root):  python -m scripts.check_razorpay
"""
import secrets

from app.core.config import get_settings
from app.services import payment_gateway


def main() -> int:
    settings = get_settings()
    if settings.environment == "production":
        print("Refusing to run in production")
        return 1
    if not settings.razorpay_enabled:
        print("Razorpay keys are not configured in .env")
        return 1

    try:
        order = payment_gateway.get_gateway().create_order(
            amount_paise=payment_gateway.MIN_ORDER_PAISE,
            receipt=f"eventora-check-{secrets.token_hex(6)}",
            notes={"purpose": "connectivity check"},
        )
    except payment_gateway.GatewayRejectedError:
        print("Razorpay rejected the request: check the key ID and secret (test mode)")
        return 1
    except payment_gateway.GatewayError:
        print("Could not reach Razorpay (network, timeout or outage)")
        return 1

    print(f"OK: created order {order.order_id} for {order.amount_paise} paise")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())