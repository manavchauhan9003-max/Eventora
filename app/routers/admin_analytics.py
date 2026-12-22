"""Platform-wide figures: counts and totals only, administrators only."""
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.database.session import DbSession
from app.dependencies.analytics import PageNumber, PageSize, PeriodParams, run_report
from app.dependencies.auth import AdminUser
from app.schemas.analytics import (
    AdminEventReport,
    AdminOverview,
    AdminRevenueReport,
    AdminUserReport,
    BookingReport,
)
from app.services import analytics_service

router = APIRouter(prefix="/admin/analytics", tags=["Admin analytics"])

GroupBy = Literal["day", "month"]


@router.get("/overview", response_model=AdminOverview)
def overview(admin: AdminUser, db: DbSession, period: PeriodParams):
    return analytics_service.admin_overview(db, period)


@router.get("/users", response_model=AdminUserReport)
def users(admin: AdminUser, db: DbSession, period: PeriodParams, group_by: GroupBy = "day"):
    return run_report(analytics_service.admin_users, db, period, group_by)


@router.get("/events", response_model=AdminEventReport)
def events(admin: AdminUser, db: DbSession, page: PageNumber = 1, page_size: PageSize = 20):
    return analytics_service.admin_events(db, page, page_size)


@router.get("/revenue", response_model=AdminRevenueReport)
def revenue(
    admin: AdminUser,
    db: DbSession,
    period: PeriodParams,
    group_by: GroupBy = "day",
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
):
    return run_report(analytics_service.admin_revenue, db, period, group_by, limit)


@router.get("/bookings", response_model=BookingReport)
def bookings(admin: AdminUser, db: DbSession, period: PeriodParams, group_by: GroupBy = "day"):
    return run_report(analytics_service.bookings, db, None, None, period, group_by)