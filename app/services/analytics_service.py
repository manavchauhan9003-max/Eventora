"""Turns query results into the figures each metric definition promises."""
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session
from app.models.event import EventStatus
from app.models.user import UserRole
from app.repositories import analytics_repository as repo
from app.repositories import event_repository

MAX_DAILY_SPAN = 366
MAX_MONTHLY_SPAN = 3660


class AnalyticsRangeError(Exception):
    pass


class AnalyticsEventNotFoundError(Exception):
    """Unknown event, or someone else's: deliberately the same answer."""


@dataclass(frozen=True)
class Period:
    """Calendar dates (both inclusive) as seen in `timezone`."""

    date_from: date | None
    date_to: date | None
    timezone: str

    def __post_init__(self) -> None:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise AnalyticsRangeError("date_from must not be after date_to")

    def _midnight(self, day: date) -> datetime:
        return datetime.combine(day, time.min, ZoneInfo(self.timezone)).astimezone(UTC)

    @property
    def bounds(self) -> tuple[datetime | None, datetime | None]:
        start = self._midnight(self.date_from) if self.date_from else None
        end = self._midnight(self.date_to + timedelta(days=1)) if self.date_to else None
        return start, end

    def for_trend(self, unit: str) -> "Period":
        """A trend is always bounded: by default the last 30 days, or about 12 months."""
        today = datetime.now(ZoneInfo(self.timezone)).date()
        date_to = self.date_to or max(today, self.date_from or today)
        default = timedelta(days=29 if unit == "day" else 364)
        date_from = self.date_from or date_to - default
        limit = MAX_DAILY_SPAN if unit == "day" else MAX_MONTHLY_SPAN
        if (date_to - date_from).days >= limit:
            raise AnalyticsRangeError(f"At most {limit} days can be grouped by {unit}")
        return Period(date_from, date_to, self.timezone)


def _buckets(period: Period, unit: str) -> list[date]:
    """Every day or month in the range, so quiet periods show as zero instead of vanishing."""
    current = period.date_from if unit == "day" else period.date_from.replace(day=1)
    result = []
    while current <= period.date_to:
        result.append(current)
        if unit == "day":
            current += timedelta(days=1)
        else:
            current = (current + timedelta(days=32)).replace(day=1)
    return result


def _percent(part: int, whole: int) -> float | None:
    return round(part * 100 / whole, 2) if whole else None


def _money(gross, refunded) -> dict:
    gross, refunded = int(gross), int(refunded)
    return {"gross_paise": gross, "refunded_paise": refunded, "net_paise": gross - refunded}


def _check_event(db: Session, organizer_id: int | None, event_id: int | None) -> None:
    if event_id is None:
        return
    event = event_repository.get_by_id(db, event_id)
    if event is None or (organizer_id is not None and event.organizer_id != organizer_id):
        raise AnalyticsEventNotFoundError


def overview(db: Session, organizer_id: int | None, event_id: int | None, period: Period) -> dict:
    _check_event(db, organizer_id, event_id)
    start, end = period.bounds
    total_events, published = repo.event_counts(db, organizer_id, event_id)
    bookings = repo.booking_counts(db, organizer_id, event_id, start, end)
    return {
        "total_events": total_events,
        "published_events": published,
        "total_bookings": bookings.total,
        "confirmed_bookings": bookings.confirmed,
        "tickets_sold": repo.tickets_sold(db, organizer_id, event_id, start, end),
        "revenue": _money(*repo.money_totals(db, organizer_id, event_id, start, end)),
        "pending_refunds_paise": repo.pending_refunds(db, organizer_id, event_id),
    }


def revenue(db: Session, organizer_id, event_id, period: Period, group_by: str, limit: int) -> dict:
    _check_event(db, organizer_id, event_id)
    period = period.for_trend(group_by)
    start, end = period.bounds
    found = {
        row[0].date(): (row[1], row[2])
        for row in repo.money_trend(
            db, organizer_id, event_id, start, end, group_by, period.timezone
        )
    }
    return {
        "date_from": period.date_from,
        "date_to": period.date_to,
        "totals": _money(*repo.money_totals(db, organizer_id, event_id, start, end)),
        "trend": [
            {"period": day, **_money(*found.get(day, (0, 0)))} for day in _buckets(period, group_by)
        ],
        "by_event": [
            {"event_id": i, "title": title, **_money(g, r)}
            for i, title, g, r in repo.money_by_event(db, organizer_id, event_id, start, end, limit)
        ],
        "by_ticket_type": [
            {"ticket_type_id": i, "name": name, "event_id": e, **_money(g, r)}
            for i, name, e, g, r in repo.money_by_ticket_type(
                db, organizer_id, event_id, start, end, limit
            )
        ],
    }


def bookings(db: Session, organizer_id, event_id, period: Period, group_by: str) -> dict:
    _check_event(db, organizer_id, event_id)
    period = period.for_trend(group_by)
    start, end = period.bounds
    counts = repo.booking_counts(db, organizer_id, event_id, start, end)
    found = {
        row[0].date(): row[1:]
        for row in repo.booking_trend(
            db, organizer_id, event_id, start, end, group_by, period.timezone
        )
    }
    names = ("created", "confirmed", "cancelled", "expired")
    return {
        "date_from": period.date_from,
        "date_to": period.date_to,
        "total": counts.total,
        "pending": counts.pending,
        "confirmed": counts.confirmed,
        "cancelled": counts.cancelled,
        "expired": counts.expired,
        "conversion_percent": _percent(counts.ever_confirmed, counts.total - counts.pending),
        "trend": [
            {"period": day, **dict(zip(names, found.get(day, (0, 0, 0, 0))))}
            for day in _buckets(period, group_by)
        ],
    }


def events(db: Session, organizer_id, page: int, page_size: int) -> dict:
    rows, total = repo.event_page(db, organizer_id, None, (page - 1) * page_size, page_size)
    ids = [row.id for row in rows]
    inventory = repo.inventory_by_event(db, ids)
    checkins = repo.checkins_by_event(db, ids)
    net = repo.net_by_event(db, ids)
    items = [
        {
            "event_id": row.id,
            "title": row.title,
            "status": row.status,
            "start_datetime": row.start_datetime,
            "tickets_sold": inventory.get(row.id, (0, 0))[0],
            "tickets_available": inventory.get(row.id, (0, 0))[1],
            "checked_in": checkins.get(row.id, (0, 0))[1],
            "net_revenue_paise": net.get(row.id, 0),
        }
        for row in rows
    ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def ticket_sales(db: Session, organizer_id, event_id, page: int, page_size: int) -> dict:
    _check_event(db, organizer_id, event_id)
    rows, total = repo.ticket_type_page(
        db, organizer_id, event_id, (page - 1) * page_size, page_size
    )
    items = [
        {
            "ticket_type_id": t.id,
            "name": t.name,
            "event_id": t.event_id,
            "event_title": title,
            "quantity_total": t.quantity_total,
            "sold": t.quantity_sold,
            "reserved": t.quantity_reserved,
            "available": t.quantity_available,
        }
        for t, title in rows
    ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def _checkin_figures(issued: int, checked_in: int) -> dict:
    return {
        "issued": issued,
        "checked_in": checked_in,
        "not_checked_in": issued - checked_in,
        "check_in_percent": _percent(checked_in, issued),
    }


def check_ins(db: Session, organizer_id, event_id, page: int, page_size: int) -> dict:
    _check_event(db, organizer_id, event_id)
    rows, total = repo.event_page(db, organizer_id, event_id, (page - 1) * page_size, page_size)
    found = repo.checkins_by_event(db, [row.id for row in rows])
    return {
        "totals": _checkin_figures(*repo.checkin_totals(db, organizer_id, event_id)),
        "items": [
            {"event_id": r.id, "title": r.title, **_checkin_figures(*found.get(r.id, (0, 0)))}
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }

# ------------------------------------------------------------ platform-wide (admin only)
def _user_counts(db: Session) -> dict:
    found = {role: (total, active) for role, total, active in repo.users_by_role(db)}
    total = sum(t for t, _ in found.values())
    active = sum(a for _, a in found.values())
    return {
        "total": total,
        "active": active,
        "inactive": total - active,
        "by_role": {role.value: found.get(role, (0, 0))[0] for role in UserRole},
    }


def _events_by_status(db: Session) -> dict:
    found = dict(repo.events_by_status(db))
    return {status.value: found.get(status, 0) for status in EventStatus}


def _volume(row: tuple[int, int]) -> dict:
    return {"count": row[0], "amount_paise": row[1]}


def admin_overview(db: Session, period: Period) -> dict:
    start, end = period.bounds
    bookings_ = repo.booking_counts(db, None, None, start, end)
    return {
        "users": _user_counts(db),
        "events_by_status": _events_by_status(db),
        "total_bookings": bookings_.total,
        "confirmed_bookings": bookings_.confirmed,
        "cancelled_bookings": bookings_.cancelled,
        "tickets_sold": repo.tickets_sold(db, None, None, start, end),
        "payments": _volume(repo.payment_volume(db, start, end)),
        "refunds": _volume(repo.refund_volume(db, start, end)),
        "revenue": _money(*repo.money_totals(db, None, None, start, end)),
        "check_ins": _checkin_figures(*repo.checkin_totals(db, None, None)),
    }


def admin_users(db: Session, period: Period, group_by: str) -> dict:
    period = period.for_trend(group_by)
    start, end = period.bounds
    found = {
        row[0].date(): row[1]
        for row in repo.registration_trend(db, start, end, group_by, period.timezone)
    }
    return {
        **_user_counts(db),
        "date_from": period.date_from,
        "date_to": period.date_to,
        "registrations": [
            {"period": day, "count": found.get(day, 0)} for day in _buckets(period, group_by)
        ],
    }


def admin_events(db: Session, page: int, page_size: int) -> dict:
    return {**events(db, None, page, page_size), "by_status": _events_by_status(db)}


def admin_revenue(db: Session, period: Period, group_by: str, limit: int) -> dict:
    report = revenue(db, None, None, period, group_by, limit)
    start, end = Period(report["date_from"], report["date_to"], period.timezone).bounds
    return {
        **report,
        "payments": _volume(repo.payment_volume(db, start, end)),
        "refunds": _volume(repo.refund_volume(db, start, end)),
    }