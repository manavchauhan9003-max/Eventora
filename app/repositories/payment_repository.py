from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy import select, update
from app.models.payment import Payment, PaymentStatus, Refund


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