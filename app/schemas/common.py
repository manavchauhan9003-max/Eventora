from typing import Generic, TypeVar, Annotated

from pydantic import BaseModel

from fastapi import Path

T = TypeVar("T")

class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int

MAX_DB_INT = 2_147_483_647  # PostgreSQL integer limit

# For path parameters that are database IDs: positive and inside the integer range.
PathId = Annotated[int, Path(gt=0, le=MAX_DB_INT)]

