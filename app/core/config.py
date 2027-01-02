from functools import lru_cache
import ipaddress
from pathlib import Path
import re
from typing import Literal
from urllib.parse import quote
from pydantic import EmailStr, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

# app/core/config.py -> parents[0]=core, [1]=app, [2]=project root
BASE_DIR = Path(__file__).resolve().parents[2]

MIN_SECRET_KEY_LENGTH = 32
_HOST_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def _normalize_and_validate_host(raw: str) -> str:
    """Validate a single ALLOWED_HOSTS entry as a hostname or IP address."""
    host = raw.strip()
    if "*" in host:
        raise ValueError("ALLOWED_HOSTS must not contain wildcard entries")
    if "%" in host:
        raise ValueError("ALLOWED_HOSTS entries must be valid hostnames or IP addresses")
    if host.startswith("[") and host.endswith("]"):
        try:
            addr = ipaddress.IPv6Address(host[1:-1])
        except ValueError:
            raise ValueError(
                "ALLOWED_HOSTS entries must be valid hostnames or IP addresses"
            ) from None
        return f"[{addr}]"
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return f"[{addr}]" if isinstance(addr, ipaddress.IPv6Address) else str(addr)
    if len(host) > 253 or host.startswith(".") or host.endswith("."):
        raise ValueError("ALLOWED_HOSTS entries must be valid hostnames or IP addresses")
    labels = host.split(".")
    if all(label.isdecimal() for label in labels):
        raise ValueError("ALLOWED_HOSTS entries must be valid hostnames or IP addresses")
    if not all(_HOST_LABEL_RE.fullmatch(label) for label in labels):
        raise ValueError("ALLOWED_HOSTS entries must be valid hostnames or IP addresses")
    return host.lower()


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

    # Connection pool, per process (the API and each worker have their own).
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=50)
    db_pool_timeout: int = Field(default=30, ge=1, le=120)

    # JWT
    secret_key: SecretStr
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = "eventora"
    access_token_expire_minutes: int = Field(default=15, ge=1, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)

    # Tickets: signs the per-ticket QR tokens (HMAC). Separate from SECRET_KEY so each can rotate alone.
    qr_signing_key: SecretStr

    # Booking engine
    booking_hold_minutes: int = Field(default=15, ge=1, le=120)
    checkin_opens_hours_before: int = Field(default=3, ge=0, le=100_000)
    booking_max_items: int = Field(default=5, ge=1, le=20)
    booking_max_quantity_per_item: int = Field(default=10, ge=1, le=100)

    # Redis (optional helper: PostgreSQL stays the source of truth)
    redis_enabled: bool = False
    redis_ssl: bool = False
    redis_host: str = "localhost"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_db: int = Field(default=0, ge=0, le=15)
    redis_password: SecretStr | None = None

    # Celery broker: the same Redis server, a different database number.
    celery_redis_db: int = Field(default=1, ge=0, le=15)

    # Hours before an event starts at which ticket holders are reminded, e.g. "168,24".
    reminder_offsets_hours: str = "24"

    # Razorpay (optional; the payment endpoints answer 503 until configured)
    razorpay_mode: Literal["test", "live"] | None = None
    razorpay_key_id: str | None = None
    razorpay_key_secret: SecretStr | None = None
    razorpay_webhook_secret: SecretStr | None = None
    razorpay_timeout_seconds: float = Field(default=10.0, ge=1, le=60)
    payment_window_minutes: int = Field(default=15, ge=1, le=120)

    # Email (SMTP). Disabled by default, so nothing is sent until you opt in.
    # Email
    email_enabled: bool = False
    email_provider: Literal["smtp", "brevo_api"] = "smtp"
    frontend_base_url: str = "http://localhost:5173"

    # Send queued emails from the API process (for hosts without a Celery worker)
    email_dispatch_in_api: bool = False

    # Banner images in Supabase Storage (local disk when unset)
    supabase_url: str | None = None
    supabase_secret_key: SecretStr | None = None
    supabase_bucket: str = "event-banners"

    # SMTP
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_security: Literal["none", "starttls", "ssl"] = "none"
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_timeout_seconds: float = Field(default=10.0, ge=1, le=60)

    # Brevo
    brevo_api_key: SecretStr | None = None

    email_from_address: EmailStr = "no-reply@eventora.example.com"
    email_from_name: str = "Eventora"

    # Google OpenID Connect (all optional until configured; endpoints return 503 otherwise)
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None
    google_frontend_callback_url: str | None = None
    google_oauth_timeout_seconds: float = Field(default=10.0, ge=1, le=60)

    # Logging. "auto" means JSON in production and readable text elsewhere.
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["auto", "json", "text"] = "auto"

    # Rate limits, written as "requests/seconds".
    rate_limit_enabled: bool = True
    rate_limit_login: str = "5/60"  # per address and email
    rate_limit_login_ip: str = "20/60"
    rate_limit_register: str = "5/3600"
    rate_limit_set_password: str = "5/3600"  # per user
    rate_limit_token: str = "30/60"  # refresh and logout (per IP)
    rate_limit_oauth_start: str = "20/60"  # Google OAuth start (per IP)
    rate_limit_oauth_callback: str = "20/60"  # Google OAuth callback (per IP)
    rate_limit_oauth_exchange: str = "20/60"  # Google OAuth code exchange (per IP)
    rate_limit_oauth_link: str = "10/60"  # Google account linking start (per user)
    rate_limit_booking: str = "10/60"  # per user
    rate_limit_payment: str = "10/60"  # per user
    rate_limit_scan: str = "120/60"  # per staff member
    rate_limit_webhook_invalid: str = "30/60"  # badly signed webhooks only
    rate_limit_forgot_password: str = "5/3600"
    rate_limit_reset_password: str = "10/3600"
    rate_limit_resend_verification: str = "3/3600"  # per user

    # Reverse-proxy IP addresses or CIDR networks allowed to supply X-Forwarded-For.
    # Empty (default) = trust NO forwarded headers at the app layer.
    # Configure proxy trust in ONE layer only (see README.md): either Uvicorn
    # `--no-proxy-headers` + `TRUSTED_PROXY_IPS`, or Uvicorn `--forwarded-allow-ips`
    # with `TRUSTED_PROXY_IPS` left empty.
    trusted_proxy_ips: str = ""

    # Host names this API answers to, comma-separated. Empty = any.
    allowed_hosts: str = ""

    # Browser origins allowed to call the API, comma-separated. Empty = CORS disabled.
    cors_origins: str = ""



    @field_validator("secret_key")
    @classmethod
    def _secret_key_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters"
            )
        return value
    
    @field_validator("qr_signing_key")
    @classmethod
    def _qr_signing_key_long_enough(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                f"QR_SIGNING_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters"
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

    @field_validator("reminder_offsets_hours")
    @classmethod
    def _check_reminder_offsets(cls, value: str) -> str:
        parts = [part.strip() for part in value.split(",")]
        if not all(part.isdecimal() and 1 <= int(part) <= 720 for part in parts):
            raise ValueError("REMINDER_OFFSETS_HOURS must be whole hours from 1 to 720")
        return value

    @property
    def reminder_offsets(self) -> list[int]:
        """Smallest first, without duplicates."""
        return sorted({int(part) for part in self.reminder_offsets_hours.split(",")})

    @property
    def celery_broker_url(self) -> str:
        password = self.redis_password.get_secret_value() if self.redis_password else ""
        auth = f":{quote(password, safe='')}@" if password else ""
        scheme = "rediss" if self.redis_ssl else "redis"
        url = f"{scheme}://{auth}{self.redis_host}:{self.redis_port}/{self.celery_redis_db}"

        if self.redis_ssl:
            url += "?ssl_cert_reqs=required"

        return url

    @field_validator(
        "razorpay_key_id", "razorpay_key_secret", "razorpay_webhook_secret", mode="before"
    )
    @classmethod
    def _blank_means_unset(cls, value: object) -> object:
        """`RAZORPAY_KEY_ID=` in a .env file arrives as "": treat that as not set."""
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def _check_razorpay_settings(self) -> "Settings":
        key_id = self.razorpay_key_id
        key_secret = self.razorpay_key_secret
        webhook_secret = self.razorpay_webhook_secret

        if self.environment == "production":
            values = (key_id, key_secret, webhook_secret)
            if any(v is not None for v in values) and not all(v is not None for v in values):
                raise ValueError(
                    "RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, and RAZORPAY_WEBHOOK_SECRET "
                    "must all be set together in production, or all left unset"
                )
        elif (key_id is None) != (key_secret is None):
            raise ValueError("RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET must be set together")

        if key_id is not None:
            mode = self.razorpay_mode or (
                "live" if self.environment == "production" else "test"
            )
            expected = "rzp_live_" if mode == "live" else "rzp_test_"

            if not key_id.startswith(expected):
                raise ValueError(
                    f"RAZORPAY_KEY_ID must start with '{expected}' "
                    f"when RAZORPAY_MODE={mode}"
                )

        return self

    @property
    def razorpay_enabled(self) -> bool:
        return self.razorpay_key_id is not None and self.razorpay_key_secret is not None

    @field_validator("smtp_username", "smtp_password", mode="before")
    @classmethod
    def _blank_smtp_credential_means_unset(cls, value: object) -> object:
        if isinstance(value, str):
            return value if value.strip() else None
        return value

    @model_validator(mode="after")
    def _check_email_settings(self) -> "Settings":
        if (self.smtp_username is None) != (self.smtp_password is None):
            raise ValueError("SMTP_USERNAME and SMTP_PASSWORD must be set together")
        if self.email_enabled and self.email_provider == "brevo_api":
            if self.brevo_api_key is None or not self.brevo_api_key.get_secret_value().strip():
                raise ValueError("BREVO_API_KEY is required when EMAIL_PROVIDER=brevo_api")
            return self
        if not self.email_enabled or self.smtp_security != "none":
            return self
        local = self.smtp_host in {"localhost", "127.0.0.1"}
        if self.environment == "production" or (self.smtp_username and not local):
            raise ValueError("SMTP_SECURITY must be 'starttls' or 'ssl' for this SMTP setup")
        return self

    @field_validator(
        "rate_limit_login", "rate_limit_login_ip", "rate_limit_register","rate_limit_set_password", "rate_limit_token",
        "rate_limit_oauth_start", "rate_limit_oauth_callback", "rate_limit_oauth_exchange",
        "rate_limit_oauth_link",
        "rate_limit_booking", "rate_limit_payment", "rate_limit_scan",
        "rate_limit_webhook_invalid","rate_limit_forgot_password",
        "rate_limit_reset_password",
        "rate_limit_resend_verification",
    )
    @classmethod
    def _check_rate_limit(cls, value: str) -> str:
        parts = value.split("/")
        if len(parts) != 2 or not all(part.strip().isdecimal() and int(part) > 0 for part in parts):
            raise ValueError('A rate limit must look like "10/60" (requests/seconds)')
        return value

    def rate_limit(self, bucket: str) -> tuple[int, int]:
        count, seconds = getattr(self, f"rate_limit_{bucket}").split("/")
        return int(count), int(seconds)

    @field_validator("trusted_proxy_ips")
    @classmethod
    def _validate_trusted_proxy_ips(cls, value: str) -> str:
        entries: list[str] = []
        for raw in (part.strip() for part in value.split(",") if part.strip()):
            if "*" in raw or "%" in raw:
                raise ValueError("TRUSTED_PROXY_IPS must contain explicit IP addresses or CIDR networks")
            try:
                network = ipaddress.ip_network(raw, strict=False)
            except ValueError:
                raise ValueError("TRUSTED_PROXY_IPS entries must be valid IP addresses or CIDR networks") from None
            if network.prefixlen == 0:
                raise ValueError("TRUSTED_PROXY_IPS must not trust all IP addresses (/0)")
            entries.append(str(network))
        return ",".join(entries)

    @property
    def trusted_proxy_networks(self) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
        return tuple(
            ipaddress.ip_network(part, strict=False)
            for part in self.trusted_proxy_ips.split(",")
            if part
        )

    @field_validator("allowed_hosts")
    @classmethod
    def _allowed_hosts_are_valid(cls, value: str) -> str:
        hosts = [
            _normalize_and_validate_host(part)
            for part in value.split(",")
            if part.strip()
        ]
        return ",".join(hosts)

    @property
    def allowed_host_list(self) -> list[str]:
        return [part for part in self.allowed_hosts.split(",") if part]

    @model_validator(mode="after")
    def _check_production_safety(self) -> "Settings":
        if self.environment == "production":
            if self.debug:
                raise ValueError("DEBUG must be false in production")
            if self.secret_key.get_secret_value() == self.qr_signing_key.get_secret_value():
                raise ValueError("SECRET_KEY and QR_SIGNING_KEY must be different")
            if not self.allowed_host_list:
                raise ValueError("ALLOWED_HOSTS must be set in production")
        return self
    @field_validator("cors_origins")
    @classmethod
    def _cors_origins_are_explicit(cls, value: str) -> str:
        for origin in (part.strip() for part in value.split(",") if part.strip()):
            if origin == "*" or not origin.startswith(("http://", "https://")):
                raise ValueError("CORS_ORIGINS must be explicit http(s) origins, never '*'")
        return value

    @model_validator(mode="after")
    def _cors_must_be_https_in_production(self) -> "Settings":
        if self.environment == "production" and any(o.startswith("http://") for o in self.cors_origin_list):
            raise ValueError("CORS_ORIGINS must use https in production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [part.strip().rstrip("/") for part in self.cors_origins.split(",") if part.strip()]

    @field_validator(
        "google_client_id",
        "google_client_secret",
        "google_redirect_uri",
        "google_frontend_callback_url",
        mode="before",
    )
    @classmethod
    def _blank_google_means_unset(cls, value: object) -> object:
        """`GOOGLE_CLIENT_ID=` in a .env file arrives as "": treat that as not set."""
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def _check_google_oauth_settings(self) -> "Settings":
        values = (
            self.google_client_id,
            self.google_client_secret,
            self.google_redirect_uri,
            self.google_frontend_callback_url,
        )
        if any(v is not None for v in values) and not all(v is not None for v in values):
            raise ValueError(
                "GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REDIRECT_URI, and "
                "GOOGLE_FRONTEND_CALLBACK_URL must be set together"
            )
        for name, url in (
            ("GOOGLE_REDIRECT_URI", self.google_redirect_uri),
            ("GOOGLE_FRONTEND_CALLBACK_URL", self.google_frontend_callback_url),
        ):
            if url is None:
                continue
            if not url.startswith(("http://", "https://")) or "#" in url or "*" in url:
                raise ValueError(f"{name} must be an explicit http(s) URL without fragments")
            if self.environment == "production" and not url.startswith("https://"):
                raise ValueError(f"{name} must use https in production")
        return self

    @property
    def google_oauth_enabled(self) -> bool:
        return all(
            v is not None
            for v in (
                self.google_client_id,
                self.google_client_secret,
                self.google_redirect_uri,
                self.google_frontend_callback_url,
            )
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()

