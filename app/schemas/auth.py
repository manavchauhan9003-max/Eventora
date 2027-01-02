from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr,Field, StringConstraints, field_validator

from app.core.security import validate_password_strength
from app.utils.email import normalize_email

FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class RegisterRequest(BaseModel):
    # Unknown fields (e.g. "role") are rejected, not silently ignored.
    model_config = ConfigDict(extra="forbid")

    full_name: FullName
    email: EmailStr
    password: str

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value: object) -> object:
        # Runs BEFORE EmailStr validation, so the validated value is already canonical.
        return normalize_email(value) if isinstance(value, str) else value

    @field_validator("password")
    @classmethod
    def _check_password(cls, value: str) -> str:
        validate_password_strength(value)  # raises WeakPasswordError (a ValueError) -> 422
        return value


class TokenResponse(BaseModel):
    """OAuth2-style token response."""

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int  # seconds until the ACCESS token expires


class RefreshRequest(BaseModel):
    """Body for /auth/refresh and /auth/logout."""

    model_config = ConfigDict(extra="forbid")

    # Our tokens are 64 chars; the cap rejects junk before any work is done.
    refresh_token: str = Field(min_length=1, max_length=200)

class SetPasswordRequest(BaseModel):
    """Set an initial password for an authenticated OAuth-only account."""

    model_config = ConfigDict(extra="forbid")

    password: str

    @field_validator("password")
    @classmethod
    def _check_password(cls, value: str) -> str:
        validate_password_strength(value)
        return value


class ForgotPasswordRequest(BaseModel):
    """Request a password reset email."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value: object) -> object:
        return normalize_email(value) if isinstance(value, str) else value


class ResetPasswordRequest(BaseModel):
    """Set a new password using a password reset token."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=200)
    password: str

    @field_validator("password")
    @classmethod
    def _check_password(cls, value: str) -> str:
        validate_password_strength(value)
        return value

class VerifyEmailRequest(BaseModel):
    """The token from a verification link."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=10, max_length=1000)