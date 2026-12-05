from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User, UserRole
from app.repositories import user_repository
from app.schemas.auth import RegisterRequest


class EmailAlreadyRegisteredError(Exception):
    """Raised when registering an email that already has an account."""


def register_user(db: Session, data: RegisterRequest) -> User:
    if user_repository.get_by_email(db, data.email) is not None:
        raise EmailAlreadyRegisteredError

    user = User(
        full_name=data.full_name,
        email=data.email,  # already normalized by the schema
        hashed_password=hash_password(data.password),
        role=UserRole.CUSTOMER,  # never taken from the request
    )

    try:
        user_repository.add(db, user)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # Lost a race with a concurrent registration of the same email?
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "uq_users_email":
            raise EmailAlreadyRegisteredError from None
        raise

    return user