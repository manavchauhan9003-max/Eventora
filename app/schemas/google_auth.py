from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

GoogleAuthIntent = Literal["login", "register"]


class GoogleExchangeRequest(BaseModel):
    """Body for /auth/google/exchange."""

    model_config = ConfigDict(extra="forbid")

    # One-time opaque handoff code (43 URL-safe chars); cap rejects junk early.
    code: str = Field(min_length=1, max_length=200)


class GoogleLinkStartResponse(BaseModel):
    """Response for POST /auth/google/link/start."""

    authorization_url: str
