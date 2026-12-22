"""Turns an email type plus plain data into subject, text and HTML.

Each email is described once below and rendered through one HTML and one text layout,
so the two versions can never say different things."""
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from app.services.email_provider import Attachment, OutgoingEmail

_TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "templates" / "email"

_layouts = Environment(
    loader=FileSystemLoader(_TEMPLATE_DIR),
    autoescape=select_autoescape(["html"]),  # names and titles are user input
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)
# For the one-line strings below. No escaping here: the HTML layout escapes the result.
_strings = Environment(autoescape=False, undefined=StrictUndefined)


class EmailType(StrEnum):
    WELCOME = "welcome"
    BOOKING_CONFIRMED = "booking_confirmed"  # payment, confirmation and tickets in one email
    PAYMENT_FAILED = "payment_failed"
    BOOKING_CANCELLED = "booking_cancelled"
    REFUND_UPDATE = "refund_update"
    EVENT_REMINDER = "event_reminder"
    EVENT_RESCHEDULED = "event_rescheduled"
    EVENT_SUBMITTED = "event_submitted"
    EVENT_APPROVED = "event_approved"
    EVENT_REJECTED = "event_rejected"
    EVENT_CANCELLED = "event_cancelled"
    ORGANIZER_NEW_BOOKING = "organizer_new_booking"
    ADMIN_ALERT = "admin_alert"


@dataclass(frozen=True)
class _Spec:
    subject: str
    paragraphs: tuple[str, ...]
    details: tuple[tuple[str, str], ...] = ()  # (label, context key)


_EVENT = (("Event", "event_title"),)
_WHEN_WHERE = (*_EVENT, ("Starts", "starts_at"), ("Venue", "venue"))
_BOOKING = (("Booking reference", "booking_reference"),)

SPECS: dict[EmailType, _Spec] = {
    EmailType.WELCOME: _Spec(
        "Welcome to Eventora",
        ("Your account is ready. You can now browse events and book tickets.",),
    ),
    EmailType.BOOKING_CONFIRMED: _Spec(
        "Booking confirmed: {{ event_title }}",
        (
            "Your booking is confirmed and your tickets have been issued.",
            "Show the QR code on each ticket at the entrance. Do not share it.",
        ),
        (*_BOOKING, *_WHEN_WHERE, ("Tickets", "ticket_count"), ("Total", "total")),
    ),
    EmailType.PAYMENT_FAILED: _Spec(
        "Payment failed: {{ event_title }}",
        ("Your payment did not go through. You can try again while your tickets are still held.",),
        (*_BOOKING, *_EVENT, ("Amount", "total")),
    ),
    EmailType.BOOKING_CANCELLED: _Spec(
        "Booking cancelled: {{ event_title }}",
        ("Your booking has been cancelled and its tickets are no longer valid.",),
        (*_BOOKING, *_EVENT),
    ),
    EmailType.REFUND_UPDATE: _Spec(
        "Refund {{ refund_status }}: {{ booking_reference }}",
        ("The status of your refund is now: {{ refund_status }}.",),
        (*_BOOKING, ("Amount", "total")),
    ),
    EmailType.EVENT_REMINDER: _Spec(
        "Reminder: {{ event_title }}",
        ("Your event is coming up. Please bring your tickets.",),
        (*_BOOKING, *_WHEN_WHERE),
    ),
    EmailType.EVENT_RESCHEDULED: _Spec(
        "New time: {{ event_title }}",
            (
            "The time of this event has changed. The new details are below.",
            "If you cannot attend, you can cancel your booking before the event starts.",
        ),
        (*_BOOKING, *_WHEN_WHERE),
    ),
    EmailType.EVENT_SUBMITTED: _Spec(
        "Submitted for approval: {{ event_title }}",
        ("Your event is waiting for an administrator to review it.",),
        _EVENT,
    ),
    EmailType.EVENT_APPROVED: _Spec(
        "Approved: {{ event_title }}",
        ("Your event is approved and now open for booking.",),
        _WHEN_WHERE,
    ),
    EmailType.EVENT_REJECTED: _Spec(
        "Not approved: {{ event_title }}",
        ("Your event was not approved. You can edit it and submit it again.",),
        (*_EVENT, ("Reason", "reason")),
    ),
    EmailType.EVENT_CANCELLED: _Spec(
        "Event cancelled: {{ event_title }}",
        ("This event has been cancelled. Its bookings are cancelled too.",),
        _EVENT,
    ),
    EmailType.ORGANIZER_NEW_BOOKING: _Spec(
        "New booking: {{ event_title }}",
        ("You have a new confirmed booking.",),
        (*_BOOKING, *_EVENT, ("Tickets", "ticket_count")),
    ),
    EmailType.ADMIN_ALERT: _Spec("Eventora admin: {{ summary }}", ("{{ summary }}",)),
}


def format_inr(paise: int) -> str:
    """Integer arithmetic only: money never goes through a float."""
    rupees, remainder = divmod(paise, 100)
    return f"INR {rupees:,}.{remainder:02d}"


def format_event_time(moment: datetime, timezone_name: str) -> str:
    if moment.tzinfo is None:
        raise ValueError("Event times must be timezone-aware")
    local = moment.astimezone(ZoneInfo(timezone_name))
    return f"{local:%a, %d %b %Y, %H:%M} ({timezone_name})"


def build_email(
    email_type: EmailType,
    *,
    to_address: str,
    to_name: str,
    context: dict[str, object] | None = None,
    attachments: tuple[Attachment, ...] = (),
) -> OutgoingEmail:
    """A missing context value raises jinja2.UndefinedError instead of sending a blank."""
    spec = SPECS[email_type]
    context = context or {}

    def render(source: str) -> str:
        return _strings.from_string(source).render(context)

    values = {
        "name": to_name,
        "heading": " ".join(render(spec.subject).split()),
        "paragraphs": [render(p) for p in spec.paragraphs],
        "details": [(label, render("{{ " + key + " }}")) for label, key in spec.details],
    }
    return OutgoingEmail(
        to_address=to_address,
        to_name=to_name,
        subject=values["heading"],
        text_body=_layouts.get_template("layout.txt").render(values),
        html_body=_layouts.get_template("layout.html").render(values),
        attachments=attachments,
    )