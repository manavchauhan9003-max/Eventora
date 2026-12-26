import pytest
from pydantic import ValidationError

from app.core.config import Settings

REQUIRED_ENV_VARS = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "SECRET_KEY","QR_SIGNING_KEY")
OPTIONAL_ENV_VARS = (
    "ACCESS_TOKEN_EXPIRE_MINUTES", "JWT_ISSUER", "JWT_ALGORITHM", "ENVIRONMENT",
    "BOOKING_HOLD_MINUTES", "BOOKING_MAX_ITEMS", "BOOKING_MAX_QUANTITY_PER_ITEM",
    "REDIS_ENABLED", "REDIS_HOST", "REDIS_PORT", "REDIS_DB", "REDIS_PASSWORD","REDIS_SSL",
    "RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET",
    "RAZORPAY_TIMEOUT_SECONDS", "PAYMENT_WINDOW_MINUTES","CORS_ORIGINS", "ALLOWED_HOSTS",
    "TRUSTED_PROXY_IPS",
    "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI",
    "GOOGLE_FRONTEND_CALLBACK_URL", "GOOGLE_OAUTH_TIMEOUT_SECONDS","RAZORPAY_MODE",
)
VALID_SECRET = "k" * 40
VALID_QR_KEY = "q" * 40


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
        "qr_signing_key": VALID_QR_KEY,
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
    assert missing == {"postgres_user", "postgres_password", "postgres_db", "secret_key","qr_signing_key"}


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
    assert settings.redis_ssl is False

def test_celery_broker_url_uses_redis_without_ssl_by_default() -> None:
    settings = make_settings()

    assert settings.celery_broker_url == "redis://localhost:6379/14"


def test_celery_broker_url_uses_rediss_with_verified_tls() -> None:
    settings = make_settings(
        redis_ssl=True,
        redis_host="example.upstash.io",
        redis_port=6379,
        redis_password="p@ss/word",
        celery_redis_db=1,
    )

    assert settings.celery_broker_url == (
        "rediss://:p%40ss%2Fword@example.upstash.io:6379/1"
        "?ssl_cert_reqs=required"
    )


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

def test_razorpay_defaults_to_disabled() -> None:
    settings = make_settings()

    assert settings.razorpay_enabled is False
    assert settings.razorpay_key_id is None
    assert settings.razorpay_webhook_secret is None
    assert settings.payment_window_minutes == 15
    assert settings.razorpay_timeout_seconds == 10


def test_blank_razorpay_values_count_as_unset() -> None:
    settings = make_settings(razorpay_key_id="  ", razorpay_key_secret="", razorpay_webhook_secret="")

    assert settings.razorpay_key_id is None
    assert settings.razorpay_key_secret is None
    assert settings.razorpay_webhook_secret is None


def test_a_valid_test_key_pair_enables_razorpay() -> None:
    settings = make_settings(razorpay_key_id="rzp_test_abc", razorpay_key_secret="s3cret")

    assert settings.razorpay_enabled is True


@pytest.mark.parametrize(
    "overrides",
    [{"razorpay_key_id": "rzp_test_abc"}, {"razorpay_key_secret": "s3cret"}],
)
def test_key_id_and_secret_must_come_together(overrides) -> None:
    with pytest.raises(ValidationError):
        make_settings(**overrides)


@pytest.mark.parametrize(
    ("environment", "key_id", "webhook_secret", "valid"),
    [
        ("development", "rzp_test_abc", None, True),
        ("testing", "rzp_test_abc", None, True),
        ("development", "rzp_live_abc", None, False),    # a live key must never run in development
        ("development", "not-a-razorpay-key", None, False),
        ("production", "rzp_live_abc", "whsec-value", True),
        ("production", "rzp_test_abc", "whsec-value", False),  # a test key must never run in production
        ("production", "rzp_live_abc", None, False),     # partial config rejected in production
        ("production", None, None, True),                # all unset disables Razorpay in production
    ],
)
def test_razorpay_keys_must_match_the_environment(environment, key_id, webhook_secret, valid) -> None:
    overrides = {"environment": environment, "razorpay_webhook_secret": webhook_secret}
    if environment == "production":
        overrides["allowed_hosts"] = "api.example.com"
    if key_id:
        overrides.update(razorpay_key_id=key_id, razorpay_key_secret="s3cret")

    if valid:
        settings = make_settings(**overrides)
        assert settings.razorpay_enabled is (key_id is not None)
    else:
        with pytest.raises(ValidationError):
            make_settings(**overrides)


def test_production_allows_all_razorpay_settings_unset() -> None:
    settings = make_settings(environment="production", allowed_hosts="api.example.com")
    assert settings.razorpay_enabled is False
    assert settings.razorpay_key_id is None
    assert settings.razorpay_key_secret is None
    assert settings.razorpay_webhook_secret is None

    blank = make_settings(
        environment="production",
        allowed_hosts="api.example.com",
        razorpay_key_id="  ",
        razorpay_key_secret="",
        razorpay_webhook_secret=" ",
    )
    assert blank.razorpay_enabled is False
    assert blank.razorpay_key_id is None
    assert blank.razorpay_key_secret is None
    assert blank.razorpay_webhook_secret is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"razorpay_key_id": "rzp_live_abc"},
        {"razorpay_key_secret": "key-secret-marker"},
        {"razorpay_webhook_secret": "webhook-secret-marker"},
        {"razorpay_key_id": "rzp_live_abc", "razorpay_key_secret": "key-secret-marker"},
        {"razorpay_key_id": "rzp_live_abc", "razorpay_webhook_secret": "webhook-secret-marker"},
        {"razorpay_key_secret": "key-secret-marker", "razorpay_webhook_secret": "webhook-secret-marker"},
    ],
)
def test_production_rejects_partial_razorpay_settings(overrides) -> None:
    with pytest.raises(ValidationError, match="must all be set together in production") as exc_info:
        make_settings(environment="production", allowed_hosts="api.example.com", **overrides)
    error_text = str(exc_info.value)
    assert "key-secret-marker" not in error_text
    assert "webhook-secret-marker" not in error_text


def test_production_accepts_complete_live_razorpay_settings() -> None:
    settings = make_settings(
        environment="production",
        allowed_hosts="api.example.com",
        razorpay_key_id="rzp_live_abc",
        razorpay_key_secret="key-secret-marker",
        razorpay_webhook_secret="webhook-secret-marker",
    )
    assert settings.razorpay_enabled is True

def test_production_accepts_complete_test_razorpay_settings() -> None:
    settings = make_settings(
        environment="production",
        razorpay_mode="test",
        allowed_hosts="api.example.com",
        razorpay_key_id="rzp_test_abc",
        razorpay_key_secret="key-secret-marker",
        razorpay_webhook_secret="webhook-secret-marker",
    )
    assert settings.razorpay_enabled is True


@pytest.mark.parametrize(
    ("mode", "key_id"),
    [
        ("test", "rzp_live_abc"),
        ("live", "rzp_test_abc"),
    ],
)
def test_razorpay_mode_rejects_wrong_key_prefix(mode, key_id) -> None:
    with pytest.raises(ValidationError):
        make_settings(
            environment="production",
            razorpay_mode=mode,
            allowed_hosts="api.example.com",
            razorpay_key_id=key_id,
            razorpay_key_secret="secret",
            razorpay_webhook_secret="webhook",
        )

def test_razorpay_secrets_are_masked_and_never_in_error_text() -> None:
    settings = make_settings(
        razorpay_key_id="rzp_test_abc",
        razorpay_key_secret="key-secret-marker",
        razorpay_webhook_secret="webhook-secret-marker",
    )
    assert "key-secret-marker" not in repr(settings)
    assert "webhook-secret-marker" not in repr(settings)

    with pytest.raises(ValidationError) as exc_info:
        make_settings(razorpay_key_id="rzp_live_abc", razorpay_key_secret="key-secret-marker")
    assert "key-secret-marker" not in str(exc_info.value)


@pytest.mark.parametrize(
    ("field", "value"),
    [("razorpay_timeout_seconds", 0.5), ("razorpay_timeout_seconds", 61), ("payment_window_minutes", 0), ("payment_window_minutes", 121)],
)
def test_payment_bounds_are_enforced(field, value) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{field: value})

def test_cors_is_disabled_by_default() -> None:
    assert make_settings().cors_origin_list == []


def test_cors_origins_are_parsed_and_trimmed() -> None:
    settings = make_settings(cors_origins=" http://127.0.0.1:5500/ , https://app.example.com ")

    assert settings.cors_origin_list == ["http://127.0.0.1:5500", "https://app.example.com"]


@pytest.mark.parametrize("value", ["*", "http://a.com,*", "ftp://a.com", "a.com", "javascript:alert(1)"])
def test_unsafe_cors_origins_are_rejected(value: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(cors_origins=value)


def test_production_cors_must_use_https() -> None:
    with pytest.raises(ValidationError):
        make_settings(
            environment="production", cors_origins="http://app.example.com",
            allowed_hosts="api.example.com",
            razorpay_key_id="rzp_live_abc", razorpay_key_secret="s", razorpay_webhook_secret="w",
        )
    make_settings(
        environment="production", cors_origins="https://app.example.com",
        allowed_hosts="api.example.com",
        razorpay_key_id="rzp_live_abc", razorpay_key_secret="s", razorpay_webhook_secret="w",
    )

def test_short_qr_signing_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(qr_signing_key="too-short")


# --------------------------------------------------------------- Google OAuth
GOOGLE_VALID = {
    "google_client_id": "test-client-id.apps.googleusercontent.com",
    "google_client_secret": "google-secret-marker",
    "google_redirect_uri": "http://localhost:8000/api/v1/auth/google/callback",
    "google_frontend_callback_url": "http://localhost:5173/login",
}


def test_google_oauth_defaults_to_disabled() -> None:
    settings = make_settings()

    assert settings.google_oauth_enabled is False
    assert settings.google_client_id is None
    assert settings.google_client_secret is None
    assert settings.google_redirect_uri is None
    assert settings.google_frontend_callback_url is None


def test_blank_google_oauth_values_count_as_unset() -> None:
    settings = make_settings(
        google_client_id="  ",
        google_client_secret="",
        google_redirect_uri=" ",
        google_frontend_callback_url="",
    )

    assert settings.google_oauth_enabled is False


def test_google_oauth_settings_must_be_set_together() -> None:
    for key in GOOGLE_VALID:
        partial = {k: v for k, v in GOOGLE_VALID.items() if k != key}
        with pytest.raises(ValidationError):
            make_settings(**partial)


def test_google_oauth_secret_is_masked_and_not_echoed() -> None:
    settings = make_settings(**GOOGLE_VALID)

    assert settings.google_oauth_enabled is True
    assert "google-secret-marker" not in repr(settings)

    with pytest.raises(ValidationError) as exc_info:
        make_settings(**{**GOOGLE_VALID, "google_redirect_uri": "ftp://bad.example/cb"})
    assert "google-secret-marker" not in str(exc_info.value)


@pytest.mark.parametrize(
    "bad_url",
    [
        "ftp://example.com/callback",
        "http://example.com/callback#frag",
        "http://example.com/*",
        "/relative/callback",
    ],
)
def test_google_oauth_rejects_unsafe_urls(bad_url: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{**GOOGLE_VALID, "google_redirect_uri": bad_url})
    with pytest.raises(ValidationError):
        make_settings(**{**GOOGLE_VALID, "google_frontend_callback_url": bad_url})


def test_google_oauth_requires_https_in_production() -> None:
    prod_base = {
        "environment": "production",
        "allowed_hosts": "api.example.com",
        "razorpay_key_id": "rzp_live_abc",
        "razorpay_key_secret": "s",
        "razorpay_webhook_secret": "w",
    }
    with pytest.raises(ValidationError):
        make_settings(**prod_base, **GOOGLE_VALID)

    settings = make_settings(
        **prod_base,
        google_client_id="cid",
        google_client_secret="sec",
        google_redirect_uri="https://api.example.com/api/v1/auth/google/callback",
        google_frontend_callback_url="https://app.example.com/login",
    )
    assert settings.google_oauth_enabled is True


# --------------------------------------------------------------- ALLOWED_HOSTS
PROD_BASE = {
    "environment": "production",
    "debug": False,
    "razorpay_key_id": "rzp_live_abc",
    "razorpay_key_secret": "s",
    "razorpay_webhook_secret": "w",
}


def test_development_allows_empty_allowed_hosts() -> None:
    settings = make_settings(environment="development")
    assert settings.allowed_host_list == []

    testing_settings = make_settings(environment="testing", allowed_hosts="   ")
    assert testing_settings.allowed_host_list == []


def test_production_rejects_missing_or_empty_allowed_hosts() -> None:
    with pytest.raises(ValidationError, match="ALLOWED_HOSTS must be set in production"):
        make_settings(**PROD_BASE)
    for empty in ("", "   ", " , , "):
        with pytest.raises(ValidationError, match="ALLOWED_HOSTS must be set in production"):
            make_settings(**PROD_BASE, allowed_hosts=empty)


def test_production_accepts_valid_hostnames_and_ips() -> None:
    settings = make_settings(
        **PROD_BASE,
        allowed_hosts=" API.Example.COM , 127.0.0.1 , ::1 , [2001:db8::1] , backend ",
    )
    assert settings.allowed_host_list == [
        "api.example.com",
        "127.0.0.1",
        "[::1]",
        "[2001:db8::1]",
        "backend",
    ]


@pytest.mark.parametrize(
    "bad_hosts",
    [
        "*",
        "api.example.com,*",
        "*.example.com",
        "api.*.example.com",
    ],
)
def test_production_rejects_wildcard_allowed_hosts(bad_hosts: str) -> None:
    with pytest.raises(ValidationError, match="wildcard"):
        make_settings(**PROD_BASE, allowed_hosts=bad_hosts)


@pytest.mark.parametrize(
    "bad_hosts",
    [
        "http://api.example.com",
        "https://api.example.com",
        "api.example.com/path",
        "api.example.com:8000",
        "999.999.999.999",
        "1.2.3",
        "12345",
        "-bad.example.com",
        "bad-.example.com",
        "bad..example.com",
        ".example.com",
        "example.com.",
        "bad host.com",
        "[not-ipv6]",
        "fe80::1%eth0",
    ],
)
def test_allowed_hosts_rejects_malformed_entries(bad_hosts: str) -> None:
    with pytest.raises(ValidationError, match="valid hostnames or IP addresses"):
        make_settings(**PROD_BASE, allowed_hosts=bad_hosts)


# --------------------------------------------------------------- TRUSTED_PROXY_IPS
def test_trusted_proxy_ips_defaults_to_empty_and_normalizes_cidrs() -> None:
    assert make_settings().trusted_proxy_networks == ()
    settings = make_settings(trusted_proxy_ips=" 10.0.0.1 , 192.168.1.5/24 , ::1 ")
    assert [str(n) for n in settings.trusted_proxy_networks] == [
        "10.0.0.1/32",
        "192.168.1.0/24",
        "::1/128",
    ]


@pytest.mark.parametrize("bad_proxies", ["*", "0.0.0.0/0", "::/0", "proxy.example.com", "999.0.0.1", "fe80::1%eth0"])
def test_trusted_proxy_ips_rejects_unsafe_or_invalid_values(bad_proxies: str) -> None:
    with pytest.raises(ValidationError):
        make_settings(trusted_proxy_ips=bad_proxies)