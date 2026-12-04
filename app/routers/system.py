from fastapi import APIRouter

from app.schemas.system import HealthResponse, RootResponse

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