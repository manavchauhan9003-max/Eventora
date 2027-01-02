from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.user import UserRole


class UserRead(BaseModel):
    """Safe public view of a user. Deliberately has no password fields."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str
    role: UserRole
    is_active: bool
    created_at: datetime

class AuthUserRead(UserRead):
    """Authenticated profile with safe password-setup status."""

    has_password: bool
    email_verified: bool


class RoleUpdate(BaseModel):
    """Body for an admin changing a user's role. Admin cannot be assigned here."""

    model_config = ConfigDict(extra="forbid")

    role: UserRole

    @field_validator("role")
    @classmethod
    def _admin_not_assignable(cls, value: UserRole) -> UserRole:
        if value == UserRole.ADMIN:
            raise ValueError("The admin role cannot be assigned through the API")
        return value


class AccessDemoResponse(BaseModel):
    message: str
    user_id: int
    role: UserRole