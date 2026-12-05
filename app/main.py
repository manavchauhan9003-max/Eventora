from fastapi import FastAPI

from app.core.config import get_settings
from app.core.error_handlers import register_error_handlers
from app.routers import auth, system

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    description="Event booking and management platform for customers, organizers and administrators.",
    version="0.1.0",
    debug=settings.debug,
)

register_error_handlers(app)

app.include_router(system.router)
app.include_router(auth.router, prefix="/api/v1")