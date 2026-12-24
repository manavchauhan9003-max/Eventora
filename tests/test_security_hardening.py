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
        {"allowed_hosts": ""},
        {"allowed_hosts": "*"},
        {"allowed_hosts": "*.example.com"},
    ],
)
def test_unsafe_settings_are_rejected(overrides):
    values = dict(
        _env_file=None, environment="production", debug=False,
        postgres_user="u", postgres_password="p", postgres_db="d",
        secret_key="s" * 40, qr_signing_key="q" * 40,
        razorpay_key_id="rzp_live_x", razorpay_key_secret="x", razorpay_webhook_secret="x",
        allowed_hosts="api.example.com",
        cors_origins="", smtp_username=None, smtp_password=None, email_enabled=False,
    )
    Settings(**values)  # the baseline is valid
    with pytest.raises(ValidationError):
        Settings(**{**values, **overrides})


def test_production_app_rejects_disallowed_hosts_and_accepts_allowed_hosts():
    import os
    import subprocess
    import sys

    base_env = {
        **os.environ,
        "ENVIRONMENT": "production",
        "DEBUG": "false",
        "POSTGRES_USER": "u",
        "POSTGRES_PASSWORD": "p",
        "POSTGRES_DB": "d",
        "SECRET_KEY": "s" * 40,
        "QR_SIGNING_KEY": "q" * 40,
        "RAZORPAY_KEY_ID": "rzp_live_x",
        "RAZORPAY_KEY_SECRET": "x",
        "RAZORPAY_WEBHOOK_SECRET": "x",
        "CORS_ORIGINS": "",
        "EMAIL_ENABLED": "false",
        "SMTP_USERNAME": "",
        "SMTP_PASSWORD": "",
        "GOOGLE_CLIENT_ID": "",
        "GOOGLE_CLIENT_SECRET": "",
        "GOOGLE_REDIRECT_URI": "",
        "GOOGLE_FRONTEND_CALLBACK_URL": "",
        "ALLOWED_HOSTS": "api.example.com,::1",
    }
    script = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "from starlette.middleware.trustedhost import TrustedHostMiddleware\n"
        "assert any(m.cls is TrustedHostMiddleware for m in app.user_middleware)\n"
        "c = TestClient(app, raise_server_exceptions=False)\n"
        "r_bad = c.get('/health', headers={'host': 'evil.example.com'})\n"
        "assert r_bad.status_code == 400, r_bad.status_code\n"
        "assert r_bad.headers.get('x-content-type-options') == 'nosniff'\n"
        "r_ok = c.get('/health', headers={'host': 'api.example.com'})\n"
        "assert r_ok.status_code == 200, r_ok.status_code\n"
        "r_port = c.get('/health', headers={'host': 'api.example.com:8443'})\n"
        "assert r_port.status_code == 200, r_port.status_code\n"
        "r_ipv6 = c.get('/health', headers={'host': '[::1]:8000'})\n"
        "assert r_ipv6.status_code == 200, r_ipv6.status_code\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        env=base_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"

    # Missing/empty ALLOWED_HOSTS fails startup in production.
    missing_env = {**base_env, "ALLOWED_HOSTS": ""}
    fail_proc = subprocess.run(
        [sys.executable, "-c", "import app.main"],
        env=missing_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert fail_proc.returncode != 0
    assert "ALLOWED_HOSTS must be set in production" in fail_proc.stderr