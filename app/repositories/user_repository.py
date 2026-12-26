from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.models.user import User, UserRole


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


def list_users(
    db: Session,
    *,
    q: str | None = None,
    role: UserRole | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[User], int]:
    """Paginated admin listing with optional name/email search and role filter."""
    stmt = select(User)
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.full_name.ilike(pattern), User.email.ilike(pattern)))
    if role is not None:
        stmt = stmt.where(User.role == role)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(User.created_at.desc(), User.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return rows, total

def set_password_if_unset(
    db: Session,
    user_id: int,
    hashed_password: str,
) -> bool:
    """Set a password only if the user does not already have one."""
    result = db.execute(
        update(User)
        .where(
            User.id == user_id,
            User.hashed_password.is_(None),
        )
        .values(hashed_password=hashed_password)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1