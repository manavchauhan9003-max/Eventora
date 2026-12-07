from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.event import Event, EventStatus


def add(db: Session, event: Event) -> Event:
    db.add(event)
    db.flush()
    return event


def get_by_id(db: Session, event_id: int) -> Event | None:
    # joinedload fetches the category in the same query (avoids a second query per event).
    return db.scalar(
        select(Event).where(Event.id == event_id).options(joinedload(Event.category))
    )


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