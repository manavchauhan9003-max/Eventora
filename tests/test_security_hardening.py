import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_security_headers(client, customer):
    public = client.get("/api/v1/events")
    assert public.headers["X-Content-Type-Options"] == "nosniff"
    assert public.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in public.headers["Content-Security-Policy"]
    assert "Cache-Control" not in public.headers
    assert "Strict-Transport-Security" not in public.headers  # production only

    private = client.get("/api/v1/auth/me", headers=customer.headers)
    assert private.headers["Cache-Control"] == "no-store"


def test_docs_keep_working_in_development(client):
    response = client.get("/docs")
    assert response.status_code == 200
    assert "Content-Security-Policy" not in response.headers


@pytest.mark.parametrize(
    "overrides",
    [
        {"debug": True},
        {"qr_signing_key": "s" * 40},
        {"rate_limit_login": "lots"},
    ],
)
def test_unsafe_settings_are_rejected(overrides):
    values = dict(
        _env_file=None, environment="production", debug=False,
        postgres_user="u", postgres_password="p", postgres_db="d",
        secret_key="s" * 40, qr_signing_key="q" * 40,
        razorpay_key_id="rzp_live_x", razorpay_key_secret="x", razorpay_webhook_secret="x",
        cors_origins="", smtp_username=None, smtp_password=None, email_enabled=False,
    )
    Settings(**values)  # the baseline is valid
    with pytest.raises(ValidationError):
        Settings(**{**values, **overrides})