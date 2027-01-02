import os

# These MUST run before any `app` module is imported: the engine is built at import time.
TEST_DB_NAME = "eventora_test_db"
os.environ["POSTGRES_DB"] = TEST_DB_NAME
os.environ["ENVIRONMENT"] = "testing"
os.environ["REDIS_DB"] = "15"  # tests never touch the development Redis database
os.environ["REDIS_ENABLED"] = "true"  # idempotency tests need it; they use Redis DB 15, never DB 0
# Environment variables beat .env, so the suite never sees your real Razorpay keys.
os.environ["RAZORPAY_KEY_ID"] = "rzp_test_unittests"
os.environ["RAZORPAY_KEY_SECRET"] = "unit-test-key-secret"
os.environ["RAZORPAY_WEBHOOK_SECRET"] = "unit-test-webhook-secret"
os.environ["QR_SIGNING_KEY"] = "unit-test-qr-signing-key-0123456789abcdef"
# Never send real email from tests, whatever .env says.
os.environ["EMAIL_ENABLED"] = "false"
os.environ["SMTP_USERNAME"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["CELERY_REDIS_DB"] = "14"
os.environ["REMINDER_OFFSETS_HOURS"] = "24"
os.environ["RATE_LIMIT_ENABLED"] = "false"  # test_rate_limit.py switches it on

import requests  # noqa: E402 
from app.services.payment_gateway import GatewayRefund  # noqa: E402
from app.services import payment_gateway  # noqa: E402
from app.services.payment_gateway import GatewayOrder, GatewayRejectedError, GatewayPayment  # noqa: E402

import itertools  # noqa: E402
from datetime import UTC, datetime, timedelta  # noqa: E402
from app.models.payment import Payment, PaymentStatus, Refund, RefundReason, RefundStatus  # noqa: E402
from app.models.category import Category  # noqa: E402
from app.models.event import Event, EventStatus  # noqa: E402
from app.models.booking import Booking, BookingItem, BookingStatus  # noqa: E402
from app.utils.slug import slugify  # noqa: E402

from collections.abc import Callable, Generator  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from httpx import Response  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import BASE_DIR, get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.database.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402

from dataclasses import dataclass  # noqa: E402
from app.models.ticket import TicketStatus,Ticket
from app.models.ticket_type import TicketType  # noqa: E402

import time  # noqa: E402

PASSWORD = "Sup3rSecret9"
_PASSWORD_HASH = hash_password(PASSWORD)  # hashed once: Argon2 is deliberately slow


@pytest.fixture(scope="session")
def migrated_database() -> None:
    """Bring the TEST database to the latest schema using the real migrations."""
    settings = get_settings()
    if settings.postgres_db != TEST_DB_NAME or settings.postgres_host not in {
        "localhost",
        "127.0.0.1",
    }:
        pytest.exit(
            "Refusing to run: tests must use the local eventora_test_db database.",
            returncode=2,
        )

    config = Config(str(BASE_DIR / "alembic.ini"))
    config.set_main_option("script_location", (BASE_DIR / "migrations").as_posix())
    command.upgrade(config, "head")


@pytest.fixture
def clean_db(migrated_database: None) -> None:
    """Empty every table before each test (and restart ID counters)."""
    with engine.begin() as connection:
        connection.execute(
            text(
        "TRUNCATE users, oauth_accounts, oauth_flows, refresh_sessions, categories, events, ticket_types, "
        "bookings, booking_items, payments, refunds, payment_webhook_events, "
        "tickets, ticket_scan_logs, notification_outbox RESTART IDENTITY CASCADE"
        )
        )


@pytest.fixture
def client(clean_db: None) -> Generator[TestClient, None, None]:
    """An in-process HTTP client; overrides are cleared after each test."""
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def make_user(clean_db: None,email_verified: bool = True) -> Callable[..., User]:
    """Insert a user straight into the DB (the API can't create organizers/admins)."""

    def _make(
        email: str = "user@example.com",
        role: UserRole | str = UserRole.CUSTOMER,
        is_active: bool = True,
    ) -> User:
        with SessionLocal() as db:
            user = User(
                full_name="Test User",
                email=email,
                hashed_password=_PASSWORD_HASH,
                role=UserRole(role),
                is_active=is_active,
                email_verified=email_verified
            )
            db.add(user)
            db.commit()
            return user  # loaded attributes stay readable (expire_on_commit=False)

    return _make


@pytest.fixture
def update_user(clean_db: None) -> Callable[..., None]:
    """Change columns of an existing user, simulating an out-of-band admin action."""

    def _update(user_id: int, **fields: object) -> None:
        with SessionLocal() as db:
            user = db.get(User, user_id)
            assert user is not None
            for name, value in fields.items():
                setattr(user, name, value)
            db.commit()

    return _update


@pytest.fixture
def login(client: TestClient) -> Callable[..., Response]:
    """POST the real login form. Defaults to the password make_user assigns."""

    def _login(email: str, password: str = PASSWORD) -> Response:
        return client.post(
            "/api/v1/auth/login", data={"username": email, "password": password}
        )

    return _login


@pytest.fixture
def token_for(make_user: Callable[..., User], login: Callable[..., Response]) -> Callable[..., str]:
    """Create a user with the given role, log in, and return the access token."""

    def _token_for(role: UserRole | str, email: str | None = None) -> str:
        role = UserRole(role)
        email = email or f"{role.value}@example.com"
        make_user(email=email, role=role)
        return login(email).json()["access_token"]

    return _token_for


@pytest.fixture
def make_category(clean_db: None) -> Callable[..., Category]:
    counter = itertools.count(1)

    def _make(name: str | None = None) -> Category:
        name = name or f"Category {next(counter)}"
        with SessionLocal() as db:
            category = Category(name=name, slug=slugify(name))
            db.add(category)
            db.commit()
            return category

    return _make


@pytest.fixture
def make_event(
    clean_db: None, make_user: Callable[..., User], make_category: Callable[..., Category]
) -> Callable[..., Event]:
    """Insert an event directly with ANY status (the API can't create published ones)."""
    counter = itertools.count(1)

    def _make(
        organizer: User | None = None,
        category: Category | None = None,
        status: EventStatus | str = EventStatus.DRAFT,
        **overrides: object,
    ) -> Event:
        n = next(counter)
        organizer = organizer or make_user(f"organizer{n}@example.com", role=UserRole.ORGANIZER)
        category = category or make_category()
        status = EventStatus(status)
        start = overrides.pop("start_datetime", datetime.now(UTC) + timedelta(days=30))
        end = overrides.pop("end_datetime", start + timedelta(hours=3))

        values: dict[str, object] = {
            "organizer_id": organizer.id,
            "category_id": category.id,
            "title": f"Event {n}",
            "slug": f"event-{n}",
            "description": "A test event",
            "venue_name": "Test Hall",
            "address": "1 Test Street",
            "city": "Rajkot",
            "state": "Gujarat",
            "country": "India",
            "start_datetime": start,
            "end_datetime": end,
            "status": status,
        }
        # Satisfy the database rules for statuses that require extra fields.
        if status == EventStatus.PUBLISHED:
            values["published_at"] = datetime.now(UTC)
        if status == EventStatus.REJECTED:
            values["rejection_reason"] = "Incomplete details"
        values.update(overrides)

        with SessionLocal() as db:
            event = Event(**values)
            db.add(event)
            db.commit()
            return event

    return _make

@dataclass
class Account:
    user: User
    headers: dict[str, str]


@pytest.fixture
def make_account(make_user: Callable[..., User], login: Callable[..., Response]) -> Callable[..., Account]:
    def _make(email: str, role: UserRole = UserRole.ORGANIZER) -> Account:
        user = make_user(email, role=role)
        token = login(email).json()["access_token"]
        return Account(user, {"Authorization": f"Bearer {token}"})

    return _make


@pytest.fixture
def org(make_account) -> Account:
    return make_account("org@example.com", UserRole.ORGANIZER)


@pytest.fixture
def other_org(make_account) -> Account:
    return make_account("other@example.com", UserRole.ORGANIZER)


@pytest.fixture
def admin(make_account) -> Account:
    return make_account("boss@example.com", UserRole.ADMIN)


@pytest.fixture
def customer(make_account) -> Account:
    return make_account("cust@example.com", UserRole.CUSTOMER)

@pytest.fixture
def make_ticket_type(clean_db: None, make_event: Callable[..., Event]) -> Callable[..., TicketType]:
    """Insert a ticket type directly, with any counters (the API can't set them)."""
    counter = itertools.count(1)

    def _make(event: Event | None = None, **overrides: object) -> TicketType:
        n = next(counter)
        event = event or make_event(status=EventStatus.PUBLISHED)
        values: dict[str, object] = {
            "event_id": event.id,
            "name": f"Ticket {n}",
            "price_paise": 50_000,
            "quantity_total": 100,
        }
        values.update(overrides)
        with SessionLocal() as db:
            ticket_type = TicketType(**values)
            db.add(ticket_type)
            db.commit()
            return ticket_type

    return _make

@pytest.fixture
def make_booking(
    clean_db: None, make_user: Callable[..., User], make_ticket_type: Callable[..., TicketType]
) -> Callable[..., Booking]:
    """Insert a booking directly. NOTE: this does NOT touch ticket-type inventory counters.
    Tests that need consistent inventory must set counters on make_ticket_type themselves."""
    counter = itertools.count(1)

    def _make(
        customer: User | None = None,
        items: list[tuple[TicketType, int]] | None = None,
        status: BookingStatus | str = BookingStatus.PENDING,
        **overrides: object,
    ) -> Booking:
        n = next(counter)
        customer = customer or make_user(f"buyer{n}@example.com", role=UserRole.CUSTOMER)
        items = items or [(make_ticket_type(), 1)]
        status = BookingStatus(status)
        now = datetime.now(UTC)

        values: dict[str, object] = {
            "reference": f"EVT-TEST{n:04d}",
            "customer_id": customer.id,
            "event_id": items[0][0].event_id,
            "status": status,
            "total_paise": sum(tt.price_paise * qty for tt, qty in items),
            "expires_at": now + timedelta(minutes=15),
        }
        if status == BookingStatus.CONFIRMED:
            values["confirmed_at"] = now
        if status == BookingStatus.CANCELLED:
            values["cancelled_at"] = now
        if status == BookingStatus.EXPIRED:
            values["expired_at"] = now
        values.update(overrides)

        with SessionLocal() as db:
            booking = Booking(
                **values,
                items=[
                    BookingItem(
                        ticket_type_id=tt.id,
                        quantity=qty,
                        unit_price_paise=tt.price_paise,
                        line_total_paise=tt.price_paise * qty,
                    )
                    for tt, qty in items
                ],
            )
            db.add(booking)
            db.commit()
            return booking

    return _make

@pytest.fixture
def other_customer(make_account) -> Account:
    return make_account("cust2@example.com", UserRole.CUSTOMER)


@pytest.fixture
def make_payment(clean_db: None, make_booking: Callable[..., Booking]) -> Callable[..., Payment]:
    """Insert a payment directly with ANY status, filling the fields that status requires."""
    counter = itertools.count(1)

    def _make(
        booking: Booking | None = None,
        status: PaymentStatus | str = PaymentStatus.INITIATED,
        **overrides: object,
    ) -> Payment:
        n = next(counter)
        booking = booking or make_booking()
        status = PaymentStatus(status)

        values: dict[str, object] = {
            "booking_id": booking.id,
            "customer_id": booking.customer_id,
            "amount_paise": booking.total_paise or 100,
            "status": status,
        }
        if status in {PaymentStatus.CREATED, PaymentStatus.CAPTURED, PaymentStatus.REFUNDED}:
            values["provider_order_id"] = f"order_TEST{n:010d}"
        if status in {PaymentStatus.CAPTURED, PaymentStatus.REFUNDED}:
            values["provider_payment_id"] = f"pay_TEST{n:010d}"
            values["captured_at"] = datetime.now(UTC)
        values.update(overrides)

        with SessionLocal() as db:
            payment = Payment(**values)
            db.add(payment)
            db.commit()
            return payment

    return _make


@pytest.fixture
def make_refund(clean_db: None, make_payment: Callable[..., Payment]) -> Callable[..., Refund]:
    counter = itertools.count(1)

    def _make(
        payment: Payment | None = None,
        status: RefundStatus | str = RefundStatus.PENDING,
        reason: RefundReason | str = RefundReason.CUSTOMER_CANCEL,
        **overrides: object,
    ) -> Refund:
        n = next(counter)
        payment = payment or make_payment(status=PaymentStatus.CAPTURED)
        status = RefundStatus(status)

        values: dict[str, object] = {
            "payment_id": payment.id,
            "amount_paise": payment.amount_paise,
            "reason": RefundReason(reason),
            "status": status,
        }
        if status == RefundStatus.PROCESSED:
            values["provider_refund_id"] = f"rfnd_TEST{n:010d}"
            values["processed_at"] = datetime.now(UTC)
        if status == RefundStatus.FAILED:
            values["failure_reason"] = "Simulated gateway error"
        values.update(overrides)

        with SessionLocal() as db:
            refund = Refund(**values)
            db.add(refund)
            db.commit()
            return refund

    return _make

class FakeGateway:
    """Stands in for Razorpay. Refunds default to 'pending', like a real, still-processing refund."""

    def __init__(self) -> None:
        self.orders: list[dict] = []
        self.error: Exception | None = None
        self.fetch_error: Exception | None = None
        self.fetch_calls: list[str] = []
        self.payments: dict[str, GatewayPayment] = {}
        self.refunds: list[dict] = []
        self.refund_calls = 0
        self.refund_error: Exception | None = None
        self.refund_status = "pending"
        self.refund_delay = 0.0
        self.delay: float = 0.0
        self._counter = itertools.count(1)
        self._refund_counter = itertools.count(1)
        self.during_create_order = None  # callable run while the request is inside the Razorpay call

    def create_order(self, *, amount_paise: int, receipt: str, notes: dict[str, str]) -> GatewayOrder:
        if self.delay:
            time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        self.orders.append({"amount_paise": amount_paise, "receipt": receipt, "notes": notes})
        order = GatewayOrder(order_id=f"order_FAKE{next(self._counter):08d}", amount_paise=amount_paise, currency="INR")
        if self.during_create_order is not None:
            self.during_create_order()  # runs with NO locks held, like a real slow network call
        return order

    def add_payment(self, payment_id: str, order_id: str, amount_paise: int, status: str = "captured", currency: str = "INR") -> None:
        self.payments[payment_id] = GatewayPayment(payment_id, order_id, amount_paise, currency, status)

    def fetch_payment(self, payment_id: str) -> GatewayPayment:
        self.fetch_calls.append(payment_id)
        if self.fetch_error is not None:
            raise self.fetch_error
        if payment_id not in self.payments:
            raise GatewayRejectedError("unknown payment")
        return self.payments[payment_id]

    def create_refund(self, *, payment_id: str, amount_paise: int, receipt: str, notes: dict[str, str]) -> GatewayRefund:
        self.refund_calls += 1
        if self.refund_delay:
            time.sleep(self.refund_delay)
        if self.refund_error is not None:
            raise self.refund_error
        self.refunds.append({"payment_id": payment_id, "amount_paise": amount_paise, "receipt": receipt, "notes": notes})
        return GatewayRefund(f"rfnd_FAKE{next(self._refund_counter):08d}", amount_paise, self.refund_status)


@pytest.fixture(autouse=True)
def no_real_http_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Razorpay SDK uses `requests`. Block it so no test can ever reach the real API."""

    def blocked(*args, **kwargs):
        raise AssertionError("A test tried to make a real network call through `requests`")

    monkeypatch.setattr(requests.Session, "request", blocked)
    
@pytest.fixture
def fake_gateway(monkeypatch):
    gateway = FakeGateway()

    # Preserve the original function used by FastAPI's Depends().
    original_get_gateway = payment_gateway.get_gateway

    # Support direct callers.
    monkeypatch.setattr(
        payment_gateway,
        "get_gateway",
        lambda: gateway,
    )

    # Support FastAPI dependency injection.
    monkeypatch.setitem(
        app.dependency_overrides,
        original_get_gateway,
        lambda: gateway,
    )

    return gateway

@pytest.fixture
def make_ticket(clean_db: None, make_booking: Callable[..., Booking]) -> Callable[..., Ticket]:
    """Insert one ticket row directly (no services involved). Builds a confirmed booking
    unless one is passed. The token hash is derived from `token` so tests can reuse it."""
    import hashlib

    from app.models.ticket import Ticket, TicketStatus

    counter = itertools.count(1)

    def _make(booking: Booking | None = None, token: str | None = None, **overrides: object) -> Ticket:
        n = next(counter)
        booking = booking or make_booking(status=BookingStatus.CONFIRMED)
        item = booking.items[0]
        values: dict[str, object] = {
            "booking_id": booking.id,
            "booking_item_id": item.id,
            "ticket_type_id": item.ticket_type_id,
            "event_id": booking.event_id,
            "customer_id": booking.customer_id,
            "ticket_code": f"TKT-TEST{n:06d}",
            "sequence_no": n,
            "qr_token_hash": hashlib.sha256((token or f"test-token-{n}").encode()).hexdigest(),
        }
        values.update(overrides)
        with SessionLocal() as db:
            ticket = Ticket(**values)
            db.add(ticket)
            db.commit()
            return ticket

    return _make

@pytest.fixture(autouse=True)
def _checkin_always_open(monkeypatch):
    """Test events start weeks ahead; only the window tests use the real limit."""
    monkeypatch.setattr(get_settings(), "checkin_opens_hours_before", 100_000)