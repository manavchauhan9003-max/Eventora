from fastapi import FastAPI

from app.core.config import get_settings
from app.routers import system

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    description="Event booking and management platform for customers, organizers and administrators.",
    version="0.1.0",
    debug=settings.debug,
)

app.include_router(system.router)