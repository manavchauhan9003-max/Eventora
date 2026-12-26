import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from enum import StrEnum
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.booking import Booking, BookingStatus
from app.models.payment import Payment, PaymentStatus, Refund, RefundReason
from app.models.user import User
from app.repositories import payment_repository
from app.services import booking_service, payment_gateway,notification_service
from app.services.payment_gateway import (
    MIN_ORDER_PAISE,
    GatewayError,
    GatewayRejectedError,
    PaymentGateway,
    GatewayNotConfiguredError,
)

logger = logging.getLogger(__name__)

# A payment still 'initiated' after this long is a crashed attempt, not one in flight.
STALE_INITIATED_AFTER = timedelta(minutes=2)
# However often orders are created, a booking never holds tickets longer than this in total.
MAX_PAYMENT_HOLD = timedelta(minutes=60)


class BookingNotPayableError(Exception):
    """The booking cannot be paid right now (the message says why)."""


class PaymentInProgressError(Exception):
    """Another request is already setting up a payment for this booking."""


@dataclass(frozen=True)
class PaymentOrder:
    payment: Payment
    booking: Booking
    replayed: bool


def _now() -> datetime:
    return datetime.now(UTC)


def _ensure_payable(booking: Booking, now: datetime) -> None:
    if booking.status != BookingStatus.PENDING:
        raise BookingNotPayableError(f"This booking is {booking.status.value} and cannot be paid")
    if booking.expires_at <= now:
        raise BookingNotPayableError("The hold on these tickets has expired")
    if booking.total_paise == 0:
        raise BookingNotPayableError("This booking is free: confirm it instead of paying")
    if booking.total_paise < MIN_ORDER_PAISE:
        raise BookingNotPayableError("The total is below the minimum online payment of INR 1.00")


def _extend_hold(booking: Booking, now: datetime, window: timedelta) -> None:
    """Give the customer time to pay. Capped, and it never shortens an existing hold."""
    target = max(booking.expires_at, min(now + window, booking.created_at + MAX_PAYMENT_HOLD))
    if target > booking.expires_at:
        booking.expires_at = target


def create_payment_order(
    db: Session, gateway: PaymentGateway, customer: User, booking_id: int
) -> PaymentOrder:
    window = timedelta(minutes=get_settings().payment_window_minutes)
    booking_service.get_customer_booking(db, customer, booking_id)  # 404 unless it is theirs
    now = _now()

    # ---- Phase A: decide and record, under locks (ticket types -> booking -> payment) ----
    with booking_service.locked_booking(db, booking_id) as (booking, _tickets):
        _ensure_payable(booking, now)

        live = payment_repository.get_live_for_update(db, booking.id)
        if live is not None:
            if live.status == PaymentStatus.CREATED and live.failure_reason is None:
                _extend_hold(booking, now, window)
                db.commit()
                return PaymentOrder(live, booking, replayed=True)
            if live.status == PaymentStatus.INITIATED and now - live.updated_at < STALE_INITIATED_AFTER:
                raise PaymentInProgressError
            if live.status == PaymentStatus.CREATED:  # retry after a recorded failure: new order
                live.status = PaymentStatus.CANCELLED
            else:  # an abandoned setup
                live.status = PaymentStatus.FAILED
                live.failure_reason = "Order setup was abandoned"
            db.flush()  # retire the old row before inserting the new live one

        _extend_hold(booking, now, window)
        payment = Payment(
            booking_id=booking.id,
            customer_id=booking.customer_id,
            amount_paise=booking.total_paise,  # from the database, never from the client
        )
        try:
            payment_repository.add(db, payment)
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
            if constraint == "uq_payments_booking_live":
                raise PaymentInProgressError from None
            raise
        db.commit()  # locks released; no connection is held during the Razorpay call below
        payment_id, amount_paise, reference = payment.id, payment.amount_paise, booking.reference

    # ---- Phase B: talk to Razorpay with NO locks held ----
    try:
        order = gateway.create_order(
            amount_paise=amount_paise,
            receipt=f"eventora-pay-{payment_id}",
            notes={"booking_reference": reference, "payment_id": str(payment_id)},
        )
    except GatewayError as exc:
        reason = (
            "Razorpay rejected the order"
            if isinstance(exc, GatewayRejectedError)
            else "Razorpay was unavailable"
        )
        _record_order_failure(db, payment_id, reason)
        raise

    # ---- Phase C: remember the order ----
    payment = _store_order(db, payment_id, order.order_id)
    return PaymentOrder(payment, booking, replayed=False)


def _record_order_failure(db: Session, payment_id: int, reason: str) -> None:
    """Best effort: a failure here must not hide the original gateway error."""
    try:
        payment = payment_repository.get_for_update(db, payment_id)
        if payment is not None and payment.status == PaymentStatus.INITIATED:
            payment.status = PaymentStatus.FAILED
            payment.failure_reason = reason
            db.commit()
        else:
            db.rollback()
    except SQLAlchemyError:
        logger.exception("Could not record a payment order failure")
        db.rollback()


def _store_order(db: Session, payment_id: int, order_id: str) -> Payment:
    """Phase C. Same lock order as everywhere else: ticket types, booking, then payment."""
    booking_id = payment_repository.get_booking_id(db, payment_id)
    with booking_service.locked_booking(db, booking_id) as (booking, _tickets):
        payment = payment_repository.get_for_update(db, payment_id)
        if payment is None or payment.status != PaymentStatus.INITIATED:
            # Our row was retired (stale cleanup) while Razorpay was answering. The order is orphaned.
            logger.warning("Payment %s changed while its order was being created", payment_id)
            raise PaymentInProgressError

        payment.provider_order_id = order_id  # always record it: a payment on this order must stay traceable
        if booking.status != BookingStatus.PENDING:
            # The booking was cancelled or expired while Razorpay was creating the order.
            payment.status = PaymentStatus.CANCELLED
            db.commit()
            raise BookingNotPayableError(f"This booking is {booking.status.value} and cannot be paid")
        payment.status = PaymentStatus.CREATED
        db.commit()
    return payment

class PaymentNotFoundError(Exception):
    pass


class InvalidSignatureError(Exception):
    pass


class PaymentMismatchError(Exception):
    """The provider's data does not match our records (order, amount, currency, or payment id)."""


class PaymentNotCapturedYetError(Exception):
    """Authorized but not captured: the webhook will settle it when it is."""


class PaymentNotCompletedError(Exception):
    pass


class SettleKind(StrEnum):
    CONFIRMED = "confirmed"                  # this call confirmed the booking
    ALREADY_CONFIRMED = "already_confirmed"  # an earlier call did
    UNFULFILLED = "unfulfilled"              # money received, booking not confirmed: refund queued


@dataclass(frozen=True)
class Settlement:
    payment: Payment
    booking: Booking
    kind: SettleKind


def settle_captured_payment(
    db: Session,
    payment_id: int,
    provider_payment_id: str,
    *,
    amount_paise: int | None = None,
    currency: str | None = None,
    now: datetime | None = None,
) -> Settlement:
    """Record a captured payment and confirm its booking. Shared by /payments/verify and the webhook.

    Idempotent. Locks: ticket types -> booking -> payment. No external calls happen here."""
    now = now or _now()
    booking_id = payment_repository.get_booking_id(db, payment_id)
    if booking_id is None:
        raise PaymentNotFoundError

    with booking_service.locked_booking(db, booking_id) as (booking, ticket_types):
        payment = payment_repository.get_for_update(db, payment_id)
        if payment is None or payment.booking_id != booking.id:
            raise PaymentNotFoundError
        if (amount_paise is not None and amount_paise != payment.amount_paise) or (
            currency is not None and currency != payment.currency
        ):
            raise PaymentMismatchError

        if payment.status in (PaymentStatus.CAPTURED, PaymentStatus.REFUNDED):
            if payment.provider_payment_id != provider_payment_id:
                raise PaymentMismatchError  # a different payment claims the same order
            db.commit()  # nothing changed: ends the transaction and releases the locks
            kind = (
                SettleKind.ALREADY_CONFIRMED
                if booking.status == BookingStatus.CONFIRMED
                else SettleKind.UNFULFILLED
            )
            return Settlement(payment, booking, kind)

        payment.status = PaymentStatus.CAPTURED
        payment.provider_payment_id = provider_payment_id
        payment.captured_at = now
        payment.failure_reason = None

        if booking.status == BookingStatus.PENDING and booking.expires_at > now:
            booking_service.confirm_locked(booking, ticket_types, now)
            notification_service.notify_booking_confirmed(db, booking)
            payment_repository.cancel_other_live(db, booking.id, payment.id)
            kind = SettleKind.CONFIRMED
        else:
            if booking.status == BookingStatus.PENDING:  # overdue hold: free the tickets now
                booking_service.expire_locked(booking, ticket_types, now)
            # Late payment, cancelled booking, or a duplicate payment: queue a full refund (Step 8 sends it).
            payment_repository.add_refund(
                db,
                Refund(
                    payment_id=payment.id,
                    amount_paise=payment.amount_paise,
                    reason=RefundReason.LATE_PAYMENT,
                ),
            )
            kind = SettleKind.UNFULFILLED
        db.commit()
    return Settlement(payment, booking, kind)


def verify_payment(
    db: Session,
    gateway: PaymentGateway,
    customer: User,
    order_id: str,
    provider_payment_id: str,
    signature: str,
) -> Settlement:
    customer_id = customer.id  # read once: the rollback below expires loaded objects
    payment = payment_repository.get_by_order_id(db, order_id)
    if payment is None or payment.customer_id != customer_id:
        raise PaymentNotFoundError  # same answer for "unknown" and "not yours"
    payment_id, stored_order_id = payment.id, payment.provider_order_id
    amount_paise, currency = payment.amount_paise, payment.currency
    already_captured = (
        payment.status in (PaymentStatus.CAPTURED, PaymentStatus.REFUNDED)
        and payment.provider_payment_id == provider_payment_id
    )
    db.rollback()  # end the read transaction: no connection is held during the Razorpay call

    secret = get_settings().razorpay_key_secret
    if secret is None:
        raise GatewayNotConfiguredError
    if not payment_gateway.verify_payment_signature(
        stored_order_id, provider_payment_id, signature, secret.get_secret_value()
    ):
        logger.warning("Invalid payment signature for payment %s", payment_id)
        raise InvalidSignatureError

    if already_captured:
        return settle_captured_payment(db, payment_id, provider_payment_id)

    fetched = gateway.fetch_payment(provider_payment_id)  # GatewayError propagates
    if (
        fetched.order_id != stored_order_id
        or fetched.amount_paise != amount_paise
        or fetched.currency != currency
    ):
        logger.error("Provider data does not match payment %s", payment_id)
        raise PaymentMismatchError
    if fetched.status == "authorized":
        raise PaymentNotCapturedYetError
    if fetched.status != "captured":
        raise PaymentNotCompletedError
    return settle_captured_payment(
        db, payment_id, provider_payment_id, amount_paise=fetched.amount_paise, currency=fetched.currency
    )