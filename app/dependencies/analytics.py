"""Query parameters shared by the analytics routers."""
from datetime import date
from typing import Annotated

from fastapi import Depends, HTTPException, Query, status

from app.schemas.common import MAX_DB_INT
from app.schemas.event import TimezoneName
from app.services.analytics_service import (
    AnalyticsEventNotFoundError,
    AnalyticsRangeError,
    Period,
)

_Day = Annotated[date | None, Query(ge=date(2000, 1, 1), le=date(2100, 12, 31))]


def get_period(
    date_from: _Day = None,
    date_to: _Day = None,
    timezone: Annotated[TimezoneName, Query()] = "Asia/Kolkata",
) -> Period:
    try:
        return Period(date_from, date_to, timezone)
    except AnalyticsRangeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


PeriodParams = Annotated[Period, Depends(get_period)]
EventFilter = Annotated[int | None, Query(gt=0, le=MAX_DB_INT)]
PageNumber = Annotated[int, Query(ge=1, le=100_000)]
PageSize = Annotated[int, Query(ge=1, le=100)]

def run_report(function, *args):
    """Turn the service's errors into HTTP responses."""
    try:
        return function(*args)
    except AnalyticsEventNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Event not found") from None
    except AnalyticsRangeError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None