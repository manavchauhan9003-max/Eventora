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