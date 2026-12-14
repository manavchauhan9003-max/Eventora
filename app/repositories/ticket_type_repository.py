from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.models.ticket_type import TicketType


def add(db: Session, ticket_type: TicketType) -> TicketType:
    db.add(ticket_type)
    db.flush()
    return ticket_type


def get_by_id(db: Session, ticket_type_id: int, *, for_update: bool = False) -> TicketType | None:
    stmt = (
        select(TicketType)
        .where(TicketType.id == ticket_type_id)
        .options(joinedload(TicketType.event))
    )
    if for_update:
        # of=TicketType: lock only this row (PostgreSQL cannot lock the outer-joined event).
        stmt = stmt.with_for_update(of=TicketType)
    return db.scalar(stmt)


def list_by_event(db: Session, event_id: int, *, only_active: bool) -> list[TicketType]:
    stmt = (
        select(TicketType)
        .where(TicketType.event_id == event_id)
        .options(joinedload(TicketType.event))  # many-to-one: no N+1, no duplicate rows
        .order_by(TicketType.id)
    )
    if only_active:
        stmt = stmt.where(TicketType.is_active.is_(True))
    return list(db.scalars(stmt))

def get_event_ids(db: Session, ticket_type_ids: list[int]) -> dict[int, int]:
    """Unlocked read of {ticket_type_id: event_id}. Safe: a ticket type never changes event."""
    rows = db.execute(
        select(TicketType.id, TicketType.event_id).where(TicketType.id.in_(ticket_type_ids))
    )
    return {row.id: row.event_id for row in rows}


def lock_many(db: Session, ticket_type_ids: list[int]) -> list[TicketType]:
    """Lock rows FOR UPDATE in ascending id order (one global order prevents deadlocks)."""
    stmt = (
        select(TicketType)
        .where(TicketType.id.in_(ticket_type_ids))
        .order_by(TicketType.id)
        .with_for_update()
        .execution_options(populate_existing=True)  # refresh stale objects with locked values
    )
    return list(db.scalars(stmt))

def ids_for_event(db: Session, event_id: int) -> list[int]:
    return list(
        db.scalars(select(TicketType.id).where(TicketType.event_id == event_id).order_by(TicketType.id))
    )