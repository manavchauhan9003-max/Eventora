"""Business logic for Google OpenID Connect login, registration, and account linking.

Reuses Eventora's existing `auth_service.issue_tokens_for_user`, `user_repository`,
and `notification_service.notify_welcome`. Never stores Google tokens.
"""
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import hashlib
import secrets
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.oauth_account import OAuthAccount, OAuthFlow
from app.models.user import User, UserRole
from app.repositories import oauth_repository, user_repository
from app.schemas.auth import TokenResponse
from app.services import auth_service, notification_service
from app.services.google_oidc import (
    GoogleOIDCClient,
    GoogleOIDCError,
    GoogleOAuthNotConfiguredError,
    generate_opaque_token,
    generate_pkce_pair,
    hash_opaque_token,
)

PROVIDER_GOOGLE = "google"
FLOW_TTL = timedelta(minutes=10)
EXCHANGE_TTL = timedelta(seconds=60)
MAX_CALLBACK_PARAM_LENGTH = 2048
OAUTH_BINDING_COOKIE_PREFIX = "eventora_oauth_binding_"
OAUTH_BINDING_COOKIE_PATH = "/api/v1/auth/google/callback"
OAUTH_BINDING_COOKIE_SAMESITE = "lax"
OAUTH_BINDING_COOKIE_MAX_AGE = int(FLOW_TTL.total_seconds())
_BINDING_COOKIE_ID_LENGTH = 16


@dataclass(frozen=True)
class OAuthFlowStart:
    """Authorization redirect URL paired with its per-flow browser-binding cookie."""

    authorization_url: str
    binding_cookie_name: str
    binding_value: str = field(repr=False)


def oauth_binding_cookie_name(raw_state: str) -> str:
    """Return a deterministic, secret-free per-flow cookie name derived from state.

    Uses a domain-separated SHA-256 prefix so the name exposes neither raw `state`
    nor a prefix of `oauth_flows.token_hash`.
    """
    digest = hashlib.sha256(
        f"oauth-binding-cookie:{raw_state}".encode("utf-8")
    ).hexdigest()
    return f"{OAUTH_BINDING_COOKIE_PREFIX}{digest[:_BINDING_COOKIE_ID_LENGTH]}"


def oauth_binding_cookie_secure() -> bool:
    """Use Secure cookies in production and whenever the callback URI is HTTPS."""
    settings = get_settings()
    if settings.environment == "production":
        return True
    return bool(
        settings.google_redirect_uri
        and settings.google_redirect_uri.startswith("https://")
    )


class GoogleAuthError(Exception):
    """Safe machine-readable error for Google OAuth flows."""

    def __init__(self, code: str, *, clear_binding_cookie: bool = True) -> None:
        super().__init__(code)
        self.code = code
        self.clear_binding_cookie = clear_binding_cookie


def build_frontend_redirect(**params: str) -> str:
    """Append query parameters to the configured allowlisted frontend callback URL."""
    base_url = get_settings().google_frontend_callback_url
    if not base_url:
        raise GoogleOAuthNotConfiguredError
    parsed = urlparse(base_url)
    merged = dict(parse_qsl(parsed.query, keep_blank_values=True))
    merged.update(params)
    return urlunparse(parsed._replace(query=urlencode(merged)))


def _create_authorization_flow(
    db: Session,
    client: GoogleOIDCClient,
    *,
    purpose: str,
    user_id: int | None = None,
) -> OAuthFlowStart:
    raw_state = generate_opaque_token()
    raw_binding = generate_opaque_token()
    nonce = generate_opaque_token()
    code_verifier, code_challenge = generate_pkce_pair()

    oauth_repository.add_flow(
        db,
        OAuthFlow(
            purpose=purpose,
            token_hash=hash_opaque_token(raw_state),
            browser_binding_hash=hash_opaque_token(raw_binding),
            nonce=nonce,
            code_verifier=code_verifier,
            user_id=user_id,
            expires_at=datetime.now(UTC) + FLOW_TTL,
        ),
    )
    db.commit()
    return OAuthFlowStart(
        authorization_url=client.build_authorization_url(
            state=raw_state, nonce=nonce, code_challenge=code_challenge
        ),
        binding_cookie_name=oauth_binding_cookie_name(raw_state),
        binding_value=raw_binding,
    )


def start_login(db: Session, client: GoogleOIDCClient) -> OAuthFlowStart:
    return _create_authorization_flow(db, client, purpose="login")


def start_register(db: Session, client: GoogleOIDCClient) -> OAuthFlowStart:
    return _create_authorization_flow(db, client, purpose="register")


def start_link(db: Session, current_user: User, client: GoogleOIDCClient) -> OAuthFlowStart:
    existing = oauth_repository.get_account_by_user_provider(
        db, current_user.id, PROVIDER_GOOGLE
    )
    if existing is not None:
        raise GoogleAuthError("provider_already_linked")
    return _create_authorization_flow(
        db, client, purpose="link", user_id=current_user.id
    )


def _constraint_name(exc: IntegrityError) -> str | None:
    return getattr(getattr(exc.orig, "diag", None), "constraint_name", None)


def handle_callback(
    db: Session,
    client: GoogleOIDCClient,
    *,
    code: str | None,
    state: str | None,
    error: str | None,
    browser_binding: str | None,
) -> str:
    """Handle Google's redirect callback and return a safe allowlisted frontend URL."""
    if not state or len(state) > MAX_CALLBACK_PARAM_LENGTH:
        raise GoogleAuthError("invalid_state", clear_binding_cookie=False)

    if not browser_binding or len(browser_binding) > MAX_CALLBACK_PARAM_LENGTH:
        raise GoogleAuthError("invalid_state", clear_binding_cookie=False)

    now = datetime.now(UTC)
    flow = oauth_repository.get_flow_by_hash_for_update(
        db, hash_opaque_token(state), purposes=("login", "register", "link")
    )
    if flow is None or flow.browser_binding_hash is None:
        raise GoogleAuthError("invalid_state", clear_binding_cookie=False)

    # Verify browser binding before consuming state so a forged/missing-cookie request
    # cannot consume the initiating browser's live flow or distinguish unknown states.
    if not secrets.compare_digest(
        hash_opaque_token(browser_binding), flow.browser_binding_hash
    ):
        raise GoogleAuthError("invalid_state", clear_binding_cookie=False)

    if flow.consumed_at is not None or flow.expires_at <= now:
        raise GoogleAuthError("invalid_state", clear_binding_cookie=True)

    # Consume state atomically before any external call so replay is impossible.
    purpose = flow.purpose
    nonce = flow.nonce or ""
    code_verifier = flow.code_verifier or ""
    link_user_id = flow.user_id
    flow.consumed_at = now
    db.commit()

    if error is not None:
        raise GoogleAuthError(
            "oauth_cancelled" if error == "access_denied" else "provider_error"
        )

    if not code or len(code) > MAX_CALLBACK_PARAM_LENGTH:
        raise GoogleAuthError("invalid_code")

    try:
        id_token = client.exchange_code_for_id_token(
            code=code, code_verifier=code_verifier
        )
        identity = client.verify_id_token(id_token, expected_nonce=nonce)
    except GoogleOIDCError as exc:
        raise GoogleAuthError(exc.code) from None

    if purpose == "link":
        return _complete_link(db, link_user_id, identity.subject, identity.email)
    if purpose == "register":
        return _complete_register(db, identity.subject, identity.email, identity.full_name)
    if purpose == "login":
        return _complete_login(db, identity.subject, identity.email)
    raise GoogleAuthError("invalid_state")


def _complete_link(
    db: Session,
    link_user_id: int | None,
    provider_subject: str,
    provider_email: str,
) -> str:
    if link_user_id is None:
        raise GoogleAuthError("invalid_state")

    user = user_repository.get_by_id(db, link_user_id)
    if user is None or not user.is_active:
        raise GoogleAuthError("account_disabled")

    by_subject = oauth_repository.get_account_by_provider_subject(
        db, PROVIDER_GOOGLE, provider_subject
    )
    if by_subject is not None:
        if by_subject.user_id == user.id:
            raise GoogleAuthError("provider_already_linked")
        raise GoogleAuthError("google_already_linked")

    if (
        oauth_repository.get_account_by_user_provider(db, user.id, PROVIDER_GOOGLE)
        is not None
    ):
        raise GoogleAuthError("provider_already_linked")

    try:
        oauth_repository.add_account(
            db,
            OAuthAccount(
                user_id=user.id,
                provider=PROVIDER_GOOGLE,
                provider_subject=provider_subject,
                provider_email=provider_email,
            ),
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint = _constraint_name(exc)
        if constraint == "uq_oauth_accounts_provider_subject":
            raise GoogleAuthError("google_already_linked") from None
        if constraint == "uq_oauth_accounts_user_provider":
            raise GoogleAuthError("provider_already_linked") from None
        raise

    return build_frontend_redirect(linked=PROVIDER_GOOGLE)


def _issue_exchange_redirect(db: Session, user: User) -> str:
    # One-time opaque handoff code keeps Eventora JWTs out of URL query strings.
    raw_exchange_code = generate_opaque_token()
    oauth_repository.add_flow(
        db,
        OAuthFlow(
            purpose="exchange",
            token_hash=hash_opaque_token(raw_exchange_code),
            user_id=user.id,
            expires_at=datetime.now(UTC) + EXCHANGE_TTL,
        ),
    )
    db.commit()
    return build_frontend_redirect(code=raw_exchange_code)


def _complete_login(
    db: Session,
    provider_subject: str,
    provider_email: str,
) -> str:
    account = oauth_repository.get_account_by_provider_subject(
        db, PROVIDER_GOOGLE, provider_subject
    )
    if account is None:
        # Never silently link by email: return an actionable error if email is already registered.
        if user_repository.get_by_email(db, provider_email) is not None:
            raise GoogleAuthError("account_exists_link_required")
        raise GoogleAuthError("account_not_registered")

    user = user_repository.get_by_id(db, account.user_id)
    if user is None or not user.is_active:
        raise GoogleAuthError("account_disabled")

    return _issue_exchange_redirect(db, user)


def _complete_register(
    db: Session,
    provider_subject: str,
    provider_email: str,
    full_name: str,
) -> str:
    # Never authenticate an existing Google account through the registration flow.
    if (
        oauth_repository.get_account_by_provider_subject(
            db, PROVIDER_GOOGLE, provider_subject
        )
        is not None
    ):
        raise GoogleAuthError("account_already_registered")

    # Never silently link by email: require existing email/password login instead.
    if user_repository.get_by_email(db, provider_email) is not None:
        raise GoogleAuthError("account_exists_link_required")

    user = User(
        full_name=full_name,
        email=provider_email,
        hashed_password=None,
        role=UserRole.CUSTOMER,
        email_verified=True,  # Google has already verified this address  # never grant organizer/admin via OAuth
    )
    try:
        user_repository.add(db, user)
        oauth_repository.add_account(
            db,
            OAuthAccount(
                user_id=user.id,
                provider=PROVIDER_GOOGLE,
                provider_subject=provider_subject,
                provider_email=provider_email,
            ),
        )
        notification_service.notify_welcome(db, user)
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        constraint = _constraint_name(exc)
        if constraint == "uq_users_email":
            raise GoogleAuthError("account_exists_link_required") from None
        if constraint == "uq_oauth_accounts_provider_subject":
            raise GoogleAuthError("account_already_registered") from None
        raise

    return _issue_exchange_redirect(db, user)


def exchange_code_for_tokens(db: Session, raw_code: str) -> TokenResponse:
    """Redeem a one-time handoff code for standard Eventora access & refresh tokens."""
    now = datetime.now(UTC)
    flow = oauth_repository.get_flow_by_hash_for_update(
        db, hash_opaque_token(raw_code), purposes=("exchange",)
    )
    if flow is None or flow.consumed_at is not None or flow.expires_at <= now:
        raise GoogleAuthError("invalid_code")

    flow.consumed_at = now
    user = user_repository.get_by_id(db, flow.user_id) if flow.user_id is not None else None
    if user is None:
        db.commit()
        raise GoogleAuthError("invalid_code")
    if not user.is_active:
        db.commit()
        raise GoogleAuthError("account_disabled")

    tokens = auth_service.issue_tokens_for_user(db, user)
    db.commit()
    return tokens
