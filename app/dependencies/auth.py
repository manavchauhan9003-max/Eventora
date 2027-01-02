from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from app.core.security import TokenError, TokenExpiredError, decode_access_token
from app.database.session import DbSession
from app.models.user import User
from app.repositories import user_repository
from app.core.config import get_settings

from collections.abc import Callable  # put this with the other imports at the top
from app.models.user import User, UserRole  # replace the existing `from app.models.user import User` line

# Relative URL: Swagger's Authorize dialog posts credentials here.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login")


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: DbSession,
) -> User:
    """Authenticate the request and return the (active) user from the database."""
    try:
        claims = decode_access_token(token)
    except TokenExpiredError:  # subclass of TokenError, so it must come first
        raise _unauthorized("Token expired") from None
    except TokenError:
        raise _unauthorized("Invalid token") from None

    try:
        user_id = int(claims["sub"])
    except ValueError:
        raise _unauthorized("Invalid token") from None

    user = user_repository.get_by_id(db, user_id)
    if user is None:
        raise _unauthorized("Invalid token")
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled",
        )
    return user


# Use in endpoints: def endpoint(current_user: CurrentUser)
CurrentUser = Annotated[User, Depends(get_current_user)]
def require_verified_email(current_user: CurrentUser) -> None:
    """Only enforced when email is on: otherwise nobody could ever receive the link."""
    if get_settings().email_enabled and not current_user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address first. Check your inbox or resend the link from your profile.",
        )

def require_role(*allowed_roles: UserRole | str) -> Callable[..., User]:
    """Build a dependency that admits only users whose DB role is in `allowed_roles`."""
    if not allowed_roles:
        raise ValueError("require_role needs at least one role")
    allowed = frozenset(UserRole(role) for role in allowed_roles)  # typos raise here

    def role_checker(current_user: CurrentUser) -> User:
        if current_user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return current_user

    return role_checker


# Ready-made aliases for endpoints that need the user object.
AdminUser = Annotated[User, Depends(require_role(UserRole.ADMIN))]

OrganizerUser = Annotated[User, Depends(require_role(UserRole.ORGANIZER))]

OrganizerOrAdminUser = Annotated[
    User, Depends(require_role(UserRole.ORGANIZER, UserRole.ADMIN))
]

CustomerUser = Annotated[User, Depends(require_role(UserRole.CUSTOMER))]

# Same login URL, but a missing header yields None instead of a 401.
oauth2_scheme_optional = OAuth2PasswordBearer(
    tokenUrl="api/v1/auth/login", auto_error=False
)


def get_optional_user(
    token: Annotated[str | None, Depends(oauth2_scheme_optional)],
    db: DbSession,
) -> User | None:
    """Anonymous -> None. Valid token -> User. Bad token -> 401/403 (never silently anonymous)."""
    if token is None:
        return None
    return get_current_user(token, db)


# Use in public endpoints that behave differently for logged-in users.
OptionalUser = Annotated[User | None, Depends(get_optional_user)]