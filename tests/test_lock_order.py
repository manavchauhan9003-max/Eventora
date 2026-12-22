"""Confirming a booking and cancelling its event take locks in opposite orders.

confirm: ticket types, then (issuing tickets) a KEY SHARE on the event row
cancel:  the event row, then ticket types

If cancel holds the event with a lock that blocks KEY SHARE, each waits for the other."""
import threading
import time

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.database.session import SessionLocal, engine
from app.models.event import Event, EventStatus
from app.repositories import ticket_type_repository
from app.services import event_service


def _someone_is_waiting_for_a_lock() -> bool:
    with engine.connect() as connection:
        return connection.scalar(text(
            "SELECT count(*) FROM pg_stat_activity "
            "WHERE wait_event_type = 'Lock' AND datname = current_database()"
        )) > 0


def test_cancelling_an_event_cannot_deadlock_with_a_booking_confirmation(
    org, make_event, make_ticket_type
):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    ticket_type = make_ticket_type(event=event)
    errors: list[Exception] = []

    def cancel_the_event() -> None:
        with SessionLocal() as db:
            try:
                event_service.cancel_event(db, org.user, event.id)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

    confirming = SessionLocal()
    try:
        # Step 1 of a confirmation: lock the ticket types.
        ticket_type_repository.lock_many(confirming, [ticket_type.id])
        worker = threading.Thread(target=cancel_the_event)
        worker.start()
        deadline = time.monotonic() + 5  # wait until the cancel is blocked on our lock
        while not _someone_is_waiting_for_a_lock() and time.monotonic() < deadline:
            time.sleep(0.05)
        # Step 2: issuing a ticket needs a KEY SHARE lock on the event (its foreign key).
        try:
            confirming.execute(
                text("SELECT 1 FROM events WHERE id = :id FOR KEY SHARE"), {"id": event.id}
            )
            confirming.commit()
        except OperationalError as exc:
            errors.append(exc)
    finally:
        confirming.rollback()
        confirming.close()
    worker.join(timeout=15)

    assert not worker.is_alive()
    assert errors == [], f"deadlock: {errors}"
    with SessionLocal() as db:
        assert db.get(Event, event.id).status == EventStatus.CANCELLED