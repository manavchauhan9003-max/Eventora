"""Step 5: customer ticket APIs and PDF downloads (real PostgreSQL, real HTTP stack)."""
import io
from datetime import UTC, datetime, timedelta

import pytest
import zxingcpp
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import select, update

from app.database.session import SessionLocal
from app.models.booking import Booking, BookingStatus
from app.models.event import EventStatus
from app.models.ticket import Ticket, TicketStatus
from app.services import ticket_qr, ticket_service

API = "/api/v1"


# ------------------------------------------------------------------ helpers
def issue(booking) -> None:
    with SessionLocal() as db:
        ticket_service.issue_for_booking(db, db.get(Booking, booking.id))
        db.commit()


def tickets_of(booking) -> list[Ticket]:
    with SessionLocal() as db:
        return list(db.scalars(select(Ticket).where(Ticket.booking_id == booking.id).order_by(Ticket.id)))


def set_ticket(ticket_id: int, **values) -> None:
    with SessionLocal() as db:
        db.execute(update(Ticket).where(Ticket.id == ticket_id).values(**values))
        db.commit()


@pytest.fixture
def paid_ticket_type(make_ticket_type, make_event):
    return make_ticket_type(make_event(status=EventStatus.PUBLISHED, title="Rock Night", venue_name="Grand Hall"), name="VIP")


@pytest.fixture
def my_booking(customer, make_booking, paid_ticket_type):
    booking = make_booking(customer=customer.user, items=[(paid_ticket_type, 3)], status=BookingStatus.CONFIRMED)
    issue(booking)
    return booking


def pdf_pages(response) -> list:
    return PdfReader(io.BytesIO(response.content)).pages


def qr_tokens_in(pages) -> list[str]:
    tokens = []
    for page in pages:
        for image in page.images:
            found = zxingcpp.read_barcodes(Image.open(io.BytesIO(image.data)))
            tokens += [f.text for f in found]
    return tokens


# ------------------------------------------------------------------ listing
def test_me_lists_only_my_tickets(client, customer, other_customer, my_booking, make_booking, paid_ticket_type) -> None:
    other = make_booking(customer=other_customer.user, items=[(paid_ticket_type, 1)], status=BookingStatus.CONFIRMED)
    issue(other)

    mine = client.get(f"{API}/tickets/me", headers=customer.headers).json()
    assert mine["total"] == 3 and len(mine["items"]) == 3
    assert {t["booking_id"] for t in mine["items"]} == {my_booking.id}
    assert [t["ticket_code"] for t in mine["items"]] == [t.ticket_code for t in tickets_of(my_booking)]

    theirs = client.get(f"{API}/tickets/me", headers=other_customer.headers).json()
    assert theirs["total"] == 1 and theirs["items"][0]["booking_id"] == other.id


def test_me_response_shape_and_no_secrets(client, customer, my_booking) -> None:
    response = client.get(f"{API}/tickets/me", headers=customer.headers)
    assert response.status_code == 200
    ticket = response.json()["items"][0]
    assert ticket["status"] == "valid"
    assert ticket["booking_reference"] == my_booking.reference
    assert ticket["ticket_type_name"] == "VIP"
    assert ticket["event"]["title"] == "Rock Night"
    assert ticket["event"]["venue_name"] == "Grand Hall"
    text = response.text.lower()
    row = tickets_of(my_booking)[0]
    for forbidden in ("qr_token", "token_hash", "hash", row.qr_token_hash, ticket_qr.derive_qr_token(row.ticket_code),
                      "customer_id", "email", "checked_in_by"):
        assert forbidden.lower() not in text


def test_me_filters_by_booking_and_paginates(client, customer, my_booking, make_booking, paid_ticket_type) -> None:
    second = make_booking(customer=customer.user, items=[(paid_ticket_type, 1)], status=BookingStatus.CONFIRMED)
    issue(second)

    only_second = client.get(f"{API}/tickets/me", params={"booking_id": second.id}, headers=customer.headers).json()
    assert only_second["total"] == 1

    page = client.get(f"{API}/tickets/me", params={"page": 2, "page_size": 3}, headers=customer.headers).json()
    assert page["total"] == 4 and len(page["items"]) == 1 and page["page"] == 2


def test_me_filter_by_someone_elses_booking_is_just_empty(client, other_customer, my_booking) -> None:
    body = client.get(f"{API}/tickets/me", params={"booking_id": my_booking.id}, headers=other_customer.headers).json()
    assert body["total"] == 0 and body["items"] == []


def test_me_rejects_bad_query_values(client, customer) -> None:
    for params in ({"page": 0}, {"page_size": 101}, {"booking_id": 0}, {"booking_id": "x"}):
        assert client.get(f"{API}/tickets/me", params=params, headers=customer.headers).status_code == 422


def test_listing_needs_a_customer_login(client, org, admin, my_booking) -> None:
    assert client.get(f"{API}/tickets/me").status_code == 401
    assert client.get(f"{API}/tickets/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    assert client.get(f"{API}/tickets/me", headers=org.headers).status_code == 403
    assert client.get(f"{API}/tickets/me", headers=admin.headers).status_code == 403


# ------------------------------------------------------------------ detail + status
def test_detail_of_my_ticket(client, customer, my_booking) -> None:
    row = tickets_of(my_booking)[1]
    response = client.get(f"{API}/tickets/{row.id}", headers=customer.headers)
    assert response.status_code == 200
    assert response.json()["ticket_code"] == row.ticket_code


def test_someone_elses_ticket_looks_exactly_like_a_missing_one(client, other_customer, customer, my_booking) -> None:
    row = tickets_of(my_booking)[0]
    foreign = client.get(f"{API}/tickets/{row.id}", headers=other_customer.headers)
    missing = client.get(f"{API}/tickets/999999", headers=other_customer.headers)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()  # no clue that the id exists


def test_detail_rejects_malformed_ids_and_other_roles(client, customer, org, my_booking) -> None:
    row = tickets_of(my_booking)[0]
    for bad in ("0", "-1", "abc", "99999999999"):
        assert client.get(f"{API}/tickets/{bad}", headers=customer.headers).status_code == 422
    assert client.get(f"{API}/tickets/{row.id}").status_code == 401
    assert client.get(f"{API}/tickets/{row.id}", headers=org.headers).status_code == 403


def test_status_cancelled_checked_in_and_expired(client, customer, org, my_booking, make_booking, make_ticket_type, make_event) -> None:
    rows = tickets_of(my_booking)
    set_ticket(rows[0].id, status=TicketStatus.CANCELLED, cancelled_at=datetime.now(UTC))
    set_ticket(rows[1].id, status=TicketStatus.CHECKED_IN, checked_in_at=datetime.now(UTC), checked_in_by_id=org.user.id)
    statuses = {t["id"]: t["status"] for t in client.get(f"{API}/tickets/me", headers=customer.headers).json()["items"]}
    assert statuses == {rows[0].id: "cancelled", rows[1].id: "checked_in", rows[2].id: "valid"}

    past = make_event(status=EventStatus.PUBLISHED, start_datetime=datetime.now(UTC) - timedelta(days=2),
                      end_datetime=datetime.now(UTC) - timedelta(days=1))
    old = make_booking(customer=customer.user, items=[(make_ticket_type(past), 1)], status=BookingStatus.CONFIRMED)
    issue(old)
    detail = client.get(f"{API}/tickets/{tickets_of(old)[0].id}", headers=customer.headers).json()
    assert detail["status"] == "expired"
    with SessionLocal() as db:  # derived only: the stored status is untouched
        assert db.get(Ticket, detail["id"]).status == TicketStatus.VALID


# ------------------------------------------------------------------ single-ticket PDF
def test_download_my_ticket_pdf(client, customer, my_booking) -> None:
    row = tickets_of(my_booking)[0]
    response = client.get(f"{API}/tickets/{row.id}/download", headers=customer.headers)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == f'attachment; filename="ticket-{row.ticket_code}.pdf"'
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content.startswith(b"%PDF-")

    pages = pdf_pages(response)
    assert len(pages) == 1
    text = pages[0].extract_text()
    for expected in ("Rock Night", "Grand Hall", row.ticket_code, "VIP", my_booking.reference, "VALID",
                     "SCAN AT THE ENTRANCE", "IST"):
        assert expected in text


def test_pdf_qr_scans_back_to_this_tickets_token(client, customer, my_booking) -> None:
    row = tickets_of(my_booking)[0]
    pages = pdf_pages(client.get(f"{API}/tickets/{row.id}/download", headers=customer.headers))
    scanned = qr_tokens_in(pages)
    assert len(scanned) == 1
    assert scanned[0] == ticket_qr.derive_qr_token(row.ticket_code)
    assert ticket_qr.tokens_match(row.qr_token_hash, scanned[0])  # matches what the database stored


def test_pdf_never_prints_the_token_or_its_hash(client, customer, my_booking) -> None:
    row = tickets_of(my_booking)[0]
    text = pdf_pages(client.get(f"{API}/tickets/{row.id}/download", headers=customer.headers))[0].extract_text()
    assert row.qr_token_hash not in text
    assert ticket_qr.derive_qr_token(row.ticket_code) not in text
    assert "EVT1." not in text


def test_pdf_of_someone_elses_ticket_is_not_found(client, other_customer, my_booking) -> None:
    row = tickets_of(my_booking)[0]
    response = client.get(f"{API}/tickets/{row.id}/download", headers=other_customer.headers)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {"detail": "Ticket not found"}


def test_pdf_with_missing_or_bad_ids_and_wrong_roles(client, customer, org, admin, my_booking) -> None:
    row = tickets_of(my_booking)[0]
    assert client.get(f"{API}/tickets/999999/download", headers=customer.headers).status_code == 404
    for bad in ("0", "abc", "-5"):
        assert client.get(f"{API}/tickets/{bad}/download", headers=customer.headers).status_code == 422
    assert client.get(f"{API}/tickets/{row.id}/download").status_code == 401
    assert client.get(f"{API}/tickets/{row.id}/download", headers=org.headers).status_code == 403
    assert client.get(f"{API}/tickets/{row.id}/download", headers=admin.headers).status_code == 403


def test_a_cancelled_ticket_cannot_be_downloaded(client, customer, my_booking) -> None:
    row = tickets_of(my_booking)[0]
    set_ticket(row.id, status=TicketStatus.CANCELLED, cancelled_at=datetime.now(UTC))
    response = client.get(f"{API}/tickets/{row.id}/download", headers=customer.headers)
    assert response.status_code == 409
    assert "cancelled" in response.json()["detail"]


def test_used_and_expired_tickets_can_still_be_downloaded_and_say_so(client, customer, org, my_booking) -> None:
    row = tickets_of(my_booking)[0]
    set_ticket(row.id, status=TicketStatus.CHECKED_IN, checked_in_at=datetime.now(UTC), checked_in_by_id=org.user.id)
    response = client.get(f"{API}/tickets/{row.id}/download", headers=customer.headers)
    assert response.status_code == 200
    assert "USED" in pdf_pages(response)[0].extract_text()


def test_unprintable_characters_and_long_text_do_not_break_the_pdf(client, customer, make_booking, make_ticket_type, make_event) -> None:
    event = make_event(status=EventStatus.PUBLISHED, title="रॉक नाइट " + "Very Long Title " * 12,
                       venue_name="V" * 190, address="A" * 290)
    booking = make_booking(customer=customer.user, items=[(make_ticket_type(event, name="T" * 99), 1)], status=BookingStatus.CONFIRMED)
    issue(booking)
    response = client.get(f"{API}/tickets/{tickets_of(booking)[0].id}/download", headers=customer.headers)
    assert response.status_code == 200 and len(pdf_pages(response)) == 1


# ------------------------------------------------------------------ booking-level PDF
def test_booking_pdf_has_one_page_and_one_distinct_qr_per_ticket(client, customer, my_booking) -> None:
    response = client.get(f"{API}/bookings/{my_booking.id}/tickets/download", headers=customer.headers)
    assert response.status_code == 200
    assert response.headers["content-disposition"] == f'attachment; filename="tickets-{my_booking.reference}.pdf"'
    pages = pdf_pages(response)
    assert len(pages) == 3

    rows = tickets_of(my_booking)
    for index, (page, row) in enumerate(zip(pages, rows, strict=True), start=1):
        text = page.extract_text()
        assert row.ticket_code in text and f"Ticket {index} of 3" in text
    scanned = qr_tokens_in(pages)
    assert scanned == [ticket_qr.derive_qr_token(r.ticket_code) for r in rows]
    assert len(set(scanned)) == 3


def test_booking_pdf_skips_cancelled_tickets(client, customer, my_booking) -> None:
    rows = tickets_of(my_booking)
    set_ticket(rows[1].id, status=TicketStatus.CANCELLED, cancelled_at=datetime.now(UTC))
    pages = pdf_pages(client.get(f"{API}/bookings/{my_booking.id}/tickets/download", headers=customer.headers))
    codes = " ".join(p.extract_text() for p in pages)
    assert len(pages) == 2 and rows[1].ticket_code not in codes


def test_booking_pdf_with_no_tickets_is_a_clear_409(client, customer, make_booking, paid_ticket_type) -> None:
    pending = make_booking(customer=customer.user, items=[(paid_ticket_type, 2)], status=BookingStatus.PENDING)
    response = client.get(f"{API}/bookings/{pending.id}/tickets/download", headers=customer.headers)
    assert response.status_code == 409


def test_booking_pdf_after_everything_is_cancelled_is_409(client, customer, my_booking) -> None:
    for row in tickets_of(my_booking):
        set_ticket(row.id, status=TicketStatus.CANCELLED, cancelled_at=datetime.now(UTC))
    assert client.get(f"{API}/bookings/{my_booking.id}/tickets/download", headers=customer.headers).status_code == 409


def test_booking_pdf_of_someone_elses_or_missing_booking_is_404(client, other_customer, org, my_booking) -> None:
    assert client.get(f"{API}/bookings/{my_booking.id}/tickets/download", headers=other_customer.headers).status_code == 404
    assert client.get(f"{API}/bookings/999999/tickets/download", headers=other_customer.headers).status_code == 404
    assert client.get(f"{API}/bookings/0/tickets/download", headers=other_customer.headers).status_code == 422
    assert client.get(f"{API}/bookings/{my_booking.id}/tickets/download").status_code == 401
    assert client.get(f"{API}/bookings/{my_booking.id}/tickets/download", headers=org.headers).status_code == 403


# ------------------------------------------------------------------ end to end
def test_free_booking_flow_ends_with_downloadable_tickets(client, customer, make_ticket_type, make_event) -> None:
    free = make_ticket_type(make_event(status=EventStatus.PUBLISHED, title="Free Meetup"), price_paise=0, name="Free")
    booking = client.post(f"{API}/bookings", json={"items": [{"ticket_type_id": free.id, "quantity": 2}]}, headers=customer.headers).json()
    assert client.get(f"{API}/tickets/me", headers=customer.headers).json()["total"] == 0  # nothing before confirmation
    assert client.get(f"{API}/bookings/{booking['id']}/tickets/download", headers=customer.headers).status_code == 409

    assert client.post(f"{API}/bookings/{booking['id']}/confirm-free", headers=customer.headers).status_code == 200
    assert client.get(f"{API}/tickets/me", headers=customer.headers).json()["total"] == 2
    response = client.get(f"{API}/bookings/{booking['id']}/tickets/download", headers=customer.headers)
    assert response.status_code == 200 and len(pdf_pages(response)) == 2