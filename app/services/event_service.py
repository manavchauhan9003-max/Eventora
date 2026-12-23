import secrets

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.event import Event, EventStatus
from app.models.user import User, UserRole
from app.repositories import category_repository, event_repository, ticket_type_repository
from app.schemas.event import EventCreate, EventUpdate
from app.utils import banner_storage
from app.utils.slug import slugify
from app.services import booking_service, notification_service, reminder_service
from datetime import UTC, datetime
from app.services import booking_service
from app.services.event_status import (
    DELETABLE_STATUSES,
    EDITABLE_STATUSES,
    Actor,
    ensure_transition,
)

_SLUG_ATTEMPTS = 3


class EventNotFoundError(Exception):
    """Missing, or not visible to / not owned by the caller (deliberately the same)."""


class CategoryDoesNotExistError(Exception):
    """The category_id in the request body does not exist."""


class EventNotEditableError(Exception):
    """Only draft and rejected events can be edited."""


class EventNotDeletableError(Exception):
    """Only draft and rejected events can be deleted."""


class EventBannerNotEditableError(Exception):
    """Cancelled or completed events cannot have their banner changed."""


class EventValidationError(Exception):
    """A rule that needs stored data failed (e.g. merged dates are inconsistent)."""

class EventStartInPastError(Exception):
    """The event's start time has already passed."""

def _new_slug(title: str) -> str:
    base = slugify(title)[:200].strip("-") or "event"
    return f"{base}-{secrets.token_hex(4)}"


def _violated_constraint(exc: IntegrityError) -> str | None:
    return getattr(getattr(exc.orig, "diag", None), "constraint_name", None)


def _get_owned(db: Session, organizer: User, event_id: int, *, for_update: bool = False) -> Event:
    """Object-level authorization: the caller must own this event."""
    event = event_repository.get_by_id(db, event_id, for_update=for_update)
    if event is None or event.organizer_id != organizer.id:
        raise EventNotFoundError
    return event


def create_event(db: Session, organizer: User, data: EventCreate) -> Event:
    category = category_repository.get_by_id(db, data.category_id)
    if category is None:
        raise CategoryDoesNotExistError

    values = data.model_dump(exclude={"category_id"})
    for _ in range(_SLUG_ATTEMPTS):
        event = Event(
            organizer_id=organizer.id,  # from the token's user, never from the body
            category=category,
            slug=_new_slug(data.title),
            **values,
        )  # status is not set here: the model default is DRAFT
        try:
            event_repository.add(db, event)
            db.commit()
            return event
        except IntegrityError as exc:
            db.rollback()
            if _violated_constraint(exc) != "uq_events_slug":
                raise
    raise RuntimeError("Could not generate a unique event slug")


def get_visible_event(db: Session, event_id: int, viewer: User | None) -> Event:
    """Published or completed: everyone. Otherwise only the owner or an admin. Else: 404."""
    event = event_repository.get_by_id(db, event_id)
    if event is None:
        raise EventNotFoundError
    if event.status in (EventStatus.PUBLISHED, EventStatus.COMPLETED):
        return event
    if viewer is not None and (
        viewer.role == UserRole.ADMIN or event.organizer_id == viewer.id
    ):
        return event
    raise EventNotFoundError


def list_my_events(
    db: Session,
    organizer: User,
    status: EventStatus | None,
    page: int,
    page_size: int,
) -> tuple[list[Event], int]:
    return event_repository.list_by_organizer(
        db, organizer.id, status, offset=(page - 1) * page_size, limit=page_size
    )


def update_event(db: Session, organizer: User, event_id: int, data: EventUpdate) -> Event:
    event = _get_owned(db, organizer, event_id)
    if event.status not in EDITABLE_STATUSES:
        raise EventNotEditableError

    changes = data.model_dump(exclude_unset=True)
    if "category_id" in changes:
        category = category_repository.get_by_id(db, changes.pop("category_id"))
        if category is None:
            raise CategoryDoesNotExistError
        event.category = category
    for name, value in changes.items():
        setattr(event, name, value)

    # A partial update can create an inconsistent pair (e.g. only end_datetime sent).
    if event.end_datetime <= event.start_datetime:
        db.rollback()
        raise EventValidationError("end_datetime must be after start_datetime")

    db.commit()
    return event


def delete_event(db: Session, organizer: User, event_id: int) -> None:
    event = _get_owned(db, organizer, event_id)
    if event.status not in DELETABLE_STATUSES:
        raise EventNotDeletableError
    old_banner = event.banner_image_url
    event_repository.delete(db, event)
    db.commit()
    banner_storage.delete_local_banner(old_banner)


_BANNER_LOCKED_STATUSES = frozenset({EventStatus.CANCELLED, EventStatus.COMPLETED})


def update_event_banner_url(
    db: Session, organizer: User, event_id: int, banner_url: str | None
) -> Event:
    """Allow owners to add, replace, or remove the banner photo of any active event."""
    event = _get_owned(db, organizer, event_id)
    if event.status in _BANNER_LOCKED_STATUSES:
        raise EventBannerNotEditableError
    old_banner = event.banner_image_url
    event.banner_image_url = banner_url
    db.commit()
    if old_banner != banner_url:
        banner_storage.delete_local_banner(old_banner)
    return event


def replace_event_banner_file(
    db: Session, organizer: User, event_id: int, raw_bytes: bytes
) -> Event:
    """Validate and save an uploaded banner photo for any active owned event."""
    event = _get_owned(db, organizer, event_id)
    if event.status in _BANNER_LOCKED_STATUSES:
        raise EventBannerNotEditableError
    new_url = banner_storage.save_banner_image(raw_bytes)
    old_banner = event.banner_image_url
    event.banner_image_url = new_url
    try:
        db.commit()
    except Exception:
        db.rollback()
        banner_storage.delete_local_banner(new_url)
        raise
    banner_storage.delete_local_banner(old_banner)
    return event

def _now() -> datetime:
    return datetime.now(UTC)


def submit_event(db: Session, organizer: User, event_id: int) -> Event:
    event = _get_owned(db, organizer, event_id, for_update=True)
    ensure_transition(event.status, EventStatus.PENDING_APPROVAL, Actor.OWNER)

    now = _now()
    if event.start_datetime <= now:
        raise EventStartInPastError

    event.status = EventStatus.PENDING_APPROVAL
    event.submitted_at = now
    # A fresh review cycle: forget the previous outcome.
    event.rejection_reason = None
    event.reviewed_by_id = None
    event.reviewed_at = None
    notification_service.notify_event_submitted(db, event)
    db.commit()
    return event


def cancel_event(db: Session, user: User, event_id: int) -> Event:
    """Owner (by ownership) or admin (any event) may cancel."""
    if user.role == UserRole.ADMIN:
        event = event_repository.get_by_id(db, event_id, for_update=True)
        if event is None:
            raise EventNotFoundError
        actor = Actor.ADMIN
    else:
        event = _get_owned(db, user, event_id, for_update=True)
        actor = Actor.OWNER

    ensure_transition(event.status, EventStatus.CANCELLED, actor)
    event.status = EventStatus.CANCELLED
    # Same transaction: no booking can outlive its cancelled event, and no ticket stays held.
    # Phase 6 will add refunds for confirmed bookings here.
    booking_service.cancel_bookings_for_event(db, event.id, _now())
    notification_service.notify_event_cancelled(db, event)
    db.commit()
    return event


def approve_event(db: Session, admin: User, event_id: int) -> Event:
    event = event_repository.get_by_id(db, event_id, for_update=True)
    if event is None:
        raise EventNotFoundError
    ensure_transition(event.status, EventStatus.PUBLISHED, Actor.ADMIN)

    now = _now()
    if event.start_datetime <= now:
        raise EventStartInPastError  # the admin should reject it instead

    event.status = EventStatus.PUBLISHED
    event.published_at = now
    event.reviewed_by_id = admin.id
    event.reviewed_at = now
    event.rejection_reason = None
    notification_service.notify_event_approved(db, event)
    db.commit()
    return event


def reject_event(db: Session, admin: User, event_id: int, reason: str) -> Event:
    event = event_repository.get_by_id(db, event_id, for_update=True)
    if event is None:
        raise EventNotFoundError
    ensure_transition(event.status, EventStatus.REJECTED, Actor.ADMIN)

    event.status = EventStatus.REJECTED
    event.rejection_reason = reason
    event.reviewed_by_id = admin.id
    event.reviewed_at = _now()
    notification_service.notify_event_rejected(db, event)
    db.commit()
    return event


def list_for_admin(
    db: Session, status: EventStatus | None, page: int, page_size: int
) -> tuple[list[Event], int]:
    return event_repository.list_for_admin(
        db, status, offset=(page - 1) * page_size, limit=page_size
    )


def list_pending(db: Session, page: int, page_size: int) -> tuple[list[Event], int]:
    return event_repository.list_for_admin(
        db,
        EventStatus.PENDING_APPROVAL,
        offset=(page - 1) * page_size,
        limit=page_size,
        oldest_submission_first=True,
    )

def list_public_events(
    db: Session,
    *,
    q: str | None,
    category_id: int | None,
    city: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
    sort_by: str,
    order: str,
    page: int,
    page_size: int,
) -> tuple[list[Event], int]:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise EventValidationError("date_from must not be after date_to")

    return event_repository.list_public(
        db,
        now=_now(),
        q=(q or "").strip() or None,  # whitespace-only counts as "no search"
        category_id=category_id,
        city=(city or "").strip() or None,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        descending=(order == "desc"),
        offset=(page - 1) * page_size,
        limit=page_size,
    )

class EventNotReschedulableError(Exception):
    """Only a published event that has not started can be rescheduled."""


def reschedule_event(
    db: Session, user: User, event_id: int, start: datetime, end: datetime
) -> Event:
    """Owner or admin. Changes the times and records one notice per ticket holder, atomically."""
    event = event_repository.get_for_reschedule(db, event_id)
    if event is None or (user.role != UserRole.ADMIN and event.organizer_id != user.id):
        raise EventNotFoundError

    now = _now()
    if event.status != EventStatus.PUBLISHED or event.start_datetime <= now:
        raise EventNotReschedulableError
    if start <= now:
        raise EventStartInPastError
    if start == event.start_datetime and end == event.end_datetime:
        raise EventValidationError("The new times are the same as the current ones")

    # Ticket sales may not run past the end of the event.
    ids = ticket_type_repository.ids_for_event(db, event.id)
    for ticket_type in ticket_type_repository.lock_many(db, sorted(ids)):
        if ticket_type.sale_starts_at is not None and ticket_type.sale_starts_at >= end:
            db.rollback()
            raise EventValidationError("A ticket type would start selling after the event ends")
        if ticket_type.sale_ends_at is not None and ticket_type.sale_ends_at > end:
            ticket_type.sale_ends_at = end

    event.start_datetime = start
    event.end_datetime = end
    reminder_service.notify_rescheduled(db, event, now)
    db.commit()
    return event