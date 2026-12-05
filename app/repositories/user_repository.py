from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User


def get_by_email(db: Session, email: str) -> User | None:
    """Expects an already-normalized email."""
    return db.scalar(select(User).where(User.email == email))


def add(db: Session, user: User) -> User:
    """Stage the user and flush so the INSERT runs. The caller commits."""
    db.add(user)
    db.flush()
    return user

def get_by_id(db: Session, user_id: int) -> User | None:
    return db.get(User, user_id)