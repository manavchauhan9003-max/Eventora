from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, joinedload

from app.models.event import Event, EventStatus


def add(db: Session, event: Event) -> Event:
    db.add(event)
    db.flush()
    return event


def get_by_id(db: Session, event_id: int, *, for_update: bool = False) -> Event | None:
    stmt = select(Event).where(Event.id == event_id).options(joinedload(Event.category))
    if for_update:
        # FOR NO KEY UPDATE, not FOR UPDATE: still excludes other event changes and new bookings
        # (FOR SHARE), but lets a confirming payment insert its tickets. See tests/test_lock_order.py.
        stmt = stmt.with_for_update(of=Event, key_share=True)
    return db.scalar(stmt)


def list_by_organizer(
    db: Session,
    organizer_id: int,
    status: EventStatus | None,
    offset: int,
    limit: int,
) -> tuple[list[Event], int]:
    conditions = [Event.organizer_id == organizer_id]
    if status is not None:
        conditions.append(Event.status == status)

    total = db.scalar(select(func.count()).select_from(Event).where(*conditions)) or 0
    items = db.scalars(
        select(Event)
        .where(*conditions)
        .options(joinedload(Event.category))
        .order_by(Event.created_at.desc(), Event.id.desc())  # id breaks ties: stable pages
        .offset(offset)
        .limit(limit)
    )
    return list(items), total


def delete(db: Session, event: Event) -> None:
    db.delete(event)
    db.flush()

def list_for_admin(
    db: Session,
    status: EventStatus | None,
    offset: int,
    limit: int,
    *,
    oldest_submission_first: bool = False,
) -> tuple[list[Event], int]:
    conditions = []
    if status is not None:
        conditions.append(Event.status == status)

    order = (
        (Event.submitted_at.asc(), Event.id.asc())
        if oldest_submission_first
        else (Event.created_at.desc(), Event.id.desc())
    )
    total = db.scalar(select(func.count()).select_from(Event).where(*conditions)) or 0
    items = db.scalars(
        select(Event)
        .where(*conditions)
        .options(joinedload(Event.category))
        .order_by(*order)
        .offset(offset)
        .limit(limit)
    )
    return list(items), total

from datetime import datetime  # put with the other imports at the top

_SORT_COLUMNS = {
    "start_datetime": Event.start_datetime,
    "created_at": Event.created_at,
}


def list_public(
    db: Session,
    *,
    now: datetime,
    q: str | None,
    category_id: int | None,
    city: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
    sort_by: str,
    descending: bool,
    offset: int,
    limit: int,
) -> tuple[list[Event], int]:
    conditions = [Event.status == EventStatus.PUBLISHED, Event.end_datetime > now]
    if q:
        conditions.append(Event.title.icontains(q, autoescape=True))
    if category_id is not None:
        conditions.append(Event.category_id == category_id)
    if city:
        conditions.append(func.lower(Event.city) == city.lower())
    if date_from is not None:
        conditions.append(Event.start_datetime >= date_from)
    if date_to is not None:
        conditions.append(Event.start_datetime <= date_to)

    sort_column = _SORT_COLUMNS[sort_by]  # KeyError impossible: the router validates sort_by
    if descending:
        order = (sort_column.desc(), Event.id.desc())
    else:
        order = (sort_column.asc(), Event.id.asc())

    total = db.scalar(select(func.count()).select_from(Event).where(*conditions)) or 0
    items = db.scalars(
        select(Event)
        .where(*conditions)
        .options(joinedload(Event.category))
        .order_by(*order)
        .offset(offset)
        .limit(limit)
    )
    return list(items), total

def get_for_share(db: Session, event_id: int) -> Event | None:
    """Shared lock (FOR SHARE): bookings run in parallel, but event cancel/approve must wait."""
    stmt = (
        select(Event)
        .where(Event.id == event_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    return db.scalar(stmt)

def complete_ended(db: Session, now: datetime) -> int:
    """published -> completed for events that are over. One atomic UPDATE; the caller commits."""
    result = db.execute(
        update(Event)
        .where(Event.status == EventStatus.PUBLISHED, Event.end_datetime <= now)
        .values(status=EventStatus.COMPLETED)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount

def get_for_reschedule(db: Session, event_id: int) -> Event | None:
    """FOR NO KEY UPDATE: blocks new bookings and other changes to this event, but not the
    foreign-key checks of a payment being confirmed, which would otherwise deadlock with us."""
    return db.scalar(
        select(Event).where(Event.id == event_id).with_for_update(key_share=True)
    )