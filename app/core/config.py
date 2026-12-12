from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

# app/core/config.py -> parents[0]=core, [1]=app, [2]=project root
BASE_DIR = Path(__file__).resolve().parents[2]

MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # Validation errors must never echo submitted values (they may be secrets).
        hide_input_in_errors=True,
    )

    # Application
    app_name: str = "Eventora API"
    environment: Literal["development", "testing", "production"] = "development"
    debug: bool = False

    # PostgreSQL (no defaults for user/password/db: they must be provided)
    postgres_user: str
    postgres_password: SecretStr
    postgres_host: str = "localhost"
    postgres_port: int = Field(default=5432, ge=1, le=65535)
    postgres_db: str

    # JWT
    secret_key: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = "eventora"
    access_token_expire_minutes: int = Field(default=15, ge=1, le=1440)
    access_token_expire_minutes: int = Field(default=15, ge=1, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)

    # Booking engine
    booking_hold_minutes: int = Field(default=15, ge=1, le=120)
    booking_max_items: int = Field(default=5, ge=1, le=20)
    booking_max_quantity_per_item: int = Field(default=10, ge=1, le=100)

    # Redis (optional helper: PostgreSQL stays the source of truth)
    redis_enabled: bool = False
    redis_host: str = "localhost"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_db: int = Field(default=0, ge=0, le=15)
    redis_password: SecretStr | None = None

    @field_validator("secret_key")
    @classmethod
    def _secret_key_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters"
            )
        return value

    @property
    def database_url(self) -> URL:
        """Build the SQLAlchemy URL safely (handles special characters in the password)."""
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()