from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.event import Event, EventStatus
from app.models.ticket_type import TicketType
from app.models.user import User
from app.repositories import event_repository, ticket_type_repository
from app.schemas.ticket_type import TicketTypeCreate, TicketTypeUpdate
from app.services import event_service

_NAME_CONSTRAINT = "uq_ticket_types_event_name_lower"


class TicketTypeNotFoundError(Exception):
    """Missing, or belongs to another organizer (deliberately the same)."""


class EventNotOpenForTicketsError(Exception):
    """Ticket types can only be managed on published events that have not ended."""


class TicketTypeAlreadyExistsError(Exception):
    """This event already has a ticket type with that name."""


class TicketTypeValidationError(Exception):
    """A rule that needs stored data failed (e.g. sale window vs event dates)."""


class InventoryBelowSalesError(Exception):
    """quantity_total cannot go below what is already reserved plus sold."""


def _now() -> datetime:
    return datetime.now(UTC)


def _violated_constraint(exc: IntegrityError) -> str | None:
    return getattr(getattr(exc.orig, "diag", None), "constraint_name", None)


def _ensure_event_open(event: Event, now: datetime) -> None:
    if event.status != EventStatus.PUBLISHED or event.end_datetime <= now:
        raise EventNotOpenForTicketsError


def _check_sale_window(event: Event, starts: datetime | None, ends: datetime | None) -> None:
    if starts is not None and ends is not None and ends <= starts:
        raise TicketTypeValidationError("sale_ends_at must be after sale_starts_at")
    if ends is not None and ends > event.end_datetime:
        raise TicketTypeValidationError("Ticket sales must end before the event ends")
    if starts is not None and starts >= event.end_datetime:
        raise TicketTypeValidationError("Ticket sales must start before the event ends")


def on_sale(ticket_type: TicketType) -> bool:
    """Advisory flag for the UI. Booking re-checks everything under a lock."""
    now = _now()
    return ticket_type.event.end_datetime > now and ticket_type.is_on_sale(now)


def create_ticket_type(
    db: Session, organizer: User, event_id: int, data: TicketTypeCreate
) -> TicketType:
    # Lock the event row: a concurrent cancel/approve cannot slip in between check and insert.
    event = event_repository.get_by_id(db, event_id, for_update=True)
    if event is None or event.organizer_id != organizer.id:
        raise event_service.EventNotFoundError

    _ensure_event_open(event, _now())
    _check_sale_window(event, data.sale_starts_at, data.sale_ends_at)

    ticket_type = TicketType(event=event, **data.model_dump())
    try:
        ticket_type_repository.add(db, ticket_type)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if _violated_constraint(exc) == _NAME_CONSTRAINT:
            raise TicketTypeAlreadyExistsError from None
        raise
    return ticket_type


def update_ticket_type(
    db: Session, organizer: User, ticket_type_id: int, data: TicketTypeUpdate
) -> TicketType:
    # Lock the ticket type row: serializes this edit with any booking touching it.
    ticket_type = ticket_type_repository.get_by_id(db, ticket_type_id, for_update=True)
    if ticket_type is None or ticket_type.event.organizer_id != organizer.id:
        raise TicketTypeNotFoundError

    event = ticket_type.event
    _ensure_event_open(event, _now())

    changes = data.model_dump(exclude_unset=True)

    new_total = changes.get("quantity_total")
    if new_total is not None and new_total < ticket_type.quantity_reserved + ticket_type.quantity_sold:
        raise InventoryBelowSalesError

    # Validate the MERGED window before touching the object (nothing to roll back).
    _check_sale_window(
        event,
        changes.get("sale_starts_at", ticket_type.sale_starts_at),
        changes.get("sale_ends_at", ticket_type.sale_ends_at),
    )

    for name, value in changes.items():
        setattr(ticket_type, name, value)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if _violated_constraint(exc) == _NAME_CONSTRAINT:
            raise TicketTypeAlreadyExistsError from None
        raise
    return ticket_type


def list_public(db: Session, event_id: int, viewer: User | None) -> list[TicketType]:
    """Active ticket types of an event the viewer is allowed to see."""
    event = event_service.get_visible_event(db, event_id, viewer)
    return ticket_type_repository.list_by_event(db, event.id, only_active=True)


def list_for_organizer(db: Session, organizer: User, event_id: int) -> list[TicketType]:
    event = event_repository.get_by_id(db, event_id)
    if event is None or event.organizer_id != organizer.id:
        raise event_service.EventNotFoundError
    return ticket_type_repository.list_by_event(db, event.id, only_active=False)