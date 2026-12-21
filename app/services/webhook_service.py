import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.payment import PaymentStatus, PaymentWebhookEvent, RefundStatus, WebhookEventStatus
from app.repositories import payment_repository
from app.services import payment_service
from app.services import notification_service

logger = logging.getLogger(__name__)
MAX_FAILURE_TEXT = 200
PROCESSED, IGNORED, FAILED = (
    WebhookEventStatus.PROCESSED, WebhookEventStatus.IGNORED, WebhookEventStatus.FAILED,
)


class WebhookOutcome(StrEnum):
    PROCESSED = "processed"
    IGNORED = "ignored"
    DUPLICATE = "duplicate"
    FAILED = "failed"


class _Anomaly(Exception):
    """A permanent problem with this event: record it, acknowledge it, never retry it."""


@dataclass(frozen=True)
class _Meta:
    event_type: str
    order_id: str | None
    payment_id: str | None


def _now() -> datetime:
    return datetime.now(UTC)


def _entity(payload: dict, kind: str) -> dict | None:
    try:
        entity = payload["payload"][kind]["entity"]
    except (KeyError, TypeError):
        return None
    return entity if isinstance(entity, dict) else None


def _text(value: Any, limit: int = 64) -> str | None:
    return value[:limit] if isinstance(value, str) and value else None


def _extract(payload: dict) -> _Meta:
    payment = _entity(payload, "payment") or {}
    return _Meta(
        event_type=_text(payload.get("event"), 100) or "unknown",
        order_id=_text(payment.get("order_id")),
        payment_id=_text(payment.get("id")),
    )


# ---------------------------------------------------------------- handlers
def _on_captured(db: Session, payload: dict) -> WebhookEventStatus:
    entity = _entity(payload, "payment")
    if (
        entity is None
        or not isinstance(entity.get("id"), str)
        or not isinstance(entity.get("order_id"), str)
        or not isinstance(entity.get("amount"), int)
        or not isinstance(entity.get("currency"), str)
    ):
        raise _Anomaly("Malformed payment entity")
    if entity.get("status") != "captured":
        return IGNORED
    payment = payment_repository.get_by_order_id(db, entity["order_id"])
    if payment is None:
        return IGNORED  # not one of our orders
    try:
        payment_service.settle_captured_payment(
            db, payment.id, entity["id"], amount_paise=entity["amount"], currency=entity["currency"]
        )
    except payment_service.PaymentMismatchError:
        raise _Anomaly("Payment data does not match our records") from None
    return PROCESSED


def _on_failed(db: Session, payload: dict) -> WebhookEventStatus:
    entity = _entity(payload, "payment")
    if entity is None or not isinstance(entity.get("order_id"), str):
        raise _Anomaly("Malformed payment entity")
    payment = payment_repository.get_by_order_id(db, entity["order_id"])
    if payment is None:
        return IGNORED
    payment = payment_repository.get_for_update(db, payment.id)
    if payment.status not in (PaymentStatus.INITIATED, PaymentStatus.CREATED):
        return IGNORED  # a failure must never override a captured, refunded or retired payment
    reason = entity.get("error_description") or entity.get("error_reason") or "Payment attempt failed"
    payment.failure_reason = str(reason)[:MAX_FAILURE_TEXT]  # status is NOT changed:the customer may retry
    notification_service.notify_payment_failed(db, payment)
    db.commit()
    return PROCESSED


def _find_refund(db: Session, entity: dict):
    refund_id, provider_payment_id = entity.get("id"), entity.get("payment_id")
    if not isinstance(refund_id, str) or not isinstance(provider_payment_id, str):
        raise _Anomaly("Malformed refund entity")
    payment = payment_repository.get_by_provider_payment_id(db, provider_payment_id)
    if payment is None:
        return None, None, refund_id
    payment = payment_repository.get_for_update(db, payment.id)  # lock order: payments, then refunds
    refund = (
        payment_repository.get_refund_by_provider_id(db, refund_id)
        or payment_repository.get_pending_refund_for_payment(db, payment.id)
        or payment_repository.get_recoverable_refund_for_payment(db, payment.id)
    )
    return payment, refund, refund_id


def _on_refund_processed(db: Session, payload: dict) -> WebhookEventStatus:
    entity = _entity(payload, "refund")
    if entity is None:
        raise _Anomaly("Malformed refund entity")
    payment, refund, refund_id = _find_refund(db, entity)
    if payment is None or refund is None:
        return IGNORED  # not a refund we issued (Dashboard refund or an auto-refund)
    if refund.payment_id != payment.id or entity.get("amount") != refund.amount_paise:
        raise _Anomaly("Refund data does not match our records")
    if refund.status == RefundStatus.PROCESSED:
        if refund.provider_refund_id != refund_id:
            raise _Anomaly("A different refund was already recorded")
        return PROCESSED  # idempotent
    if refund.status == RefundStatus.FAILED and payment_repository.has_active_refund(db, payment.id):
        raise _Anomaly("Refund reported processed after being marked failed")  # possibly refunded twice  # needs a human
    refund.status = RefundStatus.PROCESSED
    refund.provider_refund_id = refund_id
    refund.processed_at = _now()
    refund.failure_reason = None
    if payment.status == PaymentStatus.CAPTURED:
        payment.status = PaymentStatus.REFUNDED  # refunds are always full
    notification_service.notify_refund(db, refund, payment)
    db.commit()
    return PROCESSED


def _on_refund_failed(db: Session, payload: dict) -> WebhookEventStatus:
    entity = _entity(payload, "refund")
    if entity is None:
        raise _Anomaly("Malformed refund entity")
    payment, refund, refund_id = _find_refund(db, entity)
    if payment is None or refund is None or refund.status != RefundStatus.PENDING:
        return IGNORED  # unknown, or already settled: state-aware
    refund.status = RefundStatus.FAILED
    refund.provider_refund_id = refund_id
    refund.failure_reason = "Refund failed at the provider"
    notification_service.notify_refund(db, refund, payment)
    db.commit()
    return PROCESSED


def _dispatch(db: Session, event_type: str, payload: dict) -> WebhookEventStatus:
    if event_type in ("payment.captured", "order.paid"):
        return _on_captured(db, payload)
    if event_type == "payment.failed":
        return _on_failed(db, payload)
    if event_type == "refund.processed":
        return _on_refund_processed(db, payload)
    if event_type == "refund.failed":
        return _on_refund_failed(db, payload)
    return IGNORED  # payment.authorized, refund.created, refund.speed_changed, ...


def _finish(db: Session, event_pk: int, status: WebhookEventStatus, error: str | None = None) -> None:
    """Record the result. Best effort: a failure here is repaired by the provider's retry."""
    try:
        event = db.get(PaymentWebhookEvent, event_pk)
        event.status, event.error = status, error
        if status in (PROCESSED, IGNORED):
            event.processed_at = _now()
        db.commit()
    except SQLAlchemyError:
        logger.exception("Could not record the result of webhook event %s", event_pk)
        db.rollback()


def handle_razorpay_event(db: Session, provider_event_id: str, payload: dict) -> WebhookOutcome:
    """The caller has ALREADY verified the signature. Safe to call repeatedly with the same event."""
    meta = _extract(payload)
    inserted_id = payment_repository.insert_webhook_event(
        db, provider_event_id=provider_event_id, event_type=meta.event_type,
        order_id=meta.order_id, payment_id=meta.payment_id,
    )
    db.commit()  # the claim is now visible to a concurrent delivery of the same event

    if inserted_id is None:
        event = payment_repository.get_webhook_event_by_provider_id(db, provider_event_id)
        event.attempts += 1
        event_pk, finished = event.id, event.status in (PROCESSED, IGNORED)
        db.commit()
        if finished:
            return WebhookOutcome.DUPLICATE
        # unfinished or failed earlier: process again (the handlers are idempotent)
    else:
        event_pk = inserted_id

    try:
        status = _dispatch(db, meta.event_type, payload)
    except _Anomaly as exc:
        db.rollback()
        logger.error("Webhook %s rejected: %s", meta.event_type, exc)
        _finish(db, event_pk, FAILED, str(exc))
        return WebhookOutcome.FAILED
    except Exception:
        db.rollback()
        _finish(db, event_pk, FAILED, "Processing error")
        raise  # the router answers 500, so Razorpay retries
    _finish(db, event_pk, status)
    return WebhookOutcome(status.value)