from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from app.database.session import DbSession
from app.dependencies.auth import CurrentUser
from app.dependencies.rate_limit import limit_by_ip, limit_by_user
from app.schemas.auth import TokenResponse
from app.schemas.google_auth import (
    GoogleAuthIntent,
    GoogleExchangeRequest,
    GoogleLinkStartResponse,
)
from app.services import google_auth_service
from app.services.google_oidc import (
    GoogleOAuthNotConfiguredError,
    GoogleOIDCClient,
    get_google_oidc_client,
)

router = APIRouter(prefix="/auth/google", tags=["Auth"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


def _set_binding_cookie(response: Response, cookie_name: str, raw_binding: str) -> None:
    response.set_cookie(
        key=cookie_name,
        value=raw_binding,
        max_age=google_auth_service.OAUTH_BINDING_COOKIE_MAX_AGE,
        path=google_auth_service.OAUTH_BINDING_COOKIE_PATH,
        httponly=True,
        secure=google_auth_service.oauth_binding_cookie_secure(),
        samesite=google_auth_service.OAUTH_BINDING_COOKIE_SAMESITE,
    )


def _clear_binding_cookie(response: Response, cookie_name: str) -> None:
    response.delete_cookie(
        key=cookie_name,
        path=google_auth_service.OAUTH_BINDING_COOKIE_PATH,
        httponly=True,
        secure=google_auth_service.oauth_binding_cookie_secure(),
        samesite=google_auth_service.OAUTH_BINDING_COOKIE_SAMESITE,
    )


def _oidc_client() -> GoogleOIDCClient:
    try:
        return get_google_oidc_client()
    except GoogleOAuthNotConfiguredError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google authentication is not configured",
        ) from None


OIDCClient = Annotated[GoogleOIDCClient, Depends(_oidc_client)]


@router.get("/start", dependencies=[limit_by_ip("oauth_start")])
def google_start(
    db: DbSession,
    client: OIDCClient,
    intent: GoogleAuthIntent = Query(default="login"),
):
    """Redirect the browser to Google's official OpenID Connect consent screen."""
    if intent == "register":
        flow_start = google_auth_service.start_register(db, client)
    else:
        flow_start = google_auth_service.start_login(db, client)
    response = RedirectResponse(
        url=flow_start.authorization_url, status_code=status.HTTP_302_FOUND
    )
    _set_binding_cookie(response, flow_start.binding_cookie_name, flow_start.binding_value)
    _no_store(response)
    return response


@router.get("/callback", dependencies=[limit_by_ip("oauth_callback")])
def google_callback(
    request: Request,
    db: DbSession,
    client: OIDCClient,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
):
    """Validate Google's authorization response and redirect to the allowlisted frontend URL."""
    cookie_name: str | None = None
    browser_binding: str | None = None
    if state and len(state) <= google_auth_service.MAX_CALLBACK_PARAM_LENGTH:
        cookie_name = google_auth_service.oauth_binding_cookie_name(state)
        browser_binding = request.cookies.get(cookie_name)
    clear_cookie = True
    try:
        redirect_url = google_auth_service.handle_callback(
            db,
            client,
            code=code,
            state=state,
            error=error,
            browser_binding=browser_binding,
        )
    except google_auth_service.GoogleAuthError as exc:
        clear_cookie = exc.clear_binding_cookie
        redirect_url = google_auth_service.build_frontend_redirect(error=exc.code)

    response = RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)
    if clear_cookie and cookie_name is not None:
        _clear_binding_cookie(response, cookie_name)
    _no_store(response)
    return response


@router.post("/exchange", response_model=TokenResponse, dependencies=[limit_by_ip("oauth_exchange")])
def google_exchange(payload: GoogleExchangeRequest, db: DbSession, response: Response):
    """Exchange a one-time handoff code for Eventora access and refresh tokens."""
    try:
        tokens = google_auth_service.exchange_code_for_tokens(db, payload.code)
    except google_auth_service.GoogleAuthError as exc:
        if exc.code == "account_disabled":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is disabled",
            ) from None
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Google sign-in code",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None

    _no_store(response)
    return tokens


@router.post(
    "/link/start",
    response_model=GoogleLinkStartResponse,
    dependencies=[limit_by_user("oauth_link")],
)
def google_link_start(
    current_user: CurrentUser,
    db: DbSession,
    client: OIDCClient,
    response: Response,
):
    """Begin explicit authenticated linking of a Google account to the current user."""
    try:
        flow_start = google_auth_service.start_link(db, current_user, client)
    except google_auth_service.GoogleAuthError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Google account is already linked",
        ) from None

    _set_binding_cookie(response, flow_start.binding_cookie_name, flow_start.binding_value)
    _no_store(response)
    return GoogleLinkStartResponse(authorization_url=flow_start.authorization_url)
