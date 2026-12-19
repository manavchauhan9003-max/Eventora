"""Send queued refunds to Razorpay (the durable fallback; Celery will schedule it later).

Usage (from the project root):  python -m scripts.process_refunds
"""
from app.services import refund_service


def main() -> int:
    refund_service.process_pending_refunds_task()
    print("Refund processing finished (see the log for details)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())