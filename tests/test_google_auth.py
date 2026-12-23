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
from app.models.oauth_account import OAuthAccount, OAuthFlow
from app.models.outbox import NotificationOutbox
from app.models.refresh_session import RefreshSession
from app.models.user import User, UserRole
from app.services import google_oidc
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
