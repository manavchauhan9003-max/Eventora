from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response, status, BackgroundTasks

from app.database.session import DbSession
from app.schemas.common import PathId
from app.dependencies.auth import OptionalUser, OrganizerOrAdminUser, OrganizerUser
from app.models.event import EventStatus
from app.schemas.common import Page, PathId,MAX_DB_INT
from app.schemas.event import (
    EventCreate,
    EventRead,
    EventReschedule,
    EventUpdate,
    PublicEventRead,
)
from app.services import event_service, refund_service
from app.services.event_status import InvalidTransitionError
from pydantic import AwareDatetime


router = APIRouter(prefix="/events", tags=["Events"])


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")


def _bad_category() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Category does not exist"
    )


@router.post("", response_model=EventRead, status_code=status.HTTP_201_CREATED)
def create_event(payload: EventCreate, organizer: OrganizerUser, db: DbSession):
    """Create a DRAFT event owned by the calling organizer."""
    try:
        event = event_service.create_event(db, organizer, payload)
    except event_service.CategoryDoesNotExistError:
        raise _bad_category()
    return EventRead.model_validate(event)

@router.get("", response_model=Page[PublicEventRead])
def list_events(
    db: DbSession,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    category_id: Annotated[int | None, Query(gt=0,le=MAX_DB_INT)] = None,
    city: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    date_from: Annotated[AwareDatetime | None, Query()] = None,
    date_to: Annotated[AwareDatetime | None, Query()] = None,
    sort_by: Literal["start_datetime", "created_at"] = "start_datetime",
    order: Literal["asc", "desc"] = "asc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Public catalogue: published, upcoming events. No login needed."""
    try:
        events, total = event_service.list_public_events(
            db, q=q, category_id=category_id, city=city, date_from=date_from,
            date_to=date_to, sort_by=sort_by, order=order, page=page, page_size=page_size,
        )
    except event_service.EventValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
        
    return Page[PublicEventRead](
    items=[PublicEventRead.model_validate(e) for e in events],
    total=total,
    page=page,
    page_size=page_size,
    )

# IMPORTANT: static path declared BEFORE "/{event_id}", or "my-events" is read as an ID.
@router.get("/my-events", response_model=Page[EventRead])
def list_my_events(
    organizer: OrganizerUser,
    db: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status_filter: Annotated[EventStatus | None, Query(alias="status")] = None,
):
    """The organizer's own events (any status), newest first."""
    events, total = event_service.list_my_events(db, organizer, status_filter, page, page_size)
    return Page[EventRead](
        items=[EventRead.model_validate(e) for e in events],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{event_id}", response_model=EventRead)
def get_event(event_id: PathId, viewer: OptionalUser, db: DbSession):
    """Published events are public. Drafts etc. are visible only to the owner and admins."""
    try:
        event = event_service.get_visible_event(db, event_id, viewer)
    except event_service.EventNotFoundError:
        raise _not_found()
    return EventRead.model_validate(event)


@router.patch("/{event_id}", response_model=EventRead)
def update_event(event_id: PathId, payload: EventUpdate, organizer: OrganizerUser, db: DbSession):
    """Edit your own draft or rejected event."""
    try:
        event = event_service.update_event(db, organizer, event_id, payload)
    except event_service.EventNotFoundError:
        raise _not_found()
    except event_service.EventNotEditableError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only draft or rejected events can be edited",
        )
    except event_service.CategoryDoesNotExistError:
        raise _bad_category()
    except event_service.EventValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))
    return EventRead.model_validate(event)


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_event(event_id: PathId, organizer: OrganizerUser, db: DbSession) -> Response:
    """Delete your own draft or rejected event."""
    try:
        event_service.delete_event(db, organizer, event_id)
    except event_service.EventNotFoundError:
        raise _not_found()
    except event_service.EventNotDeletableError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only draft or rejected events can be deleted",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{event_id}/submit", response_model=EventRead)
def submit_event(event_id: PathId, organizer: OrganizerUser, db: DbSession):
    """Send your draft (or rejected) event to the admins for approval."""
    try:
        event = event_service.submit_event(db, organizer, event_id)
    except event_service.EventNotFoundError:
        raise _not_found()
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except event_service.EventStartInPastError:
        raise HTTPException(status_code=422, detail="Event start must be in the future")
    return EventRead.model_validate(event)


@router.post("/{event_id}/cancel", response_model=EventRead)
def cancel_event(event_id: PathId, user: OrganizerOrAdminUser, db: DbSession,background_tasks: BackgroundTasks):
    """Cancel an event: the owning organizer, or any admin."""
    try:
        event = event_service.cancel_event(db, user, event_id)
    except event_service.EventNotFoundError:
        raise _not_found()
    except InvalidTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    background_tasks.add_task(refund_service.process_pending_refunds_task)
    return EventRead.model_validate(event)

@router.post("/{event_id}/reschedule", response_model=EventRead)
def reschedule_event(
    event_id: PathId, payload: EventReschedule, user: OrganizerOrAdminUser, db: DbSession
):
    """Change the times of a published event and notify ticket holders."""
    try:
        event = event_service.reschedule_event(
            db, user, event_id, payload.start_datetime, payload.end_datetime
        )
    except event_service.EventNotFoundError:
        raise _not_found()
    except event_service.EventNotReschedulableError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only a published event that has not started can be rescheduled",
        )
    except event_service.EventStartInPastError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The new start time must be in the future",
        )
    except event_service.EventValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))
    return EventRead.model_validate(event)