from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event as sa_event

from app.database.session import engine
from app.models.booking import BookingStatus
from app.models.event import EventStatus
from app.models.payment import PaymentStatus, RefundReason, RefundStatus
from app.models.ticket import TicketStatus

BASE = "/api/v1/organizer/analytics"
ENDPOINTS = ["overview", "revenue", "bookings", "events", "ticket-sales", "check-ins"]


@pytest.fixture
def sale(make_event, make_ticket_type, make_booking, make_payment, org):
    """One event with one ticket type at 500.00. Returns a function that adds a paid booking."""
    event = make_event(organizer=org.user, status=EventStatus.PUBLISHED)
    ticket_type = make_ticket_type(event=event, price_paise=50_000, quantity_sold=3)

    def _sell(quantity=1, *, status=BookingStatus.CONFIRMED, payment=PaymentStatus.CAPTURED,
              paid_at=None):
        extra = {}
        if status == BookingStatus.CANCELLED:
            extra["confirmed_at"] = datetime.now(UTC)  # it was confirmed before
        booking = make_booking(items=[(ticket_type, quantity)], status=status, **extra)
        overrides = {"captured_at": paid_at} if paid_at else {}
        return booking, make_payment(booking=booking, status=payment, **overrides)

    _sell.event, _sell.ticket_type = event, ticket_type
    return _sell


def get(client, account, path, **params):
    response = client.get(f"{BASE}/{path}", headers=account.headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_revenue_counts_only_money_that_bought_something(client, org, sale, make_refund):
    sale(2)  # 1000.00 kept
    _, refunded = sale(1, status=BookingStatus.CANCELLED, payment=PaymentStatus.REFUNDED)
    make_refund(payment=refunded, status=RefundStatus.PROCESSED)  # 500 in, 500 out
    _, waiting = sale(1, status=BookingStatus.CANCELLED)
    make_refund(payment=waiting)  # 500 in, refund not done yet
    sale(1, status=BookingStatus.PENDING, payment=PaymentStatus.CREATED)  # not paid
    sale(1, status=BookingStatus.PENDING, payment=PaymentStatus.FAILED)
    _, late = sale(1, status=BookingStatus.EXPIRED)  # paid too late
    make_refund(payment=late, status=RefundStatus.PROCESSED, reason=RefundReason.LATE_PAYMENT)

    data = get(client, org, "overview")

    assert data["revenue"] == {"gross_paise": 200_000, "refunded_paise": 50_000, "net_paise": 150_000}
    assert data["pending_refunds_paise"] == 50_000
    assert data["total_bookings"] == 6 and data["confirmed_bookings"] == 1
    assert data["tickets_sold"] == 2

    report = get(client, org, "revenue")
    assert report["totals"] == data["revenue"]
    assert sum(p["net_paise"] for p in report["trend"]) == 150_000
    assert report["by_event"][0]["net_paise"] == 150_000
    assert report["by_ticket_type"][0]["net_paise"] == 150_000


def test_days_follow_the_requested_time_zone(client, org, sale):
    sale(paid_at=datetime(2026, 3, 31, 20, 0, tzinfo=UTC))  # already 1 April in India

    april = {"date_from": "2026-04-01", "date_to": "2026-04-02"}
    india = get(client, org, "revenue", **april)
    assert [p["gross_paise"] for p in india["trend"]] == [50_000, 0]
    assert get(client, org, "revenue", timezone="UTC", **april)["totals"]["gross_paise"] == 0

    monthly = get(client, org, "revenue", group_by="month",
                  date_from="2026-03-01", date_to="2026-04-30")
    assert [(p["period"], p["gross_paise"]) for p in monthly["trend"]] == [
        ("2026-03-01", 0), ("2026-04-01", 50_000)
    ]


def test_booking_conversion_ignores_bookings_still_pending(client, org, sale):
    sale()
    sale(status=BookingStatus.CANCELLED)
    sale(status=BookingStatus.EXPIRED, payment=PaymentStatus.CANCELLED)
    sale(status=BookingStatus.PENDING, payment=PaymentStatus.CREATED)

    data = get(client, org, "bookings")

    assert (data["total"], data["pending"], data["confirmed"]) == (4, 1, 1)
    assert data["conversion_percent"] == 66.67
    assert len(data["trend"]) == 30
    assert sum(p["created"] for p in data["trend"]) == 4


def test_tickets_events_and_check_ins(client, org, sale, make_ticket):
    booking, _ = sale(1)
    make_ticket(booking=booking, status=TicketStatus.CHECKED_IN,
                checked_in_at=datetime.now(UTC), checked_in_by_id=org.user.id)
    second, _ = sale(1)
    make_ticket(booking=second)

    assert get(client, org, "ticket-sales")["items"][0]["available"] == 97
    row = get(client, org, "events")["items"][0]
    assert (row["tickets_sold"], row["checked_in"], row["net_revenue_paise"]) == (3, 1, 100_000)
    assert get(client, org, "check-ins")["totals"] == {
        "issued": 2, "checked_in": 1, "not_checked_in": 1, "check_in_percent": 50.0
    }


def test_organizers_see_only_their_own_data(client, org, other_org, sale):
    sale()
    other = get(client, other_org, "overview")
    assert other["total_events"] == 0 and other["revenue"]["gross_paise"] == 0
    for path in ["events", "ticket-sales", "check-ins"]:
        assert get(client, other_org, path)["total"] == 0
    for path in ["overview", "revenue", "bookings", "ticket-sales", "check-ins"]:
        response = client.get(
            f"{BASE}/{path}", headers=other_org.headers, params={"event_id": sale.event.id}
        )
        assert response.status_code == 404


@pytest.mark.parametrize("path", ENDPOINTS)
def test_only_organizers_may_call(client, customer, admin, path):
    assert client.get(f"{BASE}/{path}").status_code == 401
    assert client.get(f"{BASE}/{path}", headers=customer.headers).status_code == 403
    assert client.get(f"{BASE}/{path}", headers=admin.headers).status_code == 403


@pytest.mark.parametrize("path", ENDPOINTS)
def test_empty_data(client, org, path):
    data = get(client, org, path)
    assert data.get("conversion_percent") is None
    assert not data.get("items")


@pytest.mark.parametrize(
    "params",
    [
        {"date_from": "2026-02-01", "date_to": "2026-01-01"},
        {"date_from": "2020-01-01", "date_to": "2026-01-01"},
        {"timezone": "Mars/Base"},
        {"group_by": "week"},
    ],
)
def test_bad_filters_are_rejected(client, org, params):
    assert client.get(f"{BASE}/revenue", headers=org.headers, params=params).status_code == 422


def test_query_count_does_not_grow_with_events(client, org, make_event, make_ticket_type):
    def queries() -> int:
        seen = []
        listener = lambda *args: seen.append(1)  # noqa: E731
        sa_event.listen(engine, "before_cursor_execute", listener)
        try:
            get(client, org, "events")
        finally:
            sa_event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    make_ticket_type(event=make_event(organizer=org.user))
    one = queries()
    for _ in range(4):
        make_ticket_type(event=make_event(organizer=org.user))
    assert queries() == one