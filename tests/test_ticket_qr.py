"""Step 4: QR token, QR image and ticket response schema. None of this needs the database."""
import io
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import zxingcpp
from PIL import Image

from app.models.ticket import TicketStatus
from app.schemas.ticket import TicketDisplayStatus
from app.services import ticket_qr, ticket_service
from app.utils.reference import generate_ticket_code

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def decode(png: bytes) -> str:
    results = zxingcpp.read_barcodes(Image.open(io.BytesIO(png)))
    assert len(results) == 1
    return results[0].text


def fake_ticket(status: TicketStatus = TicketStatus.VALID, event_ends: datetime = NOW + timedelta(hours=3)):
    event = SimpleNamespace(
        id=7, title="Rock Night", venue_name="Hall A", city="Ahmedabad",
        start_datetime=event_ends - timedelta(hours=4), end_datetime=event_ends,
    )
    return SimpleNamespace(
        id=1, ticket_code="TKT-ABCDEFGHJK", booking_id=5, ticket_type_id=3, status=status,
        issued_at=NOW - timedelta(days=1), checked_in_at=None,
        qr_token_hash="a" * 64,  # an internal column that must never reach a response
        booking=SimpleNamespace(reference="EVT-ABCD2345"),
        ticket_type=SimpleNamespace(name="General"), event=event,
    )


# ---------------------------------------------------------------- token + hash
def test_token_is_deterministic_prefixed_and_url_safe() -> None:
    code = generate_ticket_code()
    token = ticket_qr.derive_qr_token(code)
    assert token == ticket_qr.derive_qr_token(code)
    assert token.startswith(ticket_qr.TOKEN_PREFIX)
    assert set(token[len(ticket_qr.TOKEN_PREFIX):]) <= set(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    )
    assert code not in token  # the human-readable code is not recoverable from the QR text


def test_tokens_differ_per_ticket() -> None:
    tokens = {ticket_qr.derive_qr_token(generate_ticket_code()) for _ in range(200)}
    assert len(tokens) == 200


def test_hash_is_64_hex_and_not_the_token() -> None:
    token = ticket_qr.derive_qr_token("TKT-ABCDEFGHJK")
    digest = ticket_qr.hash_qr_token(token)
    assert len(digest) == 64 and int(digest, 16) >= 0
    assert digest != token and token not in digest


def test_tokens_match_accepts_only_the_right_token() -> None:
    token = ticket_qr.derive_qr_token("TKT-ABCDEFGHJK")
    stored = ticket_qr.hash_qr_token(token)
    assert ticket_qr.tokens_match(stored, token)
    assert not ticket_qr.tokens_match(stored, ticket_qr.derive_qr_token("TKT-ZZZZZZZZZZ"))
    assert not ticket_qr.tokens_match(stored, token[:-1])
    assert not ticket_qr.tokens_match(stored, "")
    assert not ticket_qr.tokens_match(stored, "TKT-ABCDEFGHJK")  # the printed code is not a credential


# ---------------------------------------------------------------- QR image
def test_qr_png_is_a_png_that_scans_back_to_the_token() -> None:
    code = "TKT-ABCDEFGHJK"
    png = ticket_qr.ticket_qr_png(code)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert decode(png) == ticket_qr.derive_qr_token(code)


def test_qr_payload_is_only_the_token_no_personal_or_internal_data() -> None:
    code = "TKT-ABCDEFGHJK"
    payload = decode(ticket_qr.ticket_qr_png(code))
    assert payload == ticket_qr.derive_qr_token(code)
    assert code not in payload and "@" not in payload and "EVT-" not in payload.replace(ticket_qr.TOKEN_PREFIX, "")


def test_scanned_payload_hashes_to_the_stored_hash() -> None:
    """The whole chain: issue (hash stored) -> print QR -> scan -> hash -> match."""
    code = generate_ticket_code()
    stored = ticket_qr.hash_qr_token(ticket_qr.derive_qr_token(code))
    scanned = decode(ticket_qr.ticket_qr_png(code))
    assert ticket_qr.tokens_match(stored, scanned)


def test_every_ticket_gets_a_different_qr_image() -> None:
    assert ticket_qr.ticket_qr_png("TKT-AAAAAAAAAA") != ticket_qr.ticket_qr_png("TKT-BBBBBBBBBB")


def test_qr_is_large_enough_to_scan() -> None:
    image = Image.open(io.BytesIO(ticket_qr.ticket_qr_png("TKT-ABCDEFGHJK")))
    assert image.width == image.height >= 250


# ---------------------------------------------------------------- derived status
@pytest.mark.parametrize(
    ("stored", "event_ended", "expected"),
    [
        (TicketStatus.VALID, False, TicketDisplayStatus.VALID),
        (TicketStatus.VALID, True, TicketDisplayStatus.EXPIRED),
        (TicketStatus.CHECKED_IN, False, TicketDisplayStatus.CHECKED_IN),
        (TicketStatus.CHECKED_IN, True, TicketDisplayStatus.CHECKED_IN),  # history is not rewritten
        (TicketStatus.CANCELLED, False, TicketDisplayStatus.CANCELLED),
        (TicketStatus.CANCELLED, True, TicketDisplayStatus.CANCELLED),
    ],
)
def test_effective_status(stored, event_ended, expected) -> None:
    ends = NOW - timedelta(minutes=1) if event_ended else NOW + timedelta(hours=1)
    assert ticket_service.effective_status(fake_ticket(stored, ends), NOW) == expected


def test_event_ending_exactly_now_counts_as_expired() -> None:
    assert ticket_service.effective_status(fake_ticket(event_ends=NOW), NOW) == TicketDisplayStatus.EXPIRED


# ---------------------------------------------------------------- response schema
def test_read_schema_has_expected_fields_and_no_secrets() -> None:
    body = ticket_service.to_read_schema(fake_ticket(), NOW).model_dump(mode="json")
    assert body["ticket_code"] == "TKT-ABCDEFGHJK"
    assert body["booking_reference"] == "EVT-ABCD2345"
    assert body["status"] == "valid"
    assert body["ticket_type_name"] == "General"
    assert body["event"]["title"] == "Rock Night"
    text = str(body).lower()
    for forbidden in ("qr", "hash", "token", "a" * 64, "customer", "email"):
        assert forbidden not in text


def test_read_schema_reports_expired_status() -> None:
    ticket = fake_ticket(event_ends=NOW - timedelta(hours=1))
    assert ticket_service.to_read_schema(ticket, NOW).status == TicketDisplayStatus.EXPIRED