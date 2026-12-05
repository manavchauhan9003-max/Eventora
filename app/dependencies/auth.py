from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from app.core.security import TokenError, TokenExpiredError, decode_access_token
from app.database.session import DbSession
from app.models.user import User
from app.repositories import user_repository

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