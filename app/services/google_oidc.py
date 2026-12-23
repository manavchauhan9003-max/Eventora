"""Google OpenID Connect client (Authorization Code Flow + PKCE + RS256 JWKS verification).

Follows the same injectable pattern as `payment_gateway.py`: tests override
`get_google_oidc_client()` instead of making real network calls.
"""
import base64
import hashlib
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm

from app.core.config import get_settings
from app.utils.email import normalize_email

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
GOOGLE_SCOPES = "openid email profile"

JWKS_CACHE_SECONDS = 3600.0
JWKS_MIN_REFRESH_SECONDS = 60.0


class GoogleOAuthNotConfiguredError(Exception):
    """Google OIDC settings are not configured."""


class GoogleOIDCError(Exception):
    """A Google token exchange or ID token verification failure."""

    def __init__(self, code: str = "invalid_token") -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str
    email: str
    full_name: str


class GoogleOIDCClient(Protocol):
    def build_authorization_url(
        self, *, state: str, nonce: str, code_challenge: str
    ) -> str: ...

    def exchange_code_for_id_token(self, *, code: str, code_verifier: str) -> str: ...

    def verify_id_token(self, id_token: str, *, expected_nonce: str) -> GoogleIdentity: ...


# --------------------------------------------------------------- token/PKCE helpers
def generate_opaque_token(nbytes: int = 32) -> str:
    """URL-safe cryptographic token (32 bytes -> 43 chars, 256 bits entropy)."""
    return secrets.token_urlsafe(nbytes)


def hash_opaque_token(raw_token: str) -> str:
    """SHA-256 hex digest (64 chars). Raw state/exchange codes are never stored."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_pkce_pair() -> tuple[str, str]:
    """Return (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


# ------------------------------------------------------------------ live client
class LiveGoogleOIDCClient:
    """Talks directly to Google's official OIDC endpoints using httpx and PyJWT."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        timeout_seconds: float,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._timeout = timeout_seconds
        self._jwks_lock = threading.Lock()
        self._jwks_keys: dict[str, dict[str, Any]] = {}
        self._jwks_fetched_at = 0.0

    def build_authorization_url(
        self, *, state: str, nonce: str, code_challenge: str
    ) -> str:
        params = {
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": GOOGLE_SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"

    def exchange_code_for_id_token(self, *, code: str, code_verifier: str) -> str:
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self._redirect_uri,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "code_verifier": code_verifier,
        }
        try:
            with httpx.Client(timeout=self._timeout) as http:
                response = http.post(GOOGLE_TOKEN_URL, data=data)
        except httpx.HTTPError:
            raise GoogleOIDCError("provider_error") from None

        if response.status_code != 200:
            raise GoogleOIDCError("invalid_code")

        try:
            body = response.json()
        except ValueError:
            raise GoogleOIDCError("provider_error") from None

        id_token = body.get("id_token") if isinstance(body, dict) else None
        if not isinstance(id_token, str) or not id_token:
            raise GoogleOIDCError("invalid_token")
        # Deliberately discard access_token / refresh_token: only id_token is used.
        return id_token

    def _fetch_jwks(self, *, force_refresh: bool = False) -> dict[str, dict[str, Any]]:
        with self._jwks_lock:
            now = time.monotonic()
            age = now - self._jwks_fetched_at
            if self._jwks_keys and age < JWKS_CACHE_SECONDS:
                if not force_refresh or age < JWKS_MIN_REFRESH_SECONDS:
                    return self._jwks_keys

            try:
                with httpx.Client(timeout=self._timeout) as http:
                    response = http.get(GOOGLE_JWKS_URL)
                response.raise_for_status()
                body = response.json()
            except (httpx.HTTPError, ValueError):
                raise GoogleOIDCError("provider_error") from None

            keys = body.get("keys") if isinstance(body, dict) else None
            if not isinstance(keys, list):
                raise GoogleOIDCError("provider_error")

            parsed = {
                key["kid"]: key
                for key in keys
                if isinstance(key, dict) and isinstance(key.get("kid"), str)
            }
            if not parsed:
                raise GoogleOIDCError("provider_error")

            self._jwks_keys = parsed
            self._jwks_fetched_at = time.monotonic()
            return self._jwks_keys

    def _get_signing_key(self, kid: str) -> Any:
        keys = self._fetch_jwks()
        jwk = keys.get(kid)
        if jwk is None:
            keys = self._fetch_jwks(force_refresh=True)
            jwk = keys.get(kid)
        if jwk is None:
            raise GoogleOIDCError("invalid_token")
        try:
            return RSAAlgorithm.from_jwk(jwk)
        except Exception:
            raise GoogleOIDCError("invalid_token") from None

    def verify_id_token(self, id_token: str, *, expected_nonce: str) -> GoogleIdentity:
        return verify_google_id_token(
            id_token,
            client_id=self._client_id,
            expected_nonce=expected_nonce,
            key_resolver=self._get_signing_key,
        )


def verify_google_id_token(
    id_token: str,
    *,
    client_id: str,
    expected_nonce: str,
    key_resolver: Any,
) -> GoogleIdentity:
    """Validate RS256 signature, issuer, audience, expiry, nonce, and verified email."""
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.InvalidTokenError:
        raise GoogleOIDCError("invalid_token") from None

    if header.get("alg") != "RS256":
        raise GoogleOIDCError("invalid_token")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise GoogleOIDCError("invalid_token")

    signing_key = key_resolver(kid)

    try:
        claims = jwt.decode(
            id_token,
            signing_key,
            algorithms=["RS256"],  # pinned: never read algorithm from the token
            audience=client_id,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.InvalidTokenError:
        raise GoogleOIDCError("invalid_token") from None

    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise GoogleOIDCError("invalid_token")

    nonce = claims.get("nonce")
    if (
        not isinstance(nonce, str)
        or not expected_nonce
        or not secrets.compare_digest(nonce, expected_nonce)
    ):
        raise GoogleOIDCError("invalid_state")

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 255:
        raise GoogleOIDCError("invalid_token")

    email = claims.get("email")
    if (
        claims.get("email_verified") is not True
        or not isinstance(email, str)
        or not email.strip()
    ):
        raise GoogleOIDCError("invalid_token")

    normalized_email = normalize_email(email)
    if len(normalized_email) > 254 or "@" not in normalized_email:
        raise GoogleOIDCError("invalid_token")

    raw_name = claims.get("name")
    if isinstance(raw_name, str) and raw_name.strip():
        full_name = raw_name.strip()[:100]
    else:
        full_name = normalized_email.split("@", 1)[0][:100] or "Google User"

    return GoogleIdentity(
        subject=subject.strip(),
        email=normalized_email,
        full_name=full_name,
    )


_client_cache_lock = threading.Lock()
_cached_client_key: tuple[str, str, str, float] | None = None
_cached_client: LiveGoogleOIDCClient | None = None


def _clear_live_client_cache() -> None:
    global _cached_client_key, _cached_client
    with _client_cache_lock:
        _cached_client_key = None
        _cached_client = None


def _build_live_client(
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    timeout_seconds: float,
) -> LiveGoogleOIDCClient:
    """Return a cached live client keyed by config without storing raw secret in the key."""
    global _cached_client_key, _cached_client
    secret_digest = hashlib.sha256(client_secret.encode("utf-8")).hexdigest()
    cache_key = (client_id, secret_digest, redirect_uri, timeout_seconds)
    with _client_cache_lock:
        if _cached_client is not None and _cached_client_key == cache_key:
            return _cached_client
        client = LiveGoogleOIDCClient(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
            timeout_seconds=timeout_seconds,
        )
        _cached_client_key = cache_key
        _cached_client = client
        return client


_build_live_client.cache_clear = _clear_live_client_cache  # type: ignore[attr-defined]


def get_google_oidc_client() -> GoogleOIDCClient:
    """FastAPI dependency returning the cached configured Google OIDC client."""
    settings = get_settings()
    if not settings.google_oauth_enabled:
        raise GoogleOAuthNotConfiguredError
    return _build_live_client(
        client_id=settings.google_client_id,  # type: ignore[arg-type]
        client_secret=settings.google_client_secret.get_secret_value(),  # type: ignore[union-attr]
        redirect_uri=settings.google_redirect_uri,  # type: ignore[arg-type]
        timeout_seconds=settings.google_oauth_timeout_seconds,
    )
