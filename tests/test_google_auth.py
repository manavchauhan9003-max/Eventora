from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.database.session import SessionLocal
from app.main import app
from app.models.oauth_account import OAuthAccount, OAuthFlow
from app.models.outbox import NotificationOutbox
from app.models.refresh_session import RefreshSession
from app.models.user import User, UserRole
from app.services import google_auth_service, google_oidc
from app.services.google_oidc import (
    GOOGLE_AUTH_URL,
    GoogleIdentity,
    GoogleOIDCError,
    GoogleOAuthNotConfiguredError,
    hash_opaque_token,
    verify_google_id_token,
)
from app.tasks import cleanup_tasks

API = "/api/v1/auth"
GOOGLE_API = f"{API}/google"
CLIENT_ID = "test-client-id.apps.googleusercontent.com"
REDIRECT_URI = "http://localhost:8000/api/v1/auth/google/callback"
FRONTEND_CALLBACK = "http://localhost:5173/login"


# ------------------------------------------------------------------ RSA key helper
@pytest.fixture(scope="module")
def rsa_keys():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other_private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key(), other_private


def make_id_token(
    private_key,
    *,
    kid: str = "test-kid-1",
    alg: str = "RS256",
    iss: str = "https://accounts.google.com",
    aud: str = CLIENT_ID,
    sub: str = "google-sub-123",
    email: str = "NewUser@Example.COM",
    email_verified: bool = True,
    nonce: str = "expected-nonce",
    name: str | None = "Asha Patel",
    exp_delta: timedelta = timedelta(minutes=10),
    **extra,
) -> str:
    now = datetime.now(UTC)
    claims = {
        "iss": iss,
        "aud": aud,
        "sub": sub,
        "email": email,
        "email_verified": email_verified,
        "nonce": nonce,
        "iat": now,
        "exp": now + exp_delta,
        **extra,
    }
    if name is not None:
        claims["name"] = name
    headers = {"kid": kid} if kid else {}
    return jwt.encode(claims, private_key, algorithm=alg, headers=headers)


# ------------------------------------------------------------------ fake OIDC client
class FakeGoogleOIDCClient:
    def __init__(self, identity: GoogleIdentity | None = None) -> None:
        self.identity = identity or GoogleIdentity(
            subject="google-sub-123",
            email="asha@example.com",
            full_name="Asha Patel",
        )
        self.exchange_error: GoogleOIDCError | None = None
        self.verify_error: GoogleOIDCError | None = None
        self.last_auth_params: dict[str, str] = {}
        self.last_exchange: dict[str, str] = {}
        self.last_expected_nonce: str | None = None

    def build_authorization_url(
        self, *, state: str, nonce: str, code_challenge: str
    ) -> str:
        self.last_auth_params = {
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
        }
        return (
            f"{GOOGLE_AUTH_URL}?client_id={CLIENT_ID}&response_type=code"
            f"&scope=openid+email+profile&state={state}&nonce={nonce}"
            f"&code_challenge={code_challenge}&code_challenge_method=S256"
        )

    def exchange_code_for_id_token(self, *, code: str, code_verifier: str) -> str:
        self.last_exchange = {"code": code, "code_verifier": code_verifier}
        if self.exchange_error is not None:
            raise self.exchange_error
        return "fake-google-id-token"

    def verify_id_token(self, id_token: str, *, expected_nonce: str) -> GoogleIdentity:
        self.last_expected_nonce = expected_nonce
        if self.verify_error is not None:
            raise self.verify_error
        return self.identity


@pytest.fixture
def google_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "super-secret-google-client-secret")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", REDIRECT_URI)
    monkeypatch.setenv("GOOGLE_FRONTEND_CALLBACK_URL", FRONTEND_CALLBACK)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def fake_google(google_env, monkeypatch: pytest.MonkeyPatch) -> FakeGoogleOIDCClient:
    fake = FakeGoogleOIDCClient()
    monkeypatch.setattr(google_oidc, "get_google_oidc_client", lambda: fake)
    # Also ensure router module reference uses the fake.
    from app.routers import google_auth as google_auth_router

    monkeypatch.setattr(google_auth_router, "get_google_oidc_client", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def block_external_google_http(monkeypatch: pytest.MonkeyPatch) -> None:
    real_send = httpx.Client.send

    def guarded_send(self, request: httpx.Request, *args, **kwargs):
        if request.url.host in {"accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com"}:
            raise AssertionError(f"Test attempted real network call to {request.url}")
        return real_send(self, request, *args, **kwargs)

    monkeypatch.setattr(httpx.Client, "send", guarded_send)


def _start_and_get_state(
    client: TestClient, *, intent: str | None = "login"
) -> tuple[str, str]:
    params = {"intent": intent} if intent is not None else None
    resp = client.get(f"{GOOGLE_API}/start", params=params, follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["cache-control"] == "no-store"
    location = resp.headers["location"]
    assert location.startswith(GOOGLE_AUTH_URL)
    qs = parse_qs(urlparse(location).query)
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["response_type"] == ["code"]
    assert "state" in qs and "nonce" in qs
    return qs["state"][0], qs["nonce"][0]


def _callback_params(resp) -> dict[str, list[str]]:
    assert resp.status_code == 302
    assert resp.headers["cache-control"] == "no-store"
    parsed = urlparse(resp.headers["location"])
    assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == FRONTEND_CALLBACK
    return parse_qs(parsed.query)


def _complete_google_auth(
    client: TestClient, *, intent: str = "login", code: str = "google-auth-code"
) -> dict:
    state, nonce = _start_and_get_state(client, intent=intent)
    cb = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": code, "state": state},
        follow_redirects=False,
    )
    params = _callback_params(cb)
    assert "code" in params
    assert "access_token" not in params
    assert "refresh_token" not in params
    exchange = client.post(f"{GOOGLE_API}/exchange", json={"code": params["code"][0]})
    assert exchange.status_code == 200
    assert exchange.headers["cache-control"] == "no-store"
    return exchange.json()


def _complete_google_login(client: TestClient, code: str = "google-auth-code") -> dict:
    return _complete_google_auth(client, intent="login", code=code)


def _complete_google_register(client: TestClient, code: str = "google-auth-code") -> dict:
    return _complete_google_auth(client, intent="register", code=code)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------- unconfigured 503
def test_google_endpoints_return_503_when_unconfigured(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, make_account
) -> None:
    from app.routers import google_auth as google_auth_router

    def raise_unconfigured():
        raise GoogleOAuthNotConfiguredError

    monkeypatch.setattr(google_auth_router, "get_google_oidc_client", raise_unconfigured)
    acc = make_account("u@example.com", UserRole.CUSTOMER)

    assert client.get(f"{GOOGLE_API}/start", follow_redirects=False).status_code == 503
    assert client.get(f"{GOOGLE_API}/callback", params={"code": "x", "state": "y"}, follow_redirects=False).status_code == 503
    assert client.post(f"{GOOGLE_API}/link/start", headers=acc.headers).status_code == 503


# ----------------------------------------------------------- ID token verification
def test_verify_google_id_token_accepts_both_valid_issuers(rsa_keys) -> None:
    private_key, public_key, _ = rsa_keys
    for issuer in ("https://accounts.google.com", "accounts.google.com"):
        token = make_id_token(private_key, iss=issuer, email="  Asha@Example.COM ", name="  Asha  ")
        identity = verify_google_id_token(
            token,
            client_id=CLIENT_ID,
            expected_nonce="expected-nonce",
            key_resolver=lambda kid: public_key,
        )
        assert identity == GoogleIdentity(
            subject="google-sub-123",
            email="asha@example.com",
            full_name="Asha",
        )


def test_verify_google_id_token_rejects_bad_claims_and_signatures(rsa_keys) -> None:
    private_key, public_key, other_private = rsa_keys
    bad_cases = [
        (make_id_token(other_private), "invalid_token"),  # wrong signature
        (make_id_token(private_key, iss="https://evil.example.com"), "invalid_token"),  # bad issuer
        (make_id_token(private_key, aud="other-client-id"), "invalid_token"),  # bad audience
        (make_id_token(private_key, exp_delta=timedelta(seconds=-10)), "invalid_token"),  # expired
        (make_id_token(private_key, nonce="wrong-nonce"), "invalid_state"),  # nonce mismatch
        (make_id_token(private_key, email_verified=False), "invalid_token"),  # unverified email
        (make_id_token(private_key, sub=""), "invalid_token"),  # empty sub
        (make_id_token(private_key, kid=""), "invalid_token"),  # missing kid
        (jwt.encode({"sub": "1", "iss": "https://accounts.google.com", "aud": CLIENT_ID}, "", algorithm="none"), "invalid_token"),
    ]
    for token, expected_code in bad_cases:
        with pytest.raises(GoogleOIDCError) as exc_info:
            verify_google_id_token(
                token,
                client_id=CLIENT_ID,
                expected_nonce="expected-nonce",
                key_resolver=lambda kid: public_key,
            )
        assert exc_info.value.code == expected_code


# ------------------------------------------------------ registration & login flows
def test_google_first_time_registration_creates_customer_and_issues_eventora_tokens(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    fake_google.identity = GoogleIdentity("sub-new-1", "new@example.com", "New User")

    tokens = _complete_google_register(client)

    assert tokens["token_type"] == "bearer"
    claims = decode_access_token(tokens["access_token"])
    assert claims["role"] == "customer"

    me = client.get(f"{API}/me", headers=_bearer(tokens["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == "new@example.com"
    assert me.json()["role"] == "customer"

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "new@example.com"))
        assert user is not None
        assert user.hashed_password is None
        assert user.role == UserRole.CUSTOMER
        oauth = db.scalar(select(OAuthAccount).where(OAuthAccount.user_id == user.id))
        assert oauth is not None
        assert oauth.provider == "google"
        assert oauth.provider_subject == "sub-new-1"
        assert oauth.provider_email == "new@example.com"
        # No raw Google tokens stored anywhere.
        assert "fake-google-id-token" not in repr(oauth)

    # Google-only account cannot log in via password endpoint.
    pw_login = client.post(f"{API}/login", data={"username": "new@example.com", "password": "SomePassword1"})
    assert pw_login.status_code == 401
    assert pw_login.json() == {"detail": "Incorrect email or password"}


def test_google_login_rejects_unregistered_identity_without_creating_records(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    fake_google.identity = GoogleIdentity("sub-unknown", "unknown@example.com", "Unknown User")

    state, _ = _start_and_get_state(client, intent="login")
    cb = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": state},
        follow_redirects=False,
    )
    params = _callback_params(cb)
    assert params["error"] == ["account_not_registered"]
    assert "code" not in params

    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(select(func.count()).select_from(OAuthAccount)) == 0
        assert db.scalar(select(func.count()).select_from(NotificationOutbox)) == 0
        assert db.scalar(select(func.count()).select_from(RefreshSession)) == 0
        exchange_flows = db.scalar(
            select(func.count())
            .select_from(OAuthFlow)
            .where(OAuthFlow.purpose == "exchange")
        )
        assert exchange_flows == 0


def test_google_start_without_intent_defaults_to_login_only(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    fake_google.identity = GoogleIdentity("sub-default", "default@example.com", "Default User")

    state, _ = _start_and_get_state(client, intent=None)
    with SessionLocal() as db:
        flow = db.scalar(
            select(OAuthFlow).where(OAuthFlow.token_hash == hash_opaque_token(state))
        )
        assert flow is not None
        assert flow.purpose == "login"

    cb = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": state},
        follow_redirects=False,
    )
    params = _callback_params(cb)
    assert params["error"] == ["account_not_registered"]
    assert "code" not in params

    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(select(func.count()).select_from(OAuthAccount)) == 0


def test_google_existing_linked_account_logs_in_without_duplicate_user(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    fake_google.identity = GoogleIdentity("sub-repeat", "repeat@example.com", "Repeat User")
    first = _complete_google_register(client)
    second = _complete_google_login(client)

    assert decode_access_token(first["access_token"])["sub"] == decode_access_token(second["access_token"])["sub"]
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(OAuthAccount)) == 1
        assert db.scalar(select(func.count()).select_from(RefreshSession)) == 2


def test_google_register_rejects_existing_google_identity_without_authenticating(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    fake_google.identity = GoogleIdentity("sub-existing-reg", "already@example.com", "Already User")
    _complete_google_register(client)

    state, _ = _start_and_get_state(client, intent="register")
    cb = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": state},
        follow_redirects=False,
    )
    params = _callback_params(cb)
    assert params["error"] == ["account_already_registered"]
    assert "code" not in params

    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(OAuthAccount)) == 1
        assert db.scalar(select(func.count()).select_from(RefreshSession)) == 1


@pytest.mark.parametrize("bad_intent", ["admin", "link", "exchange", "invalid", ""])
def test_google_start_rejects_invalid_intent(
    client: TestClient, fake_google: FakeGoogleOIDCClient, bad_intent: str
) -> None:
    resp = client.get(
        f"{GOOGLE_API}/start",
        params={"intent": bad_intent},
        follow_redirects=False,
    )
    assert resp.status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(OAuthFlow)) == 0


def test_callback_ignores_tampered_intent_query_param(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    # Start as login for an unknown user, tamper callback with intent=register.
    fake_google.identity = GoogleIdentity("sub-tamper-1", "tamper1@example.com", "Tamper One")
    login_state, _ = _start_and_get_state(client, intent="login")
    cb_login = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": login_state, "intent": "register"},
        follow_redirects=False,
    )
    assert _callback_params(cb_login)["error"] == ["account_not_registered"]
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(select(func.count()).select_from(OAuthAccount)) == 0

    # Register the user legitimately, then start as register and tamper callback with intent=login.
    _complete_google_register(client)
    register_state, _ = _start_and_get_state(client, intent="register")
    cb_register = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": register_state, "intent": "login"},
        follow_redirects=False,
    )
    params = _callback_params(cb_register)
    assert params["error"] == ["account_already_registered"]
    assert "code" not in params


def test_callback_rejects_exchange_token_used_as_state(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    state, _ = _start_and_get_state(client, intent="register")
    cb = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": state},
        follow_redirects=False,
    )
    exchange_code = _callback_params(cb)["code"][0]

    tampered = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": exchange_code},
        follow_redirects=False,
    )
    assert _callback_params(tampered)["error"] == ["invalid_state"]


def test_google_login_preserves_existing_linked_user_role(
    client: TestClient, fake_google: FakeGoogleOIDCClient, make_user
) -> None:
    # Even an admin who explicitly linked Google keeps their DB role (never elevated by OAuth).
    user = make_user("boss@example.com", role=UserRole.ADMIN)
    with SessionLocal() as db:
        db.add(
            OAuthAccount(
                user_id=user.id,
                provider="google",
                provider_subject="sub-admin",
                provider_email="boss@example.com",
            )
        )
        db.commit()

    fake_google.identity = GoogleIdentity("sub-admin", "boss@example.com", "Boss")
    tokens = _complete_google_login(client)
    assert decode_access_token(tokens["access_token"])["sub"] == str(user.id)
    assert decode_access_token(tokens["access_token"])["role"] == "admin"


def test_google_login_never_accepts_client_role_override_on_start_or_exchange(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    state, _ = _start_and_get_state(client, intent="register")
    cb = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": state, "role": "admin"},
        follow_redirects=False,
    )
    exchange_code = _callback_params(cb)["code"][0]

    # Extra fields rejected by GoogleExchangeRequest (extra="forbid").
    bad_exchange = client.post(f"{GOOGLE_API}/exchange", json={"code": exchange_code, "role": "admin"})
    assert bad_exchange.status_code == 422

    # Valid exchange still issues customer role.
    ok_exchange = client.post(f"{GOOGLE_API}/exchange", json={"code": exchange_code})
    assert ok_exchange.status_code == 200
    assert decode_access_token(ok_exchange.json()["access_token"])["role"] == "customer"


# ----------------------------------------------------------- duplicate prevention
@pytest.mark.parametrize("intent", ["login", "register"])
def test_google_does_not_silently_link_existing_email_password_account(
    client: TestClient, fake_google: FakeGoogleOIDCClient, make_user, intent: str
) -> None:
    make_user("existing@example.com", role=UserRole.ORGANIZER)
    fake_google.identity = GoogleIdentity("sub-for-existing", "existing@example.com", "Existing")

    state, _ = _start_and_get_state(client, intent=intent)
    cb = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state}, follow_redirects=False)
    params = _callback_params(cb)
    assert params["error"] == ["account_exists_link_required"]
    assert "code" not in params

    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(OAuthAccount)) == 0


# -------------------------------------------------------- invalid state / nonce / errors
def test_callback_rejects_invalid_replayed_and_expired_state(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    # Unknown state
    cb = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": "unknown"}, follow_redirects=False)
    assert _callback_params(cb)["error"] == ["invalid_state"]

    # Replayed state
    state, _ = _start_and_get_state(client, intent="register")
    first = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state}, follow_redirects=False)
    assert "code" in _callback_params(first)
    replay = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state}, follow_redirects=False)
    assert _callback_params(replay)["error"] == ["invalid_state"]

    # Expired state
    state2, _ = _start_and_get_state(client)
    with SessionLocal() as db:
        db.execute(
            update(OAuthFlow)
            .where(OAuthFlow.token_hash == hash_opaque_token(state2))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        db.commit()
    expired = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state2}, follow_redirects=False)
    assert _callback_params(expired)["error"] == ["invalid_state"]


def test_callback_handles_nonce_failure_bad_token_cancelled_and_missing_code(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    # Cancelled by user at Google
    state, _ = _start_and_get_state(client)
    cb = client.get(f"{GOOGLE_API}/callback", params={"state": state, "error": "access_denied"}, follow_redirects=False)
    assert _callback_params(cb)["error"] == ["oauth_cancelled"]

    # Missing code
    state, _ = _start_and_get_state(client)
    cb = client.get(f"{GOOGLE_API}/callback", params={"state": state}, follow_redirects=False)
    assert _callback_params(cb)["error"] == ["invalid_code"]

    # Nonce mismatch reported by verifier
    state, _ = _start_and_get_state(client)
    fake_google.verify_error = GoogleOIDCError("invalid_state")
    cb = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state}, follow_redirects=False)
    assert _callback_params(cb)["error"] == ["invalid_state"]

    # Invalid token / bad code exchange
    fake_google.verify_error = None
    fake_google.exchange_error = GoogleOIDCError("invalid_code")
    state, _ = _start_and_get_state(client)
    cb = client.get(f"{GOOGLE_API}/callback", params={"code": "bad", "state": state}, follow_redirects=False)
    assert _callback_params(cb)["error"] == ["invalid_code"]


def test_raw_state_and_exchange_code_are_not_stored_plaintext(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    state, nonce = _start_and_get_state(client, intent="register")
    cb = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state}, follow_redirects=False)
    exchange_code = _callback_params(cb)["code"][0]

    with SessionLocal() as db:
        flows = list(db.scalars(select(OAuthFlow)))
    assert len(flows) == 2
    assert all(flow.token_hash != state and flow.token_hash != exchange_code for flow in flows)
    assert {flow.token_hash for flow in flows} == {
        hash_opaque_token(state),
        hash_opaque_token(exchange_code),
    }


def test_exchange_code_is_single_use_and_expires(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    state, _ = _start_and_get_state(client, intent="register")
    cb = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state}, follow_redirects=False)
    code = _callback_params(cb)["code"][0]

    assert client.post(f"{GOOGLE_API}/exchange", json={"code": code}).status_code == 200
    assert client.post(f"{GOOGLE_API}/exchange", json={"code": code}).status_code == 401

    state2, _ = _start_and_get_state(client, intent="login")
    cb2 = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state2}, follow_redirects=False)
    code2 = _callback_params(cb2)["code"][0]
    with SessionLocal() as db:
        db.execute(
            update(OAuthFlow)
            .where(OAuthFlow.token_hash == hash_opaque_token(code2))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        db.commit()
    assert client.post(f"{GOOGLE_API}/exchange", json={"code": code2}).status_code == 401


def test_disabled_google_user_is_rejected_on_callback_and_exchange(
    client: TestClient, fake_google: FakeGoogleOIDCClient, make_user, update_user
) -> None:
    fake_google.identity = GoogleIdentity("sub-disabled", "disabled@example.com", "Disabled")
    state, _ = _start_and_get_state(client, intent="register")
    cb = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state}, follow_redirects=False)
    code = _callback_params(cb)["code"][0]

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "disabled@example.com"))
    update_user(user.id, is_active=False)

    assert client.post(f"{GOOGLE_API}/exchange", json={"code": code}).status_code == 403

    state2, _ = _start_and_get_state(client, intent="login")
    cb2 = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state2}, follow_redirects=False)
    assert _callback_params(cb2)["error"] == ["account_disabled"]


# ------------------------------------------------------- explicit account linking
def test_link_start_requires_authentication(client: TestClient, fake_google: FakeGoogleOIDCClient) -> None:
    assert client.post(f"{GOOGLE_API}/link/start").status_code == 401


def test_authenticated_account_linking_and_conflict_guards(
    client: TestClient, fake_google: FakeGoogleOIDCClient, make_account
) -> None:
    owner = make_account("existing@example.com", UserRole.CUSTOMER)
    other = make_account("other@example.com", UserRole.CUSTOMER)
    fake_google.identity = GoogleIdentity("sub-linked-1", "existing@example.com", "Existing")

    start = client.post(f"{GOOGLE_API}/link/start", headers=owner.headers)
    assert start.status_code == 200
    assert start.headers["cache-control"] == "no-store"
    state = parse_qs(urlparse(start.json()["authorization_url"]).query)["state"][0]

    cb = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state}, follow_redirects=False)
    assert _callback_params(cb)["linked"] == ["google"]

    # Linking again for the same user is rejected with 409.
    assert client.post(f"{GOOGLE_API}/link/start", headers=owner.headers).status_code == 409

    # Another user trying to link the same Google subject is refused.
    start_other = client.post(f"{GOOGLE_API}/link/start", headers=other.headers)
    assert start_other.status_code == 200
    state_other = parse_qs(urlparse(start_other.json()["authorization_url"]).query)["state"][0]
    cb_other = client.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state_other}, follow_redirects=False)
    assert _callback_params(cb_other)["error"] == ["google_already_linked"]

    # Now Google login works for the linked account without altering email/password/role.
    tokens = _complete_google_login(client)
    assert decode_access_token(tokens["access_token"])["sub"] == str(owner.user.id)
    assert decode_access_token(tokens["access_token"])["role"] == "customer"
    with SessionLocal() as db:
        reloaded = db.get(User, owner.user.id)
        assert reloaded.email == owner.user.email
        assert reloaded.hashed_password == owner.user.hashed_password
        assert reloaded.role == owner.user.role


# -------------------------------------------- refresh, logout & cleanup integration
def test_google_tokens_reuse_refresh_rotation_and_logout_revocation(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    first = _complete_google_register(client)

    rotated = client.post(f"{API}/refresh", json={"refresh_token": first["refresh_token"]})
    assert rotated.status_code == 200
    second = rotated.json()
    assert second["refresh_token"] != first["refresh_token"]

    # Logout revokes the new token.
    assert client.post(f"{API}/logout", json={"refresh_token": second["refresh_token"]}).status_code == 204
    assert client.post(f"{API}/refresh", json={"refresh_token": second["refresh_token"]}).status_code == 401


def test_purge_oauth_flows_removes_only_expired_rows(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    active_state, _ = _start_and_get_state(client)
    expired_state, _ = _start_and_get_state(client)
    with SessionLocal() as db:
        db.execute(
            update(OAuthFlow)
            .where(OAuthFlow.token_hash == hash_opaque_token(expired_state))
            .values(expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
        db.commit()

    deleted = cleanup_tasks.purge_oauth_flows()
    assert deleted == 1
    with SessionLocal() as db:
        remaining = list(db.scalars(select(OAuthFlow.token_hash)))
    assert remaining == [hash_opaque_token(active_state)]


def test_get_google_oidc_client_caches_instance_and_jwks(
    google_env, rsa_keys, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    private_key, public_key, _ = rsa_keys
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(public_key))
    jwk["kid"] = "cached-kid-1"

    jwks_fetches = 0

    def fake_get(self, url, *args, **kwargs):
        nonlocal jwks_fetches
        assert url == google_oidc.GOOGLE_JWKS_URL
        jwks_fetches += 1
        return httpx.Response(
            200,
            json={"keys": [jwk]},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    google_oidc._build_live_client.cache_clear()
    try:
        first = google_oidc.get_google_oidc_client()
        second = google_oidc.get_google_oidc_client()
        assert first is second
        assert google_oidc._cached_client_key is not None
        assert "super-secret-google-client-secret" not in google_oidc._cached_client_key
        assert first._client_secret == "super-secret-google-client-secret"

        token = make_id_token(private_key, kid="cached-kid-1", nonce="nonce-1")
        identity1 = first.verify_id_token(token, expected_nonce="nonce-1")
        identity2 = second.verify_id_token(token, expected_nonce="nonce-1")
        assert identity1 == identity2
        assert jwks_fetches == 1

        # Changing settings returns a new client instance instead of reusing stale config.
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "different-client-id.apps.googleusercontent.com")
        get_settings.cache_clear()
        third = google_oidc.get_google_oidc_client()
        assert third is not first

        # Rotating client secret invalidates cache and passes the new raw secret to the client.
        monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "rotated-secret-value")
        get_settings.cache_clear()
        fourth = google_oidc.get_google_oidc_client()
        assert fourth is not third
        assert fourth._client_secret == "rotated-secret-value"
        assert "rotated-secret-value" not in google_oidc._cached_client_key
    finally:
        google_oidc._build_live_client.cache_clear()
        get_settings.cache_clear()


def test_jwks_rotation_throttling_expiry_and_fetch_error(
    google_env, rsa_keys, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    private_key, public_key, other_private = rsa_keys
    jwk1 = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(public_key))
    jwk1["kid"] = "kid-1"
    jwk2 = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(other_private.public_key()))
    jwk2["kid"] = "kid-2"

    clock = {"now": 1_000.0}
    monkeypatch.setattr(google_oidc.time, "monotonic", lambda: clock["now"])

    responses: list[httpx.Response | Exception] = [
        httpx.Response(200, json={"keys": [jwk1]}, request=httpx.Request("GET", google_oidc.GOOGLE_JWKS_URL)),
        httpx.Response(200, json={"keys": [jwk2]}, request=httpx.Request("GET", google_oidc.GOOGLE_JWKS_URL)),
        httpx.Response(200, json={"keys": [jwk2]}, request=httpx.Request("GET", google_oidc.GOOGLE_JWKS_URL)),
        httpx.ConnectError("network down"),
    ]
    calls = 0

    def fake_get(self, url, *args, **kwargs):
        nonlocal calls
        assert url == google_oidc.GOOGLE_JWKS_URL
        result = responses[calls]
        calls += 1
        # Advance clock during fetch so _jwks_fetched_at records post-fetch time.
        clock["now"] += 0.5
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    google_oidc._build_live_client.cache_clear()
    try:
        oidc = google_oidc.get_google_oidc_client()

        # 1. Cold fetch populates cache with kid-1 and records post-fetch timestamp (1000.5).
        token1 = make_id_token(private_key, kid="kid-1", nonce="n1")
        oidc.verify_id_token(token1, expected_nonce="n1")
        assert calls == 1
        assert oidc._jwks_fetched_at == 1_000.5

        # 2. Unknown kid within JWKS_MIN_REFRESH_SECONDS is throttled (no extra HTTP fetch).
        clock["now"] = 1_000.5 + google_oidc.JWKS_MIN_REFRESH_SECONDS - 1.0
        token2 = make_id_token(other_private, kid="kid-2", nonce="n2")
        with pytest.raises(GoogleOIDCError) as exc_info:
            oidc.verify_id_token(token2, expected_nonce="n2")
        assert exc_info.value.code == "invalid_token"
        assert calls == 1

        # 3. Unknown kid once cooldown has elapsed forces a JWKS refresh and succeeds.
        clock["now"] = 1_000.5 + google_oidc.JWKS_MIN_REFRESH_SECONDS
        oidc.verify_id_token(token2, expected_nonce="n2")
        assert calls == 2
        fetched_after_rotation = oidc._jwks_fetched_at
        assert fetched_after_rotation == 1_000.5 + google_oidc.JWKS_MIN_REFRESH_SECONDS + 0.5

        # 4. Cache expiry after JWKS_CACHE_SECONDS triggers a refresh.
        clock["now"] = fetched_after_rotation + google_oidc.JWKS_CACHE_SECONDS
        oidc.verify_id_token(token2, expected_nonce="n2")
        assert calls == 3
        fetched_after_expiry = oidc._jwks_fetched_at

        # 5. JWKS HTTP failure after cache expiry raises GoogleOIDCError("provider_error").
        clock["now"] = fetched_after_expiry + google_oidc.JWKS_CACHE_SECONDS
        with pytest.raises(GoogleOIDCError) as err:
            oidc.verify_id_token(token2, expected_nonce="n2")
        assert err.value.code == "provider_error"
        assert calls == 4
    finally:
        google_oidc._build_live_client.cache_clear()
        get_settings.cache_clear()


# ------------------------------------------- browser-binding Login CSRF (M-1)
def _set_cookie_header(resp) -> str:
    return resp.headers.get("set-cookie", "")


def _is_cookie_cleared(resp, cookie_name: str) -> bool:
    header = _set_cookie_header(resp).lower()
    return (
        f"{cookie_name.lower()}=" in header
        and "max-age=0" in header
        and f"path={google_auth_service.OAUTH_BINDING_COOKIE_PATH.lower()}" in header
    )


def test_oauth_start_sets_hardened_binding_cookie_and_hashes_it_in_db(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    resp = client.get(f"{GOOGLE_API}/start", params={"intent": "login"}, follow_redirects=False)
    assert resp.status_code == 302
    set_cookie = _set_cookie_header(resp)
    lower = set_cookie.lower()

    # Raw binding value and cookie name must never leak secrets.
    location = resp.headers["location"]
    state = parse_qs(urlparse(location).query)["state"][0]
    cookie_name = google_auth_service.oauth_binding_cookie_name(state)
    token_hash = hash_opaque_token(state)

    assert cookie_name.startswith(google_auth_service.OAUTH_BINDING_COOKIE_PREFIX)
    assert state not in cookie_name
    assert token_hash[:12] not in cookie_name
    assert f"{cookie_name}=" in set_cookie
    assert "httponly" in lower
    assert "samesite=lax" in lower
    assert f"path={google_auth_service.OAUTH_BINDING_COOKIE_PATH.lower()}" in lower
    assert f"max-age={google_auth_service.OAUTH_BINDING_COOKIE_MAX_AGE}" in lower
    # Local HTTP test redirect URI does not set Secure.
    assert "; secure" not in lower

    raw_binding = resp.cookies.get(cookie_name)
    assert raw_binding is not None
    assert len(raw_binding) >= 43
    assert raw_binding not in location
    assert raw_binding not in cookie_name
    assert raw_binding != state

    with SessionLocal() as db:
        flow = db.scalar(
            select(OAuthFlow).where(OAuthFlow.token_hash == token_hash)
        )
        assert flow is not None
        assert flow.browser_binding_hash is not None
        assert flow.browser_binding_hash != raw_binding
        assert flow.browser_binding_hash == hash_opaque_token(raw_binding)
        assert flow.browser_binding_hash not in repr(flow)
        assert raw_binding not in repr(flow)


def test_binding_cookie_uses_secure_in_production_and_https(
    client: TestClient, fake_google: FakeGoogleOIDCClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HTTPS redirect URI in non-production still enables Secure.
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://api.example.com/api/v1/auth/google/callback")
    get_settings.cache_clear()
    try:
        https_resp = client.get(f"{GOOGLE_API}/start", params={"intent": "login"}, follow_redirects=False)
        assert https_resp.status_code == 302
        assert "; secure" in _set_cookie_header(https_resp).lower()
        assert google_auth_service.oauth_binding_cookie_secure() is True
    finally:
        get_settings.cache_clear()

    # Production environment always enables Secure.
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("ALLOWED_HOSTS", "api.example.com")
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_unittests")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "https://api.example.com/api/v1/auth/google/callback")
    monkeypatch.setenv("GOOGLE_FRONTEND_CALLBACK_URL", "https://app.example.com/login")
    get_settings.cache_clear()
    try:
        assert google_auth_service.oauth_binding_cookie_secure() is True
        prod_resp = client.get(f"{GOOGLE_API}/start", params={"intent": "login"}, follow_redirects=False)
        assert prod_resp.status_code == 302
        prod_cookie = _set_cookie_header(prod_resp).lower()
        assert "; secure" in prod_cookie
        assert "httponly" in prod_cookie
        assert "samesite=lax" in prod_cookie
    finally:
        get_settings.cache_clear()


def test_valid_binding_cookie_succeeds_and_is_cleared(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    state, _ = _start_and_get_state(client, intent="register")
    cookie_name = google_auth_service.oauth_binding_cookie_name(state)
    cb = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": state},
        follow_redirects=False,
    )
    params = _callback_params(cb)
    assert "code" in params
    assert _is_cookie_cleared(cb, cookie_name)


def test_callback_rejects_missing_binding_cookie_without_consuming_flow(
    clean_db, fake_google: FakeGoogleOIDCClient
) -> None:
    with TestClient(app) as initiator, TestClient(app) as other_browser:
        state, _ = _start_and_get_state(initiator, intent="register")
        cookie_name = google_auth_service.oauth_binding_cookie_name(state)

        missing = other_browser.get(
            f"{GOOGLE_API}/callback",
            params={"code": "ok", "state": state},
            follow_redirects=False,
        )
        assert _callback_params(missing)["error"] == ["invalid_state"]
        assert "set-cookie" not in {k.lower() for k in missing.headers}

        # Flow must remain unconsumed so the initiating browser can still finish.
        with SessionLocal() as db:
            flow = db.scalar(
                select(OAuthFlow).where(OAuthFlow.token_hash == hash_opaque_token(state))
            )
            assert flow is not None
            assert flow.consumed_at is None

        valid = initiator.get(
            f"{GOOGLE_API}/callback",
            params={"code": "ok", "state": state},
            follow_redirects=False,
        )
        assert "code" in _callback_params(valid)
        assert _is_cookie_cleared(valid, cookie_name)


def test_callback_rejects_incorrect_binding_cookie_and_cross_browser_csrf(
    clean_db, fake_google: FakeGoogleOIDCClient
) -> None:
    with TestClient(app) as attacker, TestClient(app) as victim:
        attacker_state, _ = _start_and_get_state(attacker, intent="register")
        victim_state, _ = _start_and_get_state(victim, intent="login")
        victim_cookie = google_auth_service.oauth_binding_cookie_name(victim_state)

        # Victim receives attacker's state while holding victim's own binding cookie.
        csrf_attempt = victim.get(
            f"{GOOGLE_API}/callback",
            params={"code": "attacker-code", "state": attacker_state},
            follow_redirects=False,
        )
        assert _callback_params(csrf_attempt)["error"] == ["invalid_state"]
        # Must not wipe victim's legitimate binding cookie or consume attacker's flow.
        assert "set-cookie" not in {k.lower() for k in csrf_attempt.headers}

        with SessionLocal() as db:
            attacker_flow = db.scalar(
                select(OAuthFlow).where(OAuthFlow.token_hash == hash_opaque_token(attacker_state))
            )
            assert attacker_flow is not None
            assert attacker_flow.consumed_at is None

        # Wrong arbitrary cookie under the matching cookie name is also rejected.
        wrong_cookie = TestClient(app)
        wrong_cookie.cookies.set(
            victim_cookie,
            "not-the-right-binding-token",
            path=google_auth_service.OAUTH_BINDING_COOKIE_PATH,
        )
        bad = wrong_cookie.get(
            f"{GOOGLE_API}/callback",
            params={"code": "ok", "state": victim_state},
            follow_redirects=False,
        )
        assert _callback_params(bad)["error"] == ["invalid_state"]
        assert "set-cookie" not in {k.lower() for k in bad.headers}

        # Victim's own cookie still completes victim's legitimate flow.
        fake_google.identity = GoogleIdentity("sub-victim", "victim@example.com", "Victim")
        victim_cb = victim.get(
            f"{GOOGLE_API}/callback",
            params={"code": "victim-code", "state": victim_state},
            follow_redirects=False,
        )
        # Victim was not registered, so login returns account_not_registered (not invalid_state) and clears cookie.
        assert _callback_params(victim_cb)["error"] == ["account_not_registered"]
        assert _is_cookie_cleared(victim_cb, victim_cookie)


def test_callback_rejects_expired_and_replayed_flow_with_matching_cookie_and_clears_it(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    # Expired flow with the initiating browser's valid binding cookie.
    expired_state, _ = _start_and_get_state(client, intent="login")
    expired_cookie = google_auth_service.oauth_binding_cookie_name(expired_state)
    with SessionLocal() as db:
        db.execute(
            update(OAuthFlow)
            .where(OAuthFlow.token_hash == hash_opaque_token(expired_state))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        db.commit()
    expired_cb = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": expired_state},
        follow_redirects=False,
    )
    assert _callback_params(expired_cb)["error"] == ["invalid_state"]
    assert _is_cookie_cleared(expired_cb, expired_cookie)

    # Replayed consumed flow even when resending the original matching cookie.
    resp = client.get(f"{GOOGLE_API}/start", params={"intent": "register"}, follow_redirects=False)
    state = parse_qs(urlparse(resp.headers["location"]).query)["state"][0]
    cookie_name = google_auth_service.oauth_binding_cookie_name(state)
    original_binding = resp.cookies.get(cookie_name)
    assert original_binding is not None

    first = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": state},
        follow_redirects=False,
    )
    assert "code" in _callback_params(first)
    assert _is_cookie_cleared(first, cookie_name)

    client.cookies.set(
        cookie_name,
        original_binding,
        path=google_auth_service.OAUTH_BINDING_COOKIE_PATH,
    )
    replay = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": state},
        follow_redirects=False,
    )
    assert _callback_params(replay)["error"] == ["invalid_state"]
    assert _is_cookie_cleared(replay, cookie_name)


def test_callback_clears_binding_cookie_on_post_consumption_failures(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    # User cancelled at Google.
    state1, _ = _start_and_get_state(client, intent="login")
    cookie1 = google_auth_service.oauth_binding_cookie_name(state1)
    cancelled = client.get(
        f"{GOOGLE_API}/callback",
        params={"state": state1, "error": "access_denied"},
        follow_redirects=False,
    )
    assert _callback_params(cancelled)["error"] == ["oauth_cancelled"]
    assert _is_cookie_cleared(cancelled, cookie1)

    # Code exchange failure.
    fake_google.exchange_error = GoogleOIDCError("invalid_code")
    state2, _ = _start_and_get_state(client, intent="login")
    cookie2 = google_auth_service.oauth_binding_cookie_name(state2)
    bad_code = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "bad", "state": state2},
        follow_redirects=False,
    )
    assert _callback_params(bad_code)["error"] == ["invalid_code"]
    assert _is_cookie_cleared(bad_code, cookie2)


def test_callback_fails_closed_when_flow_has_no_browser_binding_hash(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    state, _ = _start_and_get_state(client, intent="register")
    with SessionLocal() as db:
        db.execute(
            update(OAuthFlow)
            .where(OAuthFlow.token_hash == hash_opaque_token(state))
            .values(browser_binding_hash=None)
        )
        db.commit()

    cb = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": state},
        follow_redirects=False,
    )
    assert _callback_params(cb)["error"] == ["invalid_state"]
    assert "set-cookie" not in {k.lower() for k in cb.headers}

    with SessionLocal() as db:
        flow = db.scalar(
            select(OAuthFlow).where(OAuthFlow.token_hash == hash_opaque_token(state))
        )
        assert flow is not None
        assert flow.consumed_at is None


def test_link_start_binds_browser_and_rejects_missing_or_wrong_cookie(
    clean_db, fake_google: FakeGoogleOIDCClient, make_account
) -> None:
    owner = make_account("linkowner@example.com", UserRole.CUSTOMER)
    fake_google.identity = GoogleIdentity("sub-link-csrf", "linkowner@example.com", "Owner")

    with TestClient(app) as initiator, TestClient(app) as victim:
        start = initiator.post(f"{GOOGLE_API}/link/start", headers=owner.headers)
        assert start.status_code == 200
        state = parse_qs(urlparse(start.json()["authorization_url"]).query)["state"][0]
        cookie_name = google_auth_service.oauth_binding_cookie_name(state)
        assert f"{cookie_name}=" in _set_cookie_header(start)

        csrf_cb = victim.get(
            f"{GOOGLE_API}/callback",
            params={"code": "ok", "state": state},
            follow_redirects=False,
        )
        assert _callback_params(csrf_cb)["error"] == ["invalid_state"]
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(OAuthAccount)) == 0

        ok_cb = initiator.get(
            f"{GOOGLE_API}/callback",
            params={"code": "ok", "state": state},
            follow_redirects=False,
        )
        assert _callback_params(ok_cb)["linked"] == ["google"]
        assert _is_cookie_cleared(ok_cb, cookie_name)
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(OAuthAccount)) == 1


@pytest.mark.parametrize("complete_first", ["first", "second"])
def test_simultaneous_oauth_flows_complete_independently_in_either_order(
    client: TestClient, fake_google: FakeGoogleOIDCClient, complete_first: str
) -> None:
    # Two tabs in the same browser start OAuth flows concurrently.
    r1 = client.get(f"{GOOGLE_API}/start", params={"intent": "register"}, follow_redirects=False)
    r2 = client.get(f"{GOOGLE_API}/start", params={"intent": "register"}, follow_redirects=False)
    assert r1.status_code == 302 and r2.status_code == 302

    state1 = parse_qs(urlparse(r1.headers["location"]).query)["state"][0]
    state2 = parse_qs(urlparse(r2.headers["location"]).query)["state"][0]
    cookie1 = google_auth_service.oauth_binding_cookie_name(state1)
    cookie2 = google_auth_service.oauth_binding_cookie_name(state2)
    assert cookie1 != cookie2
    assert cookie1 in client.cookies and cookie2 in client.cookies

    flows = [
        (state1, cookie1, GoogleIdentity("sub-tab-1", "tab1@example.com", "Tab One")),
        (state2, cookie2, GoogleIdentity("sub-tab-2", "tab2@example.com", "Tab Two")),
    ]
    if complete_first == "second":
        flows.reverse()

    (first_state, first_cookie, first_id), (second_state, second_cookie, second_id) = flows

    fake_google.identity = first_id
    cb1 = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "code-1", "state": first_state},
        follow_redirects=False,
    )
    assert "code" in _callback_params(cb1)
    # Only the completed flow's cookie is cleared; the other tab's cookie remains intact.
    assert _is_cookie_cleared(cb1, first_cookie)
    assert second_cookie not in _set_cookie_header(cb1)
    assert second_cookie in client.cookies

    fake_google.identity = second_id
    cb2 = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "code-2", "state": second_state},
        follow_redirects=False,
    )
    assert "code" in _callback_params(cb2)
    assert _is_cookie_cleared(cb2, second_cookie)
    assert first_cookie not in _set_cookie_header(cb2)

    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 2
        assert db.scalar(select(func.count()).select_from(OAuthAccount)) == 2


def test_failed_tab_flow_does_not_clear_other_active_tab_cookie(
    client: TestClient, fake_google: FakeGoogleOIDCClient
) -> None:
    state1, _ = _start_and_get_state(client, intent="register")
    state2, _ = _start_and_get_state(client, intent="login")
    cookie1 = google_auth_service.oauth_binding_cookie_name(state1)
    cookie2 = google_auth_service.oauth_binding_cookie_name(state2)
    assert cookie1 != cookie2

    # Tab 2 is cancelled at Google; only cookie2 should be cleared.
    cancelled = client.get(
        f"{GOOGLE_API}/callback",
        params={"state": state2, "error": "access_denied"},
        follow_redirects=False,
    )
    assert _callback_params(cancelled)["error"] == ["oauth_cancelled"]
    assert _is_cookie_cleared(cancelled, cookie2)
    assert cookie1 not in _set_cookie_header(cancelled)
    assert cookie1 in client.cookies

    # Tab 1 still completes cleanly.
    cb1 = client.get(
        f"{GOOGLE_API}/callback",
        params={"code": "ok", "state": state1},
        follow_redirects=False,
    )
    assert "code" in _callback_params(cb1)
    assert _is_cookie_cleared(cb1, cookie1)


def test_swapped_binding_cookie_values_are_rejected_without_consuming_flows(
    clean_db, fake_google: FakeGoogleOIDCClient
) -> None:
    with TestClient(app) as browser, TestClient(app) as swapped:
        r1 = browser.get(f"{GOOGLE_API}/start", params={"intent": "register"}, follow_redirects=False)
        r2 = browser.get(f"{GOOGLE_API}/start", params={"intent": "register"}, follow_redirects=False)
        state1 = parse_qs(urlparse(r1.headers["location"]).query)["state"][0]
        state2 = parse_qs(urlparse(r2.headers["location"]).query)["state"][0]
        cookie1 = google_auth_service.oauth_binding_cookie_name(state1)
        cookie2 = google_auth_service.oauth_binding_cookie_name(state2)
        val1 = r1.cookies.get(cookie1)
        val2 = r2.cookies.get(cookie2)
        assert val1 is not None and val2 is not None and val1 != val2

        swapped.cookies.set(cookie1, val2, path=google_auth_service.OAUTH_BINDING_COOKIE_PATH)
        swapped.cookies.set(cookie2, val1, path=google_auth_service.OAUTH_BINDING_COOKIE_PATH)

        bad1 = swapped.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state1}, follow_redirects=False)
        bad2 = swapped.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state2}, follow_redirects=False)
        assert _callback_params(bad1)["error"] == ["invalid_state"]
        assert _callback_params(bad2)["error"] == ["invalid_state"]
        assert "set-cookie" not in {k.lower() for k in bad1.headers}
        assert "set-cookie" not in {k.lower() for k in bad2.headers}

        # Neither flow was consumed; original browser can still complete both.
        with SessionLocal() as db:
            flows = list(db.scalars(select(OAuthFlow)))
            assert len(flows) == 2
            assert all(flow.consumed_at is None for flow in flows)

        fake_google.identity = GoogleIdentity("sub-swap-1", "swap1@example.com", "Swap One")
        assert "code" in _callback_params(
            browser.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state1}, follow_redirects=False)
        )
        fake_google.identity = GoogleIdentity("sub-swap-2", "swap2@example.com", "Swap Two")
        assert "code" in _callback_params(
            browser.get(f"{GOOGLE_API}/callback", params={"code": "ok", "state": state2}, follow_redirects=False)
        )
