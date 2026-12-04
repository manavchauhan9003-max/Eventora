import logging

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.database.session import engine
from app.schemas.system import HealthResponse, ReadinessResponse, RootResponse

logger = logging.getLogger(__name__)

router = APIRouter(tags=["System"])


@router.get("/", response_model=RootResponse)
def read_root() -> RootResponse:
    """Landing endpoint that confirms the API is reachable."""
    return RootResponse(
        name="Eventora API",
        message="Welcome to Eventora – Event Booking & Management Platform",
        docs_url="/docs",
    )


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Liveness check: returns 200 if the application process is running."""
    return HealthResponse(status="ok")


@router.get("/health/ready", response_model=ReadinessResponse)
def readiness_check() -> ReadinessResponse:
    """Readiness check: returns 200 only if the database accepts queries."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Database readiness check failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        )
    return ReadinessResponse(status="ready", database="up")