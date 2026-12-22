"""WHAT to tell people (called inside business transactions) and delivering it later.

The notify_* functions only INSERT a row. They never commit and never talk to SMTP."""
import logging
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.booking import Booking, BookingStatus
from app.models.event import Event, EventStatus
from app.models.outbox import NotificationOutbox, OutboxStatus
from app.models.payment import Payment, Refund, RefundStatus
from app.models.user import User, UserRole
from app.repositories import outbox_repository
from app.services import email_provider, email_service
from app.services.email_service import EmailType, format_event_time, format_inr

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 8
LEASE = timedelta(minutes=5)     # how long a claimed row is hidden from other workers
MAX_AGE = timedelta(days=2)      # older emails are stale: skip them
BATCH_SIZE = 50
TIME_BUDGET_SECONDS = 40         # stays under the task's soft time limit


# ------------------------------------------------------------ recording
def _add(db: Session, email_type: EmailType, user_id: int, key: str, **context: str) -> None:
    outbox_repository.add_once(
        db, email_type=email_type.value, dedupe_key=key, user_id=user_id, context=context
    )


def _event_context(event: Event) -> dict[str, str]:
    return {
        "event_title": event.title,
        "starts_at": format_event_time(event.start_datetime, event.timezone),
        "venue": f"{event.venue_name}, {event.city}",
    }


def _alert_admins(db: Session, key: str, summary: str) -> None:
    ids = db.scalars(select(User.id).where(User.role == UserRole.ADMIN, User.is_active))
    for admin_id in ids.all():
        _add(db, EmailType.ADMIN_ALERT, admin_id, f"{key}:{admin_id}", summary=summary)


def notify_welcome(db: Session, user: User) -> None:
    _add(db, EmailType.WELCOME, user.id, f"welcome:{user.id}")


def notify_booking_confirmed(db: Session, booking: Booking) -> None:
    event = db.get(Event, booking.event_id)
    facts = {
        **_event_context(event),
        "booking_reference": booking.reference,
        "ticket_count": str(sum(item.quantity for item in booking.items)),
    }
    _add(
        db, EmailType.BOOKING_CONFIRMED, booking.customer_id, f"booking_confirmed:{booking.id}",
        **facts, total=format_inr(booking.total_paise), booking_id=str(booking.id),
    )
    _add(
        db, EmailType.ORGANIZER_NEW_BOOKING, event.organizer_id,
        f"organizer_new_booking:{booking.id}", **facts,
    )


def notify_booking_cancelled(db: Session, booking: Booking) -> None:
    event = db.get(Event, booking.event_id)
    email_type = (
        EmailType.EVENT_CANCELLED
        if event.status == EventStatus.CANCELLED
        else EmailType.BOOKING_CANCELLED
    )
    _add(
        db, email_type, booking.customer_id, f"booking_cancelled:{booking.id}",
        event_title=event.title, booking_reference=booking.reference,
    )


def notify_payment_failed(db: Session, payment: Payment) -> None:
    booking = payment.booking
    event = db.get(Event, booking.event_id)
    _add(
        db, EmailType.PAYMENT_FAILED, payment.customer_id, f"payment_failed:{payment.id}",
        event_title=event.title, booking_reference=booking.reference,
        total=format_inr(payment.amount_paise),
    )


def notify_refund(db: Session, refund: Refund, payment: Payment) -> None:
    """Call after setting the refund to processed or failed."""
    done = refund.status == RefundStatus.PROCESSED
    key = f"refund:{refund.id}:{refund.status.value}"
    _add(
        db, EmailType.REFUND_UPDATE, payment.customer_id, key,
        refund_status="completed" if done else "delayed (our team is checking it)",
        booking_reference=payment.booking.reference,
        total=format_inr(refund.amount_paise),
    )
    if not done:
        _alert_admins(db, f"admin_{key}", f"Refund {refund.id} failed and needs attention")


def notify_event_submitted(db: Session, event: Event) -> None:
    key = f"{event.id}:{event.submitted_at.isoformat()}"  # a resubmission is a new fact
    _add(db, EmailType.EVENT_SUBMITTED, event.organizer_id, f"event_submitted:{key}",
         event_title=event.title)
    _alert_admins(db, f"admin_event_submitted:{key}", f"Event {event.id} is waiting for review")


def notify_event_approved(db: Session, event: Event) -> None:
    _add(db, EmailType.EVENT_APPROVED, event.organizer_id, f"event_approved:{event.id}",
         **_event_context(event))


def notify_event_rejected(db: Session, event: Event) -> None:
    key = f"event_rejected:{event.id}:{event.reviewed_at.isoformat()}"
    _add(db, EmailType.EVENT_REJECTED, event.organizer_id, key,
         event_title=event.title, reason=event.rejection_reason)


def notify_event_cancelled(db: Session, event: Event) -> None:
    _add(db, EmailType.EVENT_CANCELLED, event.organizer_id, f"event_cancelled:{event.id}",
         event_title=event.title)


# ------------------------------------------------------------ delivering
def _attachments(db: Session, row: NotificationOutbox, user: User) -> tuple | None:
    """None means the email is no longer true and must not be sent."""
    if row.email_type != EmailType.BOOKING_CONFIRMED:
        return ()
    from app.services import ticket_service  # here to avoid an import cycle

    booking_id = int(row.context["booking_id"])
    booking = db.get(Booking, booking_id)
    if booking is None or booking.status != BookingStatus.CONFIRMED:
        return None
    pdf = ticket_service.render_booking_pdf(db, user, booking_id, datetime.now(UTC))
    return (email_provider.Attachment(pdf.filename, pdf.content),)


def _finish(db: Session, row_id: int, attempt: int, status: OutboxStatus,
            error: str | None = None) -> str:
    row = db.get(NotificationOutbox, row_id, with_for_update=True)
    if row is None or row.attempts != attempt:  # our lease ran out and someone else took over
        db.rollback()
        return "superseded"
    now = datetime.now(UTC)
    row.last_error = error
    if status == OutboxStatus.PENDING:  # temporary failure: 30s, 1m, 2m ... at most 1h
        if attempt >= MAX_ATTEMPTS:
            status = OutboxStatus.FAILED
        row.next_attempt_at = now + timedelta(seconds=min(30 * 2 ** (attempt - 1), 3600))
    elif status == OutboxStatus.SENT:
        row.sent_at = now
    row.status = status
    db.commit()
    if status == OutboxStatus.FAILED:
        logger.error("Notification %s failed permanently: %s", row_id, error)
    return "retry" if status == OutboxStatus.PENDING else status.value


def _deliver_next(db: Session, provider: email_provider.EmailProvider) -> str | None:
    # 1. Claim: a short transaction that counts the attempt and hides the row.
    now = datetime.now(UTC)
    row = outbox_repository.next_due(db, now)
    if row is None:
        db.rollback()
        return None
    row.attempts += 1
    row.next_attempt_at = now + LEASE
    row_id, attempt = row.id, row.attempts
    db.commit()

    # 2. Build and send. No row lock is held while SMTP is slow.
    try:
        user = db.get(User, row.user_id)
        context, attachments = None, None
        if user is not None and user.is_active and now - row.created_at <= MAX_AGE:
            from app.services import reminder_service  # here to avoid an import cycle

            context = reminder_service.current_context(db, row, user)
        if context is not None:
            attachments = _attachments(db, row, user)
        if attachments is None:
            db.rollback()
            return _finish(db, row_id, attempt, OutboxStatus.SKIPPED)
        email = email_service.build_email(
            EmailType(row.email_type), to_address=user.email, to_name=user.full_name,
            context=context, attachments=attachments,
        )
        db.rollback()  # end the read transaction before the network call
        provider.send(email)
    except email_provider.PermanentEmailError as exc:
        db.rollback()
        return _finish(db, row_id, attempt, OutboxStatus.FAILED, str(exc))
    except Exception as exc:  # one bad row must never block the queue
        db.rollback()
        logger.warning("Notification %s not sent (%s)", row_id, type(exc).__name__)
        return _finish(db, row_id, attempt, OutboxStatus.PENDING, type(exc).__name__)
    return _finish(db, row_id, attempt, OutboxStatus.SENT)


def dispatch_due(session_factory: Callable[[], Session]) -> Counter:
    counts: Counter = Counter()
    try:
        provider = email_provider.get_email_provider()
    except email_provider.EmailNotConfiguredError:
        return counts  # rows wait; no attempts are used up
    deadline = time.monotonic() + TIME_BUDGET_SECONDS
    for _ in range(BATCH_SIZE):
        with session_factory() as db:
            outcome = _deliver_next(db, provider)
        if outcome is None or time.monotonic() > deadline:
            break
        counts[outcome] += 1
    return counts