import pytest
from pydantic import ValidationError

from app.core.config import Settings

REQUIRED_ENV_VARS = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "SECRET_KEY")
OPTIONAL_ENV_VARS = (
    "ACCESS_TOKEN_EXPIRE_MINUTES", "JWT_ISSUER", "JWT_ALGORITHM", "ENVIRONMENT",
    "BOOKING_HOLD_MINUTES", "BOOKING_MAX_ITEMS", "BOOKING_MAX_QUANTITY_PER_ITEM",
    "REDIS_ENABLED", "REDIS_HOST", "REDIS_PORT", "REDIS_DB", "REDIS_PASSWORD",
)
VALID_SECRET = "k" * 40


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove relevant variables from the environment so tests control all inputs."""
    for name in REQUIRED_ENV_VARS + OPTIONAL_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def make_settings(**overrides) -> Settings:
    values = {
        "postgres_user": "app_user",
        "postgres_password": "secret",
        "postgres_db": "test_db",
        "secret_key": VALID_SECRET,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_defaults_are_applied() -> None:
    settings = make_settings()

    assert settings.postgres_host == "localhost"
    assert settings.postgres_port == 5432
    assert settings.environment == "development"
    assert settings.debug is False
    assert settings.jwt_algorithm == "HS256"
    assert settings.access_token_expire_minutes == 15


def test_missing_required_fields_raise_validation_error() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    missing = {error["loc"][0] for error in exc_info.value.errors()}
    assert missing == {"postgres_user", "postgres_password", "postgres_db", "secret_key"}


def test_invalid_environment_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(environment="prodution")


@pytest.mark.parametrize("port", [0, 70000])
def test_port_out_of_range_is_rejected(port: int) -> None:
    with pytest.raises(ValidationError):
        make_settings(postgres_port=port)


def test_password_is_masked_in_repr_and_url() -> None:
    settings = make_settings(postgres_password="s3cret-value")

    assert "s3cret-value" not in repr(settings)
    assert "s3cret-value" not in settings.database_url.render_as_string()


def test_database_url_escapes_special_characters() -> None:
    settings = make_settings(postgres_password="p@ss/word")

    url = settings.database_url.render_as_string(hide_password=False)

    assert url.startswith("postgresql+psycopg://")
    assert "p%40ss%2Fword" in url


def test_short_secret_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(secret_key="too-short")


def test_secret_key_is_masked_in_repr() -> None:
    settings = make_settings(secret_key="unique-secret-marker-" + "z" * 20)

    assert "unique-secret-marker" not in repr(settings)


@pytest.mark.parametrize("minutes", [0, 1441])
def test_access_token_lifetime_out_of_range_is_rejected(minutes: int) -> None:
    with pytest.raises(ValidationError):
        make_settings(access_token_expire_minutes=minutes)


def test_booking_and_redis_defaults() -> None:
    settings = make_settings()

    assert settings.booking_hold_minutes == 15
    assert settings.booking_max_items == 5
    assert settings.booking_max_quantity_per_item == 10
    assert settings.redis_enabled is False
    assert settings.redis_db == 0
    assert settings.redis_password is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("booking_hold_minutes", 0),
        ("booking_hold_minutes", 121),
        ("booking_max_items", 0),
        ("booking_max_quantity_per_item", 0),
        ("redis_port", 0),
        ("redis_db", 16),
    ],
)
def test_booking_and_redis_bounds_are_enforced(field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{field: value})


def test_redis_password_is_masked() -> None:
    settings = make_settings(redis_password="redis-secret-marker")

    assert "redis-secret-marker" not in repr(settings)