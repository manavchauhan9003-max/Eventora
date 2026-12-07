import secrets

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.event import Event, EventStatus
from app.models.user import User, UserRole
from app.repositories import category_repository, event_repository
from app.schemas.event import EventCreate, EventUpdate
from app.services.event_status import DELETABLE_STATUSES, EDITABLE_STATUSES
from app.utils.slug import slugify

_SLUG_ATTEMPTS = 3


class EventNotFoundError(Exception):
    """Missing, or not visible to / not owned by the caller (deliberately the same)."""


class CategoryDoesNotExistError(Exception):
    """The category_id in the request body does not exist."""


class EventNotEditableError(Exception):
    """Only draft and rejected events can be edited."""


class EventNotDeletableError(Exception):
    """Only draft and rejected events can be deleted."""


class EventValidationError(Exception):
    """A rule that needs stored data failed (e.g. merged dates are inconsistent)."""


def _new_slug(title: str) -> str:
    base = slugify(title)[:200].strip("-") or "event"
    return f"{base}-{secrets.token_hex(4)}"


def _violated_constraint(exc: IntegrityError) -> str | None:
    return getattr(getattr(exc.orig, "diag", None), "constraint_name", None)


def _get_owned(db: Session, organizer: User, event_id: int) -> Event:
    """Object-level authorization: the caller must own this event."""
    event = event_repository.get_by_id(db, event_id)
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
    """Published: everyone. Otherwise only the owner or an admin. Else: 404."""
    event = event_repository.get_by_id(db, event_id)
    if event is None:
        raise EventNotFoundError
    if event.status == EventStatus.PUBLISHED:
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
    event_repository.delete(db, event)
    db.commit()