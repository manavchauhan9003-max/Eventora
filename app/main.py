from fastapi import FastAPI

from app.core.config import get_settings
from app.core.error_handlers import register_error_handlers
from app.routers import admin, auth, rbac_demo, system,categories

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
app.include_router(admin.router, prefix="/api/v1")
app.include_router(rbac_demo.router, prefix="/api/v1")
app.include_router(categories.router, prefix="/api/v1")