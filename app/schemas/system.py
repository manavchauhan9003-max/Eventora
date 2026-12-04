from typing import Literal

from pydantic import BaseModel


class RootResponse(BaseModel):
    name: str
    message: str
    docs_url: str


class HealthResponse(BaseModel):
    status: Literal["ok"]


class ReadinessResponse(BaseModel):
    status: Literal["ready"]
    database: Literal["up"]