from datetime import date, datetime

from pydantic import BaseModel

from app.models.event import EventStatus


class Money(BaseModel):
    gross_paise: int
    refunded_paise: int
    net_paise: int


class Overview(BaseModel):
    total_events: int
    published_events: int
    total_bookings: int
    confirmed_bookings: int
    tickets_sold: int
    revenue: Money
    pending_refunds_paise: int


class MoneyPoint(Money):
    period: date


class EventMoney(Money):
    event_id: int
    title: str


class TicketTypeMoney(Money):
    ticket_type_id: int
    name: str
    event_id: int


class RevenueReport(BaseModel):
    date_from: date
    date_to: date
    totals: Money
    trend: list[MoneyPoint]
    by_event: list[EventMoney]
    by_ticket_type: list[TicketTypeMoney]


class BookingPoint(BaseModel):
    period: date
    created: int
    confirmed: int
    cancelled: int
    expired: int


class BookingReport(BaseModel):
    date_from: date
    date_to: date
    total: int
    pending: int
    confirmed: int
    cancelled: int
    expired: int
    conversion_percent: float | None
    trend: list[BookingPoint]


class EventPerformance(BaseModel):
    event_id: int
    title: str
    status: EventStatus
    start_datetime: datetime
    tickets_sold: int
    tickets_available: int
    checked_in: int
    net_revenue_paise: int


class TicketSales(BaseModel):
    ticket_type_id: int
    name: str
    event_id: int
    event_title: str
    quantity_total: int
    sold: int
    reserved: int
    available: int


class CheckInFigures(BaseModel):
    issued: int
    checked_in: int
    not_checked_in: int
    check_in_percent: float | None


class EventCheckIns(CheckInFigures):
    event_id: int
    title: str


class CheckInReport(BaseModel):
    totals: CheckInFigures
    items: list[EventCheckIns]
    total: int
    page: int
    page_size: int

class Volume(BaseModel):
    count: int
    amount_paise: int


class UserCounts(BaseModel):
    total: int
    active: int
    inactive: int
    by_role: dict[str, int]


class CountPoint(BaseModel):
    period: date
    count: int


class AdminOverview(BaseModel):
    users: UserCounts
    events_by_status: dict[str, int]
    total_bookings: int
    confirmed_bookings: int
    cancelled_bookings: int
    tickets_sold: int
    payments: Volume
    refunds: Volume
    revenue: Money
    check_ins: CheckInFigures


class AdminUserReport(UserCounts):
    date_from: date
    date_to: date
    registrations: list[CountPoint]


class AdminEventReport(BaseModel):
    by_status: dict[str, int]
    items: list[EventPerformance]
    total: int
    page: int
    page_size: int


class AdminRevenueReport(RevenueReport):
    payments: Volume
    refunds: Volume