from datetime import datetime

from sqlalchemy import DateTime, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    slug: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    def __repr__(self) -> str:
        return f"<Category id={self.id} slug={self.slug!r}>"


# Case-insensitive uniqueness: "Music" and "music" cannot both exist.
# Explicit name, because the naming convention cannot derive one from an expression.
Index("uq_categories_name_lower", func.lower(Category.name), unique=True)