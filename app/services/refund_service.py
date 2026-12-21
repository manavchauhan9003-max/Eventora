import logging
from collections import Counter
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from app.services import notification_service
from sqlalchemy.orm import Session

from app.database.session import SessionLocal
from app.models.payment import PaymentStatus, Refund, RefundStatus
from app.repositories import payment_repository
from app.services import payment_gateway
from app.services.payment_gateway import (
    GatewayError,
    GatewayNotConfiguredError,
    GatewayRejectedError,
    PaymentGateway,
)

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
RETRY_AFTER = timedelta(minutes=5)


class RefundResult(StrEnum):
    PROCESSED = "processed"    # Razorpay finished it
    SUBMITTED = "submitted"    # Razorpay accepted it; the webhook will finish it
    FAILED = "failed"
    RETRY_LATER = "retry_later"
    SKIPPED = "skipped"        # not eligible, or someone else got there first


def _now() -> datetime:
    return datetime.now(UTC)


def process_refund(db: Session, gateway: PaymentGateway, refund_id: int) -> RefundResult:
    """Send ONE pending refund to Razorpay. Safe to call concurrently and repeatedly."""
    now = _now()
    payment_id = payment_repository.get_refund_payment_id(db, refund_id)
    if payment_id is None:
        return RefundResult.SKIPPED

    # ---- Phase A: claim (short transaction; lock order payment -> refund)
    payment = payment_repository.get_for_update(db, payment_id)
    refund = payment_repository.get_refund_for_update(db, refund_id)
    if refund is None or refund.status != RefundStatus.PENDING or refund.provider_refund_id is not None:
        db.commit()
        return RefundResult.SKIPPED
    if refund.attempts > 0 and refund.updated_at > now - RETRY_AFTER:
        db.commit()  # another worker claimed it moments ago, or the back-off is still running
        return RefundResult.SKIPPED
    if payment.status != PaymentStatus.CAPTURED:
        refund.status = RefundStatus.FAILED
        refund.failure_reason = "Payment is not refundable"
        notification_service.notify_refund(db, refund, payment)
        db.commit()
        return RefundResult.FAILED
    if refund.attempts >= MAX_ATTEMPTS:
        refund.status = RefundStatus.FAILED
        refund.failure_reason = f"Gave up after {refund.attempts} attempts; check the Razorpay Dashboard"
        notification_service.notify_refund(db, refund, payment)
        db.commit()
        return RefundResult.FAILED
    refund.attempts += 1
    attempt, amount_paise, provider_payment_id = refund.attempts, refund.amount_paise, payment.provider_payment_id
    db.commit()  # locks released: nothing is held during the Razorpay call

    # ---- Phase B: talk to Razorpay
    rejected = unknown = False
    result = None
    try:
        result = gateway.create_refund(
            payment_id=provider_payment_id,
            amount_paise=amount_paise,
            receipt=f"eventora-refund-{refund_id}",
            notes={"refund_id": str(refund_id)},
        )
    except GatewayRejectedError:
        rejected = True
    except GatewayError:
        unknown = True

    # ---- Phase C: record the outcome
    payment = payment_repository.get_for_update(db, payment_id)
    refund = payment_repository.get_refund_for_update(db, refund_id)
    if refund.status != RefundStatus.PENDING:
        db.commit()  # the webhook settled it while we were calling
        return RefundResult.SKIPPED
    if rejected:
        refund.status = RefundStatus.FAILED
        refund.failure_reason = "Razorpay rejected the refund"
        notification_service.notify_refund(db, refund, payment)
        db.commit()
        return RefundResult.FAILED
    if unknown:
        refund.failure_reason = f"Razorpay was unavailable (attempt {attempt})"

        db.commit()
        return RefundResult.RETRY_LATER

    refund.provider_refund_id = result.refund_id
    refund.failure_reason = None
    if result.status == "processed":
        refund.status = RefundStatus.PROCESSED
        refund.processed_at = _now()
        if payment.status == PaymentStatus.CAPTURED:
            payment.status = PaymentStatus.REFUNDED
        outcome = RefundResult.PROCESSED
    elif result.status == "failed":
        refund.status = RefundStatus.FAILED
        refund.failure_reason = "Razorpay reported the refund as failed"
        outcome = RefundResult.FAILED
    else:
        outcome = RefundResult.SUBMITTED  # stays pending, now carrying its provider id
    if refund.status != RefundStatus.PENDING:
        notification_service.notify_refund(db, refund, payment)
    db.commit()
    return outcome


def process_pending_refunds(db: Session, gateway: PaymentGateway, limit: int = 20) -> Counter:
    counts: Counter = Counter()
    for refund_id in payment_repository.eligible_refund_ids(db, _now(), RETRY_AFTER, limit):
        counts[process_refund(db, gateway, refund_id).value] += 1
    db.rollback()  # end the read-only transaction
    return counts


def process_pending_refunds_task() -> None:
    """Entry point after a response and for the script. Never raises."""
    try:
        gateway = payment_gateway.get_gateway()
    except GatewayNotConfiguredError:
        logger.warning("Refunds are queued but Razorpay is not configured")
        return
    try:
        with SessionLocal() as db:
            process_pending_refunds(db, gateway)
    except Exception:  # background work must never crash the worker
        logger.exception("Refund processing failed")


def list_refunds(db: Session, status: RefundStatus | None, page: int, page_size: int) -> tuple[list[Refund], int]:
    return payment_repository.list_refunds(db, status, (page - 1) * page_size, page_size)