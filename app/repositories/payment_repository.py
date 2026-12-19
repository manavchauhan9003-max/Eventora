from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy import select, update
from app.models.payment import Payment, PaymentStatus, PaymentWebhookEvent, Refund, RefundStatus
from sqlalchemy.dialects.postgresql import insert as pg_insert


_LIVE = (PaymentStatus.INITIATED, PaymentStatus.CREATED)


def add(db: Session, payment: Payment) -> Payment:
    db.add(payment)
    db.flush()  # runs the INSERT now, so uq_payments_booking_live is checked here
    return payment


def get_for_update(db: Session, payment_id: int) -> Payment | None:
    return db.scalar(
        select(Payment)
        .where(Payment.id == payment_id)
        .with_for_update()
        .execution_options(populate_existing=True)  # never trust a stale cached copy
    )


def get_live_for_update(db: Session, booking_id: int) -> Payment | None:
    """The booking's live payment, locked. The partial unique index allows at most one."""
    return db.scalar(
        select(Payment)
        .where(Payment.booking_id == booking_id, Payment.status.in_(_LIVE))
        .with_for_update()
        .execution_options(populate_existing=True)
    )

def get_by_order_id(db: Session, order_id: str) -> Payment | None:
    return db.scalar(select(Payment).where(Payment.provider_order_id == order_id))


def get_booking_id(db: Session, payment_id: int) -> int | None:
    return db.scalar(select(Payment.booking_id).where(Payment.id == payment_id))


def add_refund(db: Session, refund: Refund) -> Refund:
    db.add(refund)
    db.flush()
    return refund


def cancel_other_live(db: Session, booking_id: int, keep_id: int) -> None:
    """Once a booking is paid, any other open order for it must not be payable again."""
    db.execute(
        update(Payment)
        .where(Payment.booking_id == booking_id, Payment.id != keep_id, Payment.status.in_(_LIVE))
        .values(status=PaymentStatus.CANCELLED)
    )

def get_by_provider_payment_id(db: Session, provider_payment_id: str) -> Payment | None:
    return db.scalar(select(Payment).where(Payment.provider_payment_id == provider_payment_id))


def get_refund_by_provider_id(db: Session, provider_refund_id: str) -> Refund | None:
    return db.scalar(
        select(Refund)
        .where(Refund.provider_refund_id == provider_refund_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def get_pending_refund_for_payment(db: Session, payment_id: int) -> Refund | None:
    return db.scalar(
        select(Refund)
        .where(Refund.payment_id == payment_id, Refund.status == RefundStatus.PENDING)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def insert_webhook_event(
    db: Session, *, provider_event_id: str, event_type: str, order_id: str | None, payment_id: str | None
) -> int | None:
    """Returns the new row's id, or None when this event id was already stored (a duplicate)."""
    return db.scalar(
        pg_insert(PaymentWebhookEvent)
        .values(
            provider_event_id=provider_event_id,
            event_type=event_type,
            provider_order_id=order_id,
            provider_payment_id=payment_id,
        )
        .on_conflict_do_nothing(index_elements=["provider_event_id"])
        .returning(PaymentWebhookEvent.id)
    )


def get_webhook_event_by_provider_id(db: Session, provider_event_id: str) -> PaymentWebhookEvent | None:
    return db.scalar(
        select(PaymentWebhookEvent)
        .where(PaymentWebhookEvent.provider_event_id == provider_event_id)
        .execution_options(populate_existing=True)
    )

def retire_open_orders(db: Session, booking_id: int) -> None:
    """The booking can no longer produce tickets: mark its open order cancelled.

    Only 'created' orders are touched. 'initiated' ones may be mid-creation, and captured
    payments hold real money (refunds handle those)."""
    db.execute(
        update(Payment)
        .where(Payment.booking_id == booking_id, Payment.status == PaymentStatus.CREATED)
        .values(status=PaymentStatus.CANCELLED)
    )