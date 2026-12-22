"""SQL aggregations. PostgreSQL does the counting; Python never loads rows to add them up.

organizer_id=None means the whole platform (used by the admin analytics)."""
from datetime import datetime

from sqlalchemy import and_, case, exists, func, literal, select, union_all
from sqlalchemy.orm import Session, aliased

from app.models.booking import Booking, BookingItem, BookingStatus
from app.models.event import Event, EventStatus
from app.models.payment import Payment, PaymentStatus, Refund, RefundReason, RefundStatus
from app.models.ticket import Ticket, TicketStatus
from app.models.ticket_type import TicketType
from app.models.user import User


def _scope(organizer_id: int | None, event_id: int | None) -> list:
    conditions = []
    if organizer_id is not None:
        conditions.append(Event.organizer_id == organizer_id)
    if event_id is not None:
        conditions.append(Event.id == event_id)
    return conditions


def _within(column, start: datetime | None, end: datetime | None) -> list:
    """Half-open range [start, end): no instant is counted twice or missed."""
    conditions = []
    if start is not None:
        conditions.append(column >= start)
    if end is not None:
        conditions.append(column < end)
    return conditions


def _count_if(condition):
    return func.count().filter(condition)


def _sum(column):
    return func.coalesce(func.sum(column), 0)


# ------------------------------------------------------------ money
def _revenue_payment() -> list:
    """Money that bought something. A late or duplicate payment is never revenue."""
    late = aliased(Refund)
    return [
        Payment.status.in_([PaymentStatus.CAPTURED, PaymentStatus.REFUNDED]),
        Booking.confirmed_at.is_not(None),
        ~exists().where(late.payment_id == Payment.id, late.reason == RefundReason.LATE_PAYMENT),
    ]


def _movements(organizer_id: int | None, event_id: int | None):
    """One row per money movement: a payment comes in, or a processed refund goes out."""
    paid = (
        select(
            Booking.id.label("booking_id"),
            Event.id.label("event_id"),
            Payment.captured_at.label("at"),
            Payment.amount_paise.label("gross"),
            literal(0).label("refunded"),
        )
        .join(Booking, Booking.id == Payment.booking_id)
        .join(Event, Event.id == Booking.event_id)
        .where(*_revenue_payment(), *_scope(organizer_id, event_id))
    )
    returned = (
        select(
            Booking.id, Event.id, Refund.processed_at, literal(0), Refund.amount_paise
        )
        .join(Payment, Payment.id == Refund.payment_id)
        .join(Booking, Booking.id == Payment.booking_id)
        .join(Event, Event.id == Booking.event_id)
        .where(
            Refund.status == RefundStatus.PROCESSED,
            *_revenue_payment(),
            *_scope(organizer_id, event_id),
        )
    )
    return union_all(paid, returned).subquery("movements")


def money_totals(db: Session, organizer_id, event_id, start, end) -> tuple[int, int]:
    m = _movements(organizer_id, event_id)
    row = db.execute(
        select(_sum(m.c.gross), _sum(m.c.refunded)).where(*_within(m.c.at, start, end))
    ).one()
    return int(row[0]), int(row[1])


def money_trend(db: Session, organizer_id, event_id, start, end, unit: str, timezone: str):
    m = _movements(organizer_id, event_id)
    bucket = func.date_trunc(unit, func.timezone(timezone, m.c.at)).label("bucket")
    return db.execute(
        select(bucket, _sum(m.c.gross), _sum(m.c.refunded))
        .where(*_within(m.c.at, start, end))
        .group_by("bucket")
    ).all()


def money_by_event(db: Session, organizer_id, event_id, start, end, limit: int):
    m = _movements(organizer_id, event_id)
    net = _sum(m.c.gross) - _sum(m.c.refunded)
    return db.execute(
        select(Event.id, Event.title, _sum(m.c.gross), _sum(m.c.refunded))
        .join(m, m.c.event_id == Event.id)
        .where(*_within(m.c.at, start, end))
        .group_by(Event.id)
        .order_by(net.desc(), Event.id)
        .limit(limit)
    ).all()


def money_by_ticket_type(db: Session, organizer_id, event_id, start, end, limit: int):
    """Refunds are always full and a payment equals its booking total, so lines split exactly."""
    m = _movements(organizer_id, event_id)
    gross = _sum(case((m.c.gross > 0, BookingItem.line_total_paise), else_=0))
    refunded = _sum(case((m.c.refunded > 0, BookingItem.line_total_paise), else_=0))
    return db.execute(
        select(TicketType.id, TicketType.name, TicketType.event_id, gross, refunded)
        .join(BookingItem, BookingItem.ticket_type_id == TicketType.id)
        .join(m, m.c.booking_id == BookingItem.booking_id)
        .where(*_within(m.c.at, start, end))
        .group_by(TicketType.id)
        .order_by((gross - refunded).desc(), TicketType.id)
        .limit(limit)
    ).all()


def pending_refunds(db: Session, organizer_id, event_id) -> int:
    """Money still owed back now (not limited by date). Late payments are excluded."""
    total = db.scalar(
        select(_sum(Refund.amount_paise))
        .join(Payment, Payment.id == Refund.payment_id)
        .join(Booking, Booking.id == Payment.booking_id)
        .join(Event, Event.id == Booking.event_id)
        .where(
            Refund.status == RefundStatus.PENDING,
            *_revenue_payment(),
            *_scope(organizer_id, event_id),
        )
    )
    return int(total)


# ------------------------------------------------------------ events, bookings, tickets
def event_counts(db: Session, organizer_id, event_id):
    return db.execute(
        select(func.count(), _count_if(Event.status == EventStatus.PUBLISHED))
        .select_from(Event)
        .where(*_scope(organizer_id, event_id))
    ).one()


def booking_counts(db: Session, organizer_id, event_id, start, end):
    """Bookings CREATED in the range, by their status today."""
    return db.execute(
        select(
            func.count().label("total"),
            _count_if(Booking.status == BookingStatus.PENDING).label("pending"),
            _count_if(Booking.status == BookingStatus.CONFIRMED).label("confirmed"),
            _count_if(Booking.status == BookingStatus.CANCELLED).label("cancelled"),
            _count_if(Booking.status == BookingStatus.EXPIRED).label("expired"),
            _count_if(Booking.confirmed_at.is_not(None)).label("ever_confirmed"),
        )
        .select_from(Booking)
        .join(Event, Event.id == Booking.event_id)
        .where(*_within(Booking.created_at, start, end), *_scope(organizer_id, event_id))
    ).one()


def booking_trend(db: Session, organizer_id, event_id, start, end, unit: str, timezone: str):
    bucket = func.date_trunc(unit, func.timezone(timezone, Booking.created_at)).label("bucket")
    return db.execute(
        select(
            bucket,
            func.count(),
            _count_if(Booking.status == BookingStatus.CONFIRMED),
            _count_if(Booking.status == BookingStatus.CANCELLED),
            _count_if(Booking.status == BookingStatus.EXPIRED),
        )
        .join(Event, Event.id == Booking.event_id)
        .where(*_within(Booking.created_at, start, end), *_scope(organizer_id, event_id))
        .group_by("bucket")
    ).all()


def tickets_sold(db: Session, organizer_id, event_id, start, end) -> int:
    """Tickets on bookings that are confirmed today and were confirmed in the range."""
    total = db.scalar(
        select(_sum(BookingItem.quantity))
        .join(Booking, Booking.id == BookingItem.booking_id)
        .join(Event, Event.id == Booking.event_id)
        .where(
            Booking.status == BookingStatus.CONFIRMED,
            *_within(Booking.confirmed_at, start, end),
            *_scope(organizer_id, event_id),
        )
    )
    return int(total)


def event_page(db: Session, organizer_id, event_id, offset: int, limit: int):
    conditions = _scope(organizer_id, event_id)
    total = db.scalar(select(func.count()).select_from(Event).where(*conditions))
    rows = db.execute(
        select(Event.id, Event.title, Event.status, Event.start_datetime)
        .where(*conditions)
        .order_by(Event.start_datetime.desc(), Event.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return rows, total


def inventory_by_event(db: Session, event_ids: list[int]) -> dict:
    rows = db.execute(
        select(
            TicketType.event_id,
            _sum(TicketType.quantity_sold),
            _sum(TicketType.quantity_total - TicketType.quantity_sold - TicketType.quantity_reserved),
        )
        .where(TicketType.event_id.in_(event_ids))
        .group_by(TicketType.event_id)
    ).all()
    return {row[0]: (int(row[1]), int(row[2])) for row in rows}


def _checkin_columns():
    return (
        _count_if(Ticket.status != TicketStatus.CANCELLED),
        _count_if(Ticket.status == TicketStatus.CHECKED_IN),
    )


def checkin_totals(db: Session, organizer_id, event_id):
    return db.execute(
        select(*_checkin_columns())
        .select_from(Ticket)
        .join(Event, Event.id == Ticket.event_id)
        .where(*_scope(organizer_id, event_id))
    ).one()


def checkins_by_event(db: Session, event_ids: list[int]) -> dict:
    rows = db.execute(
        select(Ticket.event_id, *_checkin_columns())
        .where(Ticket.event_id.in_(event_ids))
        .group_by(Ticket.event_id)
    ).all()
    return {row[0]: (row[1], row[2]) for row in rows}


def net_by_event(db: Session, event_ids: list[int]) -> dict[int, int]:
    m = _movements(None, None)  # the ids are already limited to the caller's own events
    rows = db.execute(
        select(m.c.event_id, _sum(m.c.gross) - _sum(m.c.refunded))
        .where(m.c.event_id.in_(event_ids))
        .group_by(m.c.event_id)
    ).all()
    return {row[0]: int(row[1]) for row in rows}


def ticket_type_page(db: Session, organizer_id, event_id, offset: int, limit: int):
    conditions = _scope(organizer_id, event_id)
    join = and_(Event.id == TicketType.event_id, *conditions)
    total = db.scalar(select(func.count()).select_from(TicketType).join(Event, join))
    rows = db.execute(
        select(TicketType, Event.title)
        .join(Event, join)
        .order_by(TicketType.quantity_sold.desc(), TicketType.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return rows, total

# ------------------------------------------------------------ platform-wide (admin only)
def users_by_role(db: Session):
    """(role, total, active). Counts only: no names or addresses leave the database."""
    return db.execute(
        select(User.role, func.count(), _count_if(User.is_active)).group_by(User.role)
    ).all()


def registration_trend(db: Session, start, end, unit: str, timezone: str):
    bucket = func.date_trunc(unit, func.timezone(timezone, User.created_at)).label("bucket")
    return db.execute(
        select(bucket, func.count())
        .where(*_within(User.created_at, start, end))
        .group_by("bucket")
    ).all()


def events_by_status(db: Session):
    return db.execute(select(Event.status, func.count()).group_by(Event.status)).all()


def payment_volume(db: Session, start, end) -> tuple[int, int]:
    """(count, amount) of ALL money received, including late payments that bought nothing."""
    row = db.execute(
        select(func.count(), _sum(Payment.amount_paise)).where(
            Payment.status.in_([PaymentStatus.CAPTURED, PaymentStatus.REFUNDED]),
            *_within(Payment.captured_at, start, end),
        )
    ).one()
    return row[0], int(row[1])


def refund_volume(db: Session, start, end) -> tuple[int, int]:
    """(count, amount) of ALL money actually returned, whatever the reason."""
    row = db.execute(
        select(func.count(), _sum(Refund.amount_paise)).where(
            Refund.status == RefundStatus.PROCESSED,
            *_within(Refund.processed_at, start, end),
        )
    ).one()
    return row[0], int(row[1])