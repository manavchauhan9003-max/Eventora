"""Send a SIGNED, fake Razorpay webhook to the local API. Razorpay is not involved.

Usage (server running):
  python -m scripts.send_test_webhook --event payment.captured --order-id order_X --amount 40000
Repeat with the same --event-id to see duplicate handling.
"""
import argparse
import hashlib
import hmac
import json
import secrets

import httpx

from app.core.config import get_settings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--event", choices=["payment.captured", "payment.failed"], required=True)
    parser.add_argument("--order-id", required=True)
    parser.add_argument("--amount", type=int, required=True, help="paise")
    parser.add_argument("--payment-id", default=f"pay_LOCAL{secrets.token_hex(6)}")
    parser.add_argument("--event-id", default=f"evt_local_{secrets.token_hex(6)}")
    parser.add_argument("--url", default="http://127.0.0.1:8000/api/v1/webhooks/razorpay")
    args = parser.parse_args()

    settings = get_settings()
    if settings.environment == "production" or settings.razorpay_webhook_secret is None:
        print("Refusing: production, or RAZORPAY_WEBHOOK_SECRET is not set")
        return 1

    captured = args.event == "payment.captured"
    entity = {
        "id": args.payment_id, "entity": "payment", "amount": args.amount, "currency": "INR",
        "order_id": args.order_id, "status": "captured" if captured else "failed",
    }
    if not captured:
        entity["error_description"] = "Simulated failure"
    raw = json.dumps({"entity": "event", "event": args.event, "payload": {"payment": {"entity": entity}}},
                     separators=(",", ":")).encode()
    signature = hmac.new(settings.razorpay_webhook_secret.get_secret_value().encode(), raw, hashlib.sha256).hexdigest()

    response = httpx.post(
        args.url, content=raw, timeout=10,
        headers={"Content-Type": "application/json", "X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": args.event_id},
    )
    print(f"{response.status_code} {response.text}  (event id {args.event_id}, payment id {args.payment_id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())