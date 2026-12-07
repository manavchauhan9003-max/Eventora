from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.category import Category


def get_by_id(db: Session, category_id: int) -> Category | None:
    return db.get(Category, category_id)


def list_all(db: Session) -> list[Category]:
    return list(db.scalars(select(Category).order_by(Category.name, Category.id)))


def add(db: Session, category: Category) -> Category:
    db.add(category)
    db.flush()
    return category