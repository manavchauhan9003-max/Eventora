from fastapi import APIRouter, HTTPException, status

from app.database.session import DbSession
from app.schemas.common import PathId
from app.dependencies.auth import OptionalUser, OrganizerUser
from app.models.ticket_type import TicketType
from app.schemas.ticket_type import (
    OrganizerTicketTypeRead,
    PublicTicketTypeRead,
    TicketTypeCreate,
    TicketTypeUpdate,
)
from app.services import event_service, ticket_type_service

router = APIRouter(tags=["Ticket types"])


def _event_not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")


def _present(model: type[PublicTicketTypeRead], ticket_type: TicketType):
    view = model.model_validate(ticket_type)
    return view.model_copy(update={"on_sale": ticket_type_service.on_sale(ticket_type)})


@router.post(
    "/events/{event_id}/ticket-types",
    response_model=OrganizerTicketTypeRead,
    status_code=status.HTTP_201_CREATED,
)
def create_ticket_type(
    event_id: PathId, payload: TicketTypeCreate, organizer: OrganizerUser, db: DbSession
):
    """Add a ticket type to your own published event."""
    try:
        ticket_type = ticket_type_service.create_ticket_type(db, organizer, event_id, payload)
    except event_service.EventNotFoundError:
        raise _event_not_found()
    except ticket_type_service.EventNotOpenForTicketsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ticket types can only be added to published events that have not ended",
        )
    except ticket_type_service.TicketTypeAlreadyExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This event already has a ticket type with that name",
        )
    except ticket_type_service.TicketTypeValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return _present(OrganizerTicketTypeRead, ticket_type)


@router.get("/events/{event_id}/ticket-types", response_model=list[PublicTicketTypeRead])
def list_ticket_types(event_id: PathId, viewer: OptionalUser, db: DbSession):
    """Active ticket types with availability. Visible whenever the event itself is visible."""
    try:
        ticket_types = ticket_type_service.list_public(db, event_id, viewer)
    except event_service.EventNotFoundError:
        raise _event_not_found()
    return [_present(PublicTicketTypeRead, t) for t in ticket_types]


@router.get(
    "/events/{event_id}/ticket-types/manage", response_model=list[OrganizerTicketTypeRead]
)
def manage_ticket_types(event_id: PathId, organizer: OrganizerUser, db: DbSession):
    """Your own event's ticket types, including inactive ones and inventory counters."""
    try:
        ticket_types = ticket_type_service.list_for_organizer(db, organizer, event_id)
    except event_service.EventNotFoundError:
        raise _event_not_found()
    return [_present(OrganizerTicketTypeRead, t) for t in ticket_types]


@router.patch("/ticket-types/{ticket_type_id}", response_model=OrganizerTicketTypeRead)
def update_ticket_type(
    ticket_type_id: PathId, payload: TicketTypeUpdate, organizer: OrganizerUser, db: DbSession
):
    """Edit one of your ticket types (price changes apply to future bookings only)."""
    try:
        ticket_type = ticket_type_service.update_ticket_type(db, organizer, ticket_type_id, payload)
    except ticket_type_service.TicketTypeNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket type not found")
    except ticket_type_service.EventNotOpenForTicketsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ticket types can only be edited while the event is published and not ended",
        )
    except ticket_type_service.InventoryBelowSalesError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="quantity_total cannot be lower than tickets already reserved or sold",
        )
    except ticket_type_service.TicketTypeAlreadyExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This event already has a ticket type with that name",
        )
    except ticket_type_service.TicketTypeValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return _present(OrganizerTicketTypeRead, ticket_type)