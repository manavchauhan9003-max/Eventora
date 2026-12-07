from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.category import Category
from app.repositories import category_repository
from app.utils.slug import slugify

_UNIQUE_CONSTRAINTS = {"uq_categories_name_lower", "uq_categories_slug"}


class CategoryAlreadyExistsError(Exception):
    """Name (case-insensitive) or slug is already taken."""


class CategoryNotFoundError(Exception):
    """No category with that ID."""


def list_categories(db: Session) -> list[Category]:
    return category_repository.list_all(db)


def _commit_or_conflict(db: Session) -> None:
    try:
        db.flush()  # runs the INSERT/UPDATE now so constraints are checked
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint in _UNIQUE_CONSTRAINTS:
            raise CategoryAlreadyExistsError from None
        raise


def create_category(db: Session, name: str) -> Category:
    category = category_repository.add_pending(db, Category(name=name, slug=slugify(name))) \
        if False else Category(name=name, slug=slugify(name))
    db.add(category)
    _commit_or_conflict(db)
    return category


def rename_category(db: Session, category_id: int, name: str) -> Category:
    category = category_repository.get_by_id(db, category_id)
    if category is None:
        raise CategoryNotFoundError
    category.name = name
    category.slug = slugify(name)
    _commit_or_conflict(db)
    return category