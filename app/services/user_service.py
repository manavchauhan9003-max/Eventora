from sqlalchemy.orm import Session

from app.models.user import User, UserRole
from app.repositories import user_repository


class UserNotFoundError(Exception):
    """No user with that ID."""


class AdminRoleProtectedError(Exception):
    """Admin accounts cannot be modified through the role-change API."""


def change_role(db: Session, user_id: int, new_role: UserRole) -> User:
    user = user_repository.get_by_id(db, user_id)
    if user is None:
        raise UserNotFoundError
    if user.role == UserRole.ADMIN:
        raise AdminRoleProtectedError

    user.role = new_role
    db.commit()
    return user