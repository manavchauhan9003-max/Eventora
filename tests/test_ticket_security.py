"""Cross-cutting security tests for Phase 6. They inspect the real route table and OpenAPI schema,
so they also cover endpoints added later (the PDF and customer ticket routes) without being edited."""
import logging
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.exc import SQLAlchemyError

from app.database.session import SessionLocal
from app.main import app
from app.models.booking import BookingStatus
from app.models.event import EventStatus
from app.models.ticket import Ticket, TicketStatus
from app.repositories import ticket_repository
from app.services import ticket_qr
from app.utils.reference import generate_ticket_code

API = "/api/v1"
MISSING_ID = 999_999
# Names that must never appear in any RESPONSE schema of the API.
FORBIDDEN_RESPONSE_FIELDS = {"qr_token", "qr_token_hash", "token_hash", "hashed_password", "razorpay_key_secret"}


# ------------------------------------------------------------------ fixtures
@pytest.fixture
def scene(org, customer, make_event, make_ticket_type, make_booking, make_ticket):
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    ticket_type = make_ticket_type(event, name="General")
    booking = make_booking(customer=customer.user, items=[(ticket_type, 1)], status=BookingStatus.CONFIRMED)
    code = generate_ticket_code()
    token = ticket_qr.derive_qr_token(code)
    ticket = make_ticket(booking, token=token, ticket_code=code)
    return SimpleNamespace(event=event, booking=booking, ticket=ticket, token=token)


def scan(client: TestClient, account, token: str, action: str = "check-in"):
    return client.post(f"{API}/tickets/{action}", json={"qr_token": token}, headers=account.headers)


# ------------------------------------------------- route discovery (via OpenAPI)
# app.routes holds nested "included router" objects in newer FastAPI, so walking it misses routes.
# The OpenAPI document is flat and lists every documented operation, so we read that instead.
def _operations() -> list[tuple[str, str]]:
    paths = app.openapi()["paths"]
    return [
        (method.upper(), path)
        for path, item in paths.items()
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    ]


def _ticket_ops() -> list[tuple[str, str]]:
    return [(m, p) for m, p in _operations() if "tickets" in p.split("/")]


def _customer_ticket_paths() -> list[str]:
    """GET routes about tickets addressed only by {ticket_id} or {booking_id} (organizer views have event_id)."""
    found = []
    for method, path in _operations():
        params = set(re.findall(r"\{(\w+)\}", path))
        if (
            method == "GET"
            and "ticket" in path
            and "ticket-types" not in path
            and params
            and params <= {"ticket_id", "booking_id"}
        ):
            found.append(path)
    return sorted(found)


def _fill(path: str, *, ticket_id: int, booking_id: int) -> str:
    return path.replace("{ticket_id}", str(ticket_id)).replace("{booking_id}", str(booking_id))


CUSTOMER_PATHS = _customer_ticket_paths()


# ======================================================== response-schema scan
def _property_names(node, schemas: dict, seen: set[str]) -> set[str]:
    names: set[str] = set()
    if isinstance(node, dict):
        ref = node.get("$ref")
        if ref:
            name = ref.rsplit("/", 1)[-1]
            if name not in seen:
                seen.add(name)
                names |= _property_names(schemas[name], schemas, seen)
        if isinstance(node.get("properties"), dict):
            names |= set(node["properties"])
        for value in node.values():
            names |= _property_names(value, schemas, seen)
    elif isinstance(node, list):
        for item in node:
            names |= _property_names(item, schemas, seen)
    return names


def test_no_response_schema_anywhere_can_carry_a_token_or_secret() -> None:
    spec = app.openapi()
    schemas = spec.get("components", {}).get("schemas", {})
    offenders = []
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            for code, response in operation.get("responses", {}).items():
                if str(code).startswith("2"):
                    leaked = _property_names(response, schemas, set()) & FORBIDDEN_RESPONSE_FIELDS
                    if leaked:
                        offenders.append(f"{method.upper()} {path} -> {sorted(leaked)}")

    assert offenders == []


# ===================================================== no way to change ownership
def test_ticket_routes_were_actually_discovered() -> None:
    """Guards against the sweeps below passing because they looked at nothing."""
    discovered = set(_ticket_ops())

    assert ("POST", f"{API}/tickets/check-in") in discovered
    assert ("GET", f"{API}/admin/tickets/stats") in discovered


def test_no_ticket_route_can_modify_or_delete_a_ticket() -> None:
    mutating = [f"{m} {p}" for m, p in _ticket_ops() if m in {"PUT", "PATCH", "DELETE"}]

    assert mutating == []  # ownership and status change only through the services


def test_the_only_ticket_writes_are_validate_and_check_in() -> None:
    posts = {p for m, p in _ticket_ops() if m == "POST"}

    assert posts == {f"{API}/tickets/validate", f"{API}/tickets/check-in"}


# ==================================================================== forgery
def test_a_token_forged_from_the_printed_ticket_code_is_rejected(client, org, scene, monkeypatch) -> None:
    real_settings = ticket_qr.get_settings
    attacker = SimpleNamespace(qr_signing_key=SecretStr("attacker-guessed-key-long-enough-0123456789"))
    monkeypatch.setattr(ticket_qr, "get_settings", lambda: attacker)
    forged = ticket_qr.derive_qr_token(scene.ticket.ticket_code)  # the code is printed on every ticket
    monkeypatch.setattr(ticket_qr, "get_settings", real_settings)

    response = scan(client, org, forged)

    assert forged != scene.token
    assert response.status_code == 404 and response.json()["detail"]["code"] == "invalid"
    with SessionLocal() as db:
        assert db.get(Ticket, scene.ticket.id).status == TicketStatus.VALID


def test_the_ticket_code_alone_never_opens_a_ticket(client, org, scene) -> None:
    assert scan(client, org, scene.ticket.ticket_code).status_code == 404


def test_the_stored_hash_cannot_be_replayed_as_a_token(client, org, scene) -> None:
    assert scan(client, org, scene.ticket.qr_token_hash).status_code == 404  # a database leak opens nothing


def test_tokens_are_unique_and_well_formed_across_many_tickets() -> None:
    codes = {generate_ticket_code() for _ in range(2000)}
    tokens = {ticket_qr.derive_qr_token(code) for code in codes}

    assert len(tokens) == len(codes)
    assert all(ticket_qr.parse_scanned_payload(t) == t for t in tokens)


# ======================================================== nothing leaks outward
def test_the_token_never_reaches_the_logs(client, org, scene, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger="app")  # every application logger, at its most talkative

    scan(client, org, scene.token)  # success
    scan(client, org, scene.token)  # refused as already used
    scan(client, org, scene.token, action="validate")

    assert scene.token not in caplog.text and scene.ticket.qr_token_hash not in caplog.text


def test_a_database_failure_returns_a_plain_500_without_internals(org, scene, monkeypatch) -> None:
    def broken(*args, **kwargs):
        raise SQLAlchemyError("SECRET-INTERNAL-DETAIL host=db.internal")

    monkeypatch.setattr(ticket_repository, "add_scan_log", broken)
    with TestClient(app, raise_server_exceptions=False) as quiet:
        response = scan(quiet, org, scene.token)

    assert response.status_code == 500
    for leak in ("SECRET-INTERNAL-DETAIL", "db.internal", "Traceback", "sqlalchemy", scene.token):
        assert leak not in response.text
    with SessionLocal() as db:
        assert db.get(Ticket, scene.ticket.id).status == TicketStatus.VALID  # and nothing was half-written


# ============================================== customer endpoints: IDOR sweep
def test_customer_ticket_endpoints_exist() -> None:
    """Fails loudly if the PDF and customer ticket routes are missing, instead of silently testing nothing."""
    assert CUSTOMER_PATHS, "No GET route with {ticket_id} or {booking_id} under 'tickets' was found"


@pytest.mark.parametrize("path", CUSTOMER_PATHS)
def test_the_owner_can_reach_their_own_ticket_routes(client, customer, scene, path) -> None:
    response = client.get(_fill(path, ticket_id=scene.ticket.id, booking_id=scene.booking.id), headers=customer.headers)

    assert response.status_code == 200, f"GET {path} -> {response.status_code}"


@pytest.mark.parametrize("path", CUSTOMER_PATHS)
def test_anonymous_callers_are_refused(client, scene, path) -> None:
    response = client.get(_fill(path, ticket_id=scene.ticket.id, booking_id=scene.booking.id))

    assert response.status_code == 401


@pytest.mark.parametrize("path", CUSTOMER_PATHS)
def test_another_customer_cannot_reach_the_ticket(client, other_customer, scene, path) -> None:
    response = client.get(
        _fill(path, ticket_id=scene.ticket.id, booking_id=scene.booking.id), headers=other_customer.headers
    )

    assert response.status_code in (403, 404), f"IDOR: GET {path} gave {response.status_code}"
    assert scene.ticket.ticket_code not in response.text and scene.token not in response.text


@pytest.mark.parametrize("path", CUSTOMER_PATHS)
def test_an_organizer_cannot_pull_a_customers_ticket_documents(client, org, scene, path) -> None:
    """Organizers see tickets through the organizer views only, never the customer's PDF or QR."""
    response = client.get(_fill(path, ticket_id=scene.ticket.id, booking_id=scene.booking.id), headers=org.headers)

    assert response.status_code in (403, 404), f"GET {path} gave {response.status_code}"


@pytest.mark.parametrize("path", CUSTOMER_PATHS)
def test_unknown_ids_are_a_clean_404(client, customer, scene, path) -> None:
    response = client.get(_fill(path, ticket_id=MISSING_ID, booking_id=MISSING_ID), headers=customer.headers)

    assert response.status_code == 404
    assert "Traceback" not in response.text


def test_my_tickets_lists_only_my_own(client, customer, other_customer, scene) -> None:
    if ("GET", f"{API}/tickets/me") not in _operations(): 
        pytest.skip("GET /api/v1/tickets/me does not exist in this project")

    mine = client.get(f"{API}/tickets/me", headers=customer.headers).json()
    theirs = client.get(f"{API}/tickets/me", headers=other_customer.headers).json()

    listed = lambda body: body["items"] if isinstance(body, dict) else body  # noqa: E731
    assert [t["ticket_code"] for t in listed(mine)] == [scene.ticket.ticket_code]
    assert listed(theirs) == []