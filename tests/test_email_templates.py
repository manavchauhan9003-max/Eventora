from datetime import UTC, datetime

import pytest
from jinja2 import UndefinedError

from app.services.email_service import SPECS, EmailType, build_email, format_event_time, format_inr


def sample_context(email_type: EmailType) -> dict[str, str]:
    keys = {key for _, key in SPECS[email_type].details}
    keys |= {"event_title", "booking_reference", "refund_status", "summary"}
    return {key: f"<{key}>" for key in keys}


@pytest.mark.parametrize("email_type", list(EmailType))
def test_every_type_renders_the_same_facts_in_text_and_html(email_type):
    context = sample_context(email_type)
    result = build_email(email_type, to_address="a@example.com", to_name="Ann", context=context)
    assert result.subject and "Ann" in result.text_body and "Ann" in result.html_body
    for _, key in SPECS[email_type].details:
        assert f"<{key}>" in result.text_body
        assert f"&lt;{key}&gt;" in result.html_body


def test_user_input_is_escaped_and_never_executed():
    result = build_email(
        EmailType.EVENT_APPROVED,
        to_address="a@example.com",
        to_name="<script>alert(1)</script>",
        context={"event_title": "{{ 7*7 }}", "starts_at": "x", "venue": "y"},
    )
    assert "<script>" not in result.html_body
    assert "{{ 7*7 }}" in result.subject


def test_a_missing_value_fails_loudly():
    with pytest.raises(UndefinedError):
        build_email(EmailType.BOOKING_CONFIRMED, to_address="a@example.com", to_name="Ann")


@pytest.mark.parametrize(
    ("paise", "text"), [(0, "INR 0.00"), (5, "INR 0.05"), (123_456_789, "INR 1,234,567.89")]
)
def test_money(paise, text):
    assert format_inr(paise) == text


def test_event_time_crosses_the_date_line_of_its_own_zone():
    moment = datetime(2026, 12, 31, 20, 0, tzinfo=UTC)
    assert format_event_time(moment, "Asia/Kolkata") == "Fri, 01 Jan 2027, 01:30 (Asia/Kolkata)"


def test_naive_times_are_refused():
    with pytest.raises(ValueError):
        format_event_time(datetime(2026, 1, 1), "Asia/Kolkata")