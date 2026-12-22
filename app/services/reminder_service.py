"""Emails that depend on WHEN an event happens: reminders and reschedule notices."""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.booking import Booking, BookingStatus
from app.models.event import Event, EventStatus
from app.models.outbox import NotificationOutbox
from app.models.user import User
from app.repositories import outbox_repository
from app.services import notification_service
from app.services.email_service import EmailType


def _references(
    db: Session,
    event_id: int,
    *,
    customer_id: int | None = None,
    confirmed_by: datetime | None = None,
) -> dict[int, str]:
    """{customer_id: "REF1, REF2"} for confirmed bookings: ONE email per customer."""
    stmt = (
        select(Booking.customer_id, Booking.reference)
        .where(Booking.event_id == event_id, Booking.status == BookingStatus.CONFIRMED)
        .order_by(Booking.id)
    )
    if customer_id is not None:
        stmt = stmt.where(Booking.customer_id == customer_id)
    if confirmed_by is not None:
        stmt = stmt.where(Booking.confirmed_at <= confirmed_by)
    found: dict[int, list[str]] = {}
    for owner, reference in db.execute(stmt):
        found.setdefault(owner, []).append(reference)
    return {owner: ", ".join(refs) for owner, refs in found.items()}


def _row(email_type: EmailType, event: Event, customer_id: int,
         references: str, key: str) -> dict:
    return {
        "email_type": email_type.value,
        "dedupe_key": key,
        "user_id": customer_id,
        "context": {
            **notification_service._event_context(event),
            "booking_reference": references,
            # Used at send time to check that the email is still true.
            "event_id": str(event.id),
            "start_ts": str(int(event.start_datetime.timestamp())),
        },
    }


def queue_due_reminders(db: Session, now: datetime) -> int:
    """Record reminders for events entering a reminder window. Safe to repeat. Commits."""
    offsets = get_settings().reminder_offsets
    events = db.scalars(
        select(Event).where(
            Event.status == EventStatus.PUBLISHED,
            Event.start_datetime > now,
            Event.start_datetime <= now + timedelta(hours=offsets[-1]),
        )
    ).all()

    customers = 0
    for event in events:
        # Only the closest window: an event 10 hours away gets the 24h reminder, not 168h too.
        offset = next(o for o in offsets if event.start_datetime - now <= timedelta(hours=o))
        # Someone who booked inside the window has just had a confirmation email.
        holders = _references(
            db, event.id, confirmed_by=event.start_datetime - timedelta(hours=offset)
        )
        start_ts = int(event.start_datetime.timestamp())
        outbox_repository.add_many_once(db, [
            _row(EmailType.EVENT_REMINDER, event, customer_id, references,
                 f"reminder:{event.id}:{customer_id}:{offset}:{start_ts}")
            for customer_id, references in holders.items()
        ])
        customers += len(holders)
        db.commit()  # one event at a time keeps transactions short
    return customers


def notify_rescheduled(db: Session, event: Event, now: datetime) -> None:
    """The caller holds the event lock and commits."""
    outbox_repository.add_many_once(db, [
        _row(EmailType.EVENT_RESCHEDULED, event, customer_id, references,
             f"rescheduled:{event.id}:{customer_id}:{now.isoformat()}")
        for customer_id, references in _references(db, event.id).items()
    ])


def current_context(db: Session, row: NotificationOutbox, user: User) -> dict | None:
    """Time-dependent emails are re-checked just before sending. None means: do not send."""
    if "start_ts" not in row.context:
        return row.context
    event = db.get(Event, int(row.context["event_id"]))
    if (
        event is None
        or event.status != EventStatus.PUBLISHED
        or str(int(event.start_datetime.timestamp())) != row.context["start_ts"]
    ):
        return None
    references = _references(db, event.id, customer_id=user.id).get(user.id)
    if references is None:
        return None  # every booking was cancelled in the meantime
    return {**row.context, "booking_reference": references}