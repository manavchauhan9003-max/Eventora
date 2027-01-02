from typing import Annotated

from fastapi.security import OAuth2PasswordRequestForm

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from app.database.session import DbSession, SessionLocal
from app.schemas.auth import (
    RefreshRequest,
    RegisterRequest,
    SetPasswordRequest,
    TokenResponse,
    ForgotPasswordRequest,
    ResetPasswordRequest,
)
from app.schemas.user import AuthUserRead, UserRead
from app.services import auth_service, email_verification_service
from app.schemas.auth import VerifyEmailRequest
from app.dependencies.auth import CurrentUser

from app.dependencies.rate_limit import limit_by_ip, limit_by_user, limit_login

router = APIRouter(prefix="/auth", tags=["Auth"])


def _no_store(response: Response) -> None:
    # Token responses must never be cached by browsers or proxies.
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


@router.post("/register",response_model=UserRead,status_code=status.HTTP_201_CREATED,dependencies=[limit_by_ip("register")],)
def register(payload: RegisterRequest, background_tasks: BackgroundTasks, db: DbSession):
    """Create a customer account. Role is always `customer`."""
    try:
        user = auth_service.register_user(db, payload)
    except auth_service.EmailAlreadyRegisteredError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )
    background_tasks.add_task(email_verification_service.send_verification, user.id)
    return user


@router.post("/verify-email", dependencies=[limit_by_ip("token")])
def verify_email(payload: VerifyEmailRequest, db: DbSession):
    """Mark the address as verified, using the token from the emailed link."""
    try:
        email_verification_service.verify(db, payload.token)
    except email_verification_service.InvalidVerificationTokenError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This verification link is invalid or has expired",
        )
    return {"message": "Email verified"}


@router.post("/resend-verification", dependencies=[limit_by_user("resend_verification")])
def resend_verification(current_user: CurrentUser, background_tasks: BackgroundTasks):
    """Send a new link to the logged-in user. Does nothing if already verified."""
    background_tasks.add_task(email_verification_service.send_verification, current_user.id)
    return {"message": "Verification email sent if your address is not verified yet"}

@router.post("/login", response_model=TokenResponse)
def login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: DbSession,
    response: Response,
    request: Request,
):
    """Log in with form fields `username` (your email) and `password`."""
    limit_login(request, form_data.username)
    try:
        tokens = auth_service.login_user(db, form_data.username, form_data.password)
    except auth_service.InvalidCredentialsError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except auth_service.InactiveUserError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled",
        )

    _no_store(response)
    return tokens


@router.post("/refresh", response_model=TokenResponse, dependencies=[limit_by_ip("token")])
def refresh(payload: RefreshRequest, db: DbSession, response: Response):
    """Exchange a refresh token for a new access token and a NEW refresh token."""
    try:
        tokens = auth_service.refresh_tokens(db, payload.refresh_token)
    except auth_service.InvalidRefreshTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    _no_store(response)
    return tokens


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[limit_by_ip("token")])
def logout(payload: RefreshRequest, db: DbSession) -> None:
    """Revoke the given refresh token. Always 204, even for unknown tokens."""
    auth_service.logout(db, payload.refresh_token)

@router.get("/me", response_model=AuthUserRead)
def read_current_user(current_user: CurrentUser):
    """Return the authenticated user's profile."""
    return current_user

@router.post(
    "/set-password",
    status_code=status.HTTP_200_OK,
    dependencies=[limit_by_user("set_password")],
)
def set_password(payload: SetPasswordRequest, db: DbSession, current_user: CurrentUser):
    """Set an initial password for an authenticated OAuth-only account."""
    try:
        auth_service.set_password(db, current_user.id, payload.password)
    except auth_service.PasswordAlreadySetError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Password already set",
        )

    return {"message": "Password set successfully"}

def _send_password_reset(email: str) -> None:
    with SessionLocal() as db:
        auth_service.request_password_reset(db, email)


@router.post(
    "/forgot-password",
    status_code=status.HTTP_200_OK,
    dependencies=[limit_by_ip("forgot_password")],
)
def forgot_password(payload: ForgotPasswordRequest, background_tasks: BackgroundTasks):
    """Request a password reset without revealing whether the email exists."""
    # Sent after the response, so timing does not reveal whether the account exists.
    background_tasks.add_task(_send_password_reset, payload.email)

    return {
        "message": "If an account exists with this email, "
        "you will receive password reset instructions."
    }

@router.post(
    "/reset-password",
    status_code=status.HTTP_200_OK,
    dependencies=[limit_by_ip("reset_password")],
)
def reset_password(payload: ResetPasswordRequest, db: DbSession):
    """Reset a password using a valid reset token."""
    try:
        auth_service.reset_password(
            db,
            payload.token,
            payload.password,
        )
    except auth_service.InvalidPasswordResetTokenError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset link",
        )

    return {"message": "Password reset successfully. Please log in."}