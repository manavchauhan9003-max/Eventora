from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.database.session import SessionLocal
from app.models.booking import BookingStatus
from app.models.ticket import ScanResult, Ticket, TicketScanLog, TicketStatus

NOW = datetime.now(UTC)


def violated(exc_info: pytest.ExceptionInfo) -> str | None:
    return getattr(getattr(exc_info.value.orig, "diag", None), "constraint_name", None)


def run_sql(sql: str, **params) -> None:
    with SessionLocal() as db:
        db.execute(text(sql), params)
        db.commit()


def add_scan(**values) -> TicketScanLog:
    with SessionLocal() as db:
        log = TicketScanLog(**values)
        db.add(log)
        db.commit()
        return log


# ================================================================== tickets
def test_new_ticket_gets_safe_defaults(make_ticket) -> None:
    ticket = make_ticket()

    with SessionLocal() as db:
        stored = db.get(Ticket, ticket.id)

    assert stored.status == TicketStatus.VALID
    assert stored.issued_at.tzinfo is not None
    assert stored.checked_in_at is None
    assert stored.checked_in_by_id is None
    assert stored.cancelled_at is None


def test_checked_in_ticket_can_be_stored(make_ticket, make_user) -> None:
    staff = make_user("staff@example.com", role="organizer")

    ticket = make_ticket(status=TicketStatus.CHECKED_IN, checked_in_at=NOW, checked_in_by_id=staff.id)

    assert ticket.status == TicketStatus.CHECKED_IN


def test_cancelled_ticket_can_be_stored(make_ticket) -> None:
    assert make_ticket(status=TicketStatus.CANCELLED, cancelled_at=NOW).status == TicketStatus.CANCELLED


def test_unknown_status_is_rejected_by_the_database(make_ticket) -> None:
    ticket = make_ticket()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql("UPDATE tickets SET status = 'expired' WHERE id = :id", id=ticket.id)

    assert violated(exc_info) == "ck_tickets_status_valid"


def test_checked_in_requires_time_and_scanner(make_ticket) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_ticket(status=TicketStatus.CHECKED_IN)

    assert violated(exc_info) == "ck_tickets_checked_in_fields_set"


def test_cancelled_requires_a_timestamp(make_ticket) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_ticket(status=TicketStatus.CANCELLED)

    assert violated(exc_info) == "ck_tickets_cancelled_at_set"


@pytest.mark.parametrize("sequence_no", [0, -1])
def test_sequence_number_must_be_positive(make_ticket, sequence_no) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_ticket(sequence_no=sequence_no)

    assert violated(exc_info) == "ck_tickets_sequence_no_positive"


def test_token_hash_must_be_a_sha256_digest(make_ticket) -> None:
    with pytest.raises(IntegrityError) as exc_info:
        make_ticket(qr_token_hash="not-a-sha256-hex-digest")

    assert violated(exc_info) == "ck_tickets_qr_token_hash_length"


def test_same_booking_item_cannot_issue_the_same_sequence_twice(make_ticket, make_booking) -> None:
    booking = make_booking(status=BookingStatus.CONFIRMED)
    make_ticket(booking, sequence_no=1)

    with pytest.raises(IntegrityError) as exc_info:
        make_ticket(booking, sequence_no=1)  # the duplicate-issuance backstop

    assert violated(exc_info) == "uq_tickets_booking_item_sequence"


def test_same_booking_item_can_hold_several_sequence_numbers(make_ticket, make_booking) -> None:
    booking = make_booking(status=BookingStatus.CONFIRMED)

    make_ticket(booking, sequence_no=1)
    make_ticket(booking, sequence_no=2)
    make_ticket(booking, sequence_no=3)

    with SessionLocal() as db:
        assert len(list(db.scalars(select(Ticket).where(Ticket.booking_id == booking.id)))) == 3


def test_ticket_code_is_unique(make_ticket) -> None:
    make_ticket(ticket_code="TKT-DUPLICATE1")

    with pytest.raises(IntegrityError) as exc_info:
        make_ticket(ticket_code="TKT-DUPLICATE1")

    assert violated(exc_info) == "uq_tickets_ticket_code"


def test_qr_token_hash_is_unique(make_ticket) -> None:
    make_ticket(token="shared-token")

    with pytest.raises(IntegrityError) as exc_info:
        make_ticket(token="shared-token")

    assert violated(exc_info) == "uq_tickets_qr_token_hash"


def test_a_booking_with_tickets_cannot_be_deleted(make_ticket) -> None:
    ticket = make_ticket()

    with pytest.raises(IntegrityError) as exc_info:
        run_sql("DELETE FROM bookings WHERE id = :id", id=ticket.booking_id)

    assert violated(exc_info) is not None  # RESTRICT: tickets never silently disappear


def test_repr_never_shows_the_token_hash(make_ticket) -> None:
    ticket = make_ticket()

    assert ticket.qr_token_hash not in repr(ticket)
    assert ticket.ticket_code in repr(ticket)


# ============================================================== scan logs
@pytest.mark.parametrize("result", list(ScanResult))
def test_every_scan_result_can_be_stored(make_ticket, make_user, result) -> None:
    staff = make_user("staff@example.com", role="organizer")
    ticket = make_ticket()

    log = add_scan(ticket_id=ticket.id, event_id=ticket.event_id, scanned_by_id=staff.id, result=result)

    assert log.result == result


def test_unknown_scan_result_is_rejected(make_ticket, make_user) -> None:
    staff = make_user("staff@example.com", role="organizer")
    ticket = make_ticket()
    add_scan(ticket_id=ticket.id, event_id=ticket.event_id, scanned_by_id=staff.id, result=ScanResult.INVALID)

    with pytest.raises(IntegrityError) as exc_info:
        run_sql("UPDATE ticket_scan_logs SET result = 'bogus'")

    assert violated(exc_info) == "ck_ticket_scan_logs_result_valid"


def test_an_unknown_token_can_be_logged_without_a_ticket(make_user) -> None:
    staff = make_user("staff@example.com", role="organizer")

    log = add_scan(ticket_id=None, event_id=None, scanned_by_id=staff.id, result=ScanResult.INVALID)

    assert log.ticket_id is None and log.scanned_at.tzinfo is not None


def test_a_ticket_can_be_checked_in_only_once_in_the_log(make_ticket, make_user) -> None:
    staff = make_user("staff@example.com", role="organizer")
    ticket = make_ticket()
    add_scan(ticket_id=ticket.id, event_id=ticket.event_id, scanned_by_id=staff.id, result=ScanResult.CHECKED_IN)

    with pytest.raises(IntegrityError) as exc_info:
        add_scan(ticket_id=ticket.id, event_id=ticket.event_id, scanned_by_id=staff.id, result=ScanResult.CHECKED_IN)

    assert violated(exc_info) == "uq_ticket_scan_logs_ticket_checked_in"


def test_rejected_scans_of_the_same_ticket_can_repeat(make_ticket, make_user) -> None:
    staff = make_user("staff@example.com", role="organizer")
    ticket = make_ticket()
    add_scan(ticket_id=ticket.id, event_id=ticket.event_id, scanned_by_id=staff.id, result=ScanResult.CHECKED_IN)

    for _ in range(3):  # the audit trail keeps every duplicate attempt
        add_scan(
            ticket_id=ticket.id, event_id=ticket.event_id, scanned_by_id=staff.id,
            result=ScanResult.ALREADY_CHECKED_IN,
        )

    with SessionLocal() as db:
        assert len(list(db.scalars(select(TicketScanLog)))) == 4