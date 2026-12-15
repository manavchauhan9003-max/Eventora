from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database.session import DbSession
from app.schemas.common import PathId
from app.dependencies.auth import AdminUser, require_role
from app.models.event import EventStatus
from app.models.user import UserRole
from app.schemas.common import Page,PathId
from app.schemas.event import AdminEventRead, RejectRequest
from app.services import event_service
from app.services.event_status import InvalidTransitionError

# Router-level guard: every route here is admin-only, including future ones.
router = APIRouter(
    prefix="/admin/events",
    tags=["Admin: events"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")


def _conflict(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


def _page(events, total: int, page: int, page_size: int) -> Page[AdminEventRead]:
    return Page[AdminEventRead](
        items=[AdminEventRead.model_validate(e) for e in events],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("", response_model=Page[AdminEventRead])
def list_all_events(
    db: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status_filter: Annotated[EventStatus | None, Query(alias="status")] = None,
):
    """Every event, any status, newest first."""
    events, total = event_service.list_for_admin(db, status_filter, page, page_size)
    return _page(events, total, page, page_size)


@router.get("/pending", response_model=Page[AdminEventRead])
def list_pending_events(
    db: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Review queue: events awaiting approval, oldest submission first."""
    events, total = event_service.list_pending(db, page, page_size)
    return _page(events, total, page, page_size)


@router.post("/{event_id}/approve", response_model=AdminEventRead)
def approve_event(event_id: PathId, admin: AdminUser, db: DbSession):
    try:
        event = event_service.approve_event(db, admin, event_id)
    except event_service.EventNotFoundError:
        raise _not_found()
    except InvalidTransitionError as exc:
        raise _conflict(exc)
    except event_service.EventStartInPastError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Event has already started; reject it instead",
        )
    return AdminEventRead.model_validate(event)


@router.post("/{event_id}/reject", response_model=AdminEventRead)
def reject_event(event_id: PathId, payload: RejectRequest, admin: AdminUser, db: DbSession):
    try:
        event = event_service.reject_event(db, admin, event_id, payload.reason)
    except event_service.EventNotFoundError:
        raise _not_found()
    except InvalidTransitionError as exc:
        raise _conflict(exc)
    return AdminEventRead.model_validate(event)