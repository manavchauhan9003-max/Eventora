import pytest
from pydantic import ValidationError

from app.core.config import Settings

REQUIRED_ENV_VARS = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove DB variables from the environment so tests control all inputs."""
    for name in REQUIRED_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def make_settings(**overrides) -> Settings:
    values = {
        "postgres_user": "app_user",
        "postgres_password": "secret",
        "postgres_db": "test_db",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_defaults_are_applied() -> None:
    settings = make_settings()

    assert settings.postgres_host == "localhost"
    assert settings.postgres_port == 5432
    assert settings.environment == "development"
    assert settings.debug is False


def test_missing_required_fields_raise_validation_error() -> None:
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    missing = {error["loc"][0] for error in exc_info.value.errors()}
    assert missing == {"postgres_user", "postgres_password", "postgres_db"}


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