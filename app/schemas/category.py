from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from app.utils.slug import slugify

CategoryName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class CategoryWrite(BaseModel):
    """Body for creating or renaming a category."""

    model_config = ConfigDict(extra="forbid")

    name: CategoryName

    @field_validator("name")
    @classmethod
    def _name_must_produce_a_slug(cls, value: str) -> str:
        if not slugify(value):
            raise ValueError("Name must contain at least one letter or digit (A-Z, 0-9)")
        return value


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str