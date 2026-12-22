import pytest

from app.models.booking import BookingStatus
from app.models.event import EventStatus
from app.models.payment import PaymentStatus, RefundReason, RefundStatus
from app.models.user import UserRole

BASE = "/api/v1/admin/analytics"
ENDPOINTS = ["overview", "users", "events", "revenue", "bookings"]


def get(client, account, path, **params):
    response = client.get(f"{BASE}/{path}", headers=account.headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_users_are_counted_without_exposing_them(client, admin, make_user):
    make_user("secret.person@example.com", role=UserRole.CUSTOMER)
    make_user("gone@example.com", role=UserRole.ORGANIZER, is_active=False)

    data = get(client, admin, "users")

    assert (data["total"], data["active"], data["inactive"]) == (3, 2, 1)
    assert data["by_role"] == {"customer": 1, "organizer": 1, "admin": 1}
    assert sum(p["count"] for p in data["registrations"]) == 3
    assert "secret.person" not in str(data)


def test_admin_sees_every_organizer(client, admin, make_event):
    make_event(status=EventStatus.PUBLISHED)
    make_event()

    data = get(client, admin, "events")

    assert data["total"] == 2
    assert data["by_status"]["published"] == 1 and data["by_status"]["draft"] == 1
    assert data["by_status"]["cancelled"] == 0


def test_late_payments_are_volume_but_not_revenue(
    client, admin, make_booking, make_payment, make_refund
):
    paid = make_booking(status=BookingStatus.CONFIRMED)
    make_payment(booking=paid, status=PaymentStatus.CAPTURED)
    late = make_booking(status=BookingStatus.EXPIRED)
    payment = make_payment(booking=late, status=PaymentStatus.CAPTURED)
    make_refund(payment=payment, status=RefundStatus.PROCESSED, reason=RefundReason.LATE_PAYMENT)

    data = get(client, admin, "overview")

    assert data["payments"] == {"count": 2, "amount_paise": 100_000}
    assert data["refunds"] == {"count": 1, "amount_paise": 50_000}
    assert data["revenue"] == {"gross_paise": 50_000, "refunded_paise": 0, "net_paise": 50_000}
    assert data["total_bookings"] == 2 and data["confirmed_bookings"] == 1
    report = get(client, admin, "revenue")
    assert report["totals"] == data["revenue"] and report["payments"] == data["payments"]
    assert get(client, admin, "bookings")["total"] == 2


@pytest.mark.parametrize("path", ENDPOINTS)
def test_only_admins_may_call(client, customer, org, path):
    assert client.get(f"{BASE}/{path}").status_code == 401
    assert client.get(f"{BASE}/{path}", headers=customer.headers).status_code == 403
    assert client.get(f"{BASE}/{path}", headers=org.headers).status_code == 403


@pytest.mark.parametrize("path", ENDPOINTS)
def test_empty_platform(client, admin, path):
    get(client, admin, path)