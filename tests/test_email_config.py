import pytest
from pydantic import ValidationError

from app.core.config import Settings

BASE = dict(
    postgres_user="u", postgres_password="p", postgres_db="d",
    secret_key="k" * 40, qr_signing_key="q" * 40,
)


def make(**overrides) -> Settings:
    return Settings(_env_file=None, **{**BASE, "environment": "development", **overrides})


def test_blank_credentials_mean_unset():
    settings = make(smtp_username="", smtp_password="  ")
    assert settings.smtp_username is None and settings.smtp_password is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"smtp_username": "only-user"},
        {"email_enabled": True, "smtp_host": "smtp.example.com", "smtp_security": "none",
         "smtp_username": "u", "smtp_password": "p"},
        {"email_from_address": "not-an-email"},
    ],
)
def test_unsafe_or_incomplete_settings_are_rejected(overrides):
    with pytest.raises(ValidationError):
        make(**overrides)


def test_password_is_not_shown_in_repr():
    settings = make(smtp_username="u", smtp_password="hunter2-secret")
    assert "hunter2-secret" not in repr(settings)