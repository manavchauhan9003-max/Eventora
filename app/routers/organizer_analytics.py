"""Every figure here is limited to the calling organizer's own events."""
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status

from app.database.session import DbSession
from app.dependencies.analytics import EventFilter, PageNumber, PageSize, PeriodParams
from app.dependencies.auth import OrganizerUser
from app.schemas.analytics import (
    BookingReport,
    CheckInReport,
    EventPerformance,
    Overview,
    RevenueReport,
    TicketSales,
)
from app.schemas.common import Page
from app.services import analytics_service

router = APIRouter(prefix="/organizer/analytics", tags=["Organizer analytics"])

GroupBy = Literal["day", "month"]


def _call(function, *args):
    try:
        return function(*args)
    except analytics_service.AnalyticsEventNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found") from None
    except analytics_service.AnalyticsRangeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


@router.get("/overview", response_model=Overview)
def overview(user: OrganizerUser, db: DbSession, period: PeriodParams, event_id: EventFilter = None):
    return _call(analytics_service.overview, db, user.id, event_id, period)


@router.get("/revenue", response_model=RevenueReport)
def revenue(
    user: OrganizerUser,
    db: DbSession,
    period: PeriodParams,
    event_id: EventFilter = None,
    group_by: GroupBy = "day",
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
):
    return _call(analytics_service.revenue, db, user.id, event_id, period, group_by, limit)


@router.get("/bookings", response_model=BookingReport)
def bookings(
    user: OrganizerUser,
    db: DbSession,
    period: PeriodParams,
    event_id: EventFilter = None,
    group_by: GroupBy = "day",
):
    return _call(analytics_service.bookings, db, user.id, event_id, period, group_by)


@router.get("/events", response_model=Page[EventPerformance])
def events(user: OrganizerUser, db: DbSession, page: PageNumber = 1, page_size: PageSize = 20):
    return analytics_service.events(db, user.id, page, page_size)


@router.get("/ticket-sales", response_model=Page[TicketSales])
def ticket_sales(
    user: OrganizerUser,
    db: DbSession,
    event_id: EventFilter = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
):
    return _call(analytics_service.ticket_sales, db, user.id, event_id, page, page_size)


@router.get("/check-ins", response_model=CheckInReport)
def check_ins(
    user: OrganizerUser,
    db: DbSession,
    event_id: EventFilter = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
):
    return _call(analytics_service.check_ins, db, user.id, event_id, page, page_size)