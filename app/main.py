import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from app.core.config import get_settings
from app.core.error_handlers import register_error_handlers
from app.core.security import load_common_passwords
from app.database.session import SessionLocal
from app.services import booking_service, notification_service
from app.routers import admin, admin_events, auth, categories, events, google_auth, system, ticket_type, bookings, payments, webhooks, admin_refunds, tickets, ticket_scan,event_tickets,admin_tickets,organizer_analytics, admin_analytics,admin_system
from app.core.cors import configure_cors

from starlette.middleware.trustedhost import TrustedHostMiddleware
from app.core.security_headers import SecurityHeadersMiddleware

from app.core.logging import configure_logging
from app.core.request_context import RequestContextMiddleware


settings = get_settings()
production = settings.environment == "production"
configure_logging()
EMAIL_DISPATCH_SECONDS = 15


def _release_expired_holds() -> None:
    with SessionLocal() as db:
        booking_service.expire_stale_bookings(db)


async def _dispatch_emails() -> None:
    while True:
        try:
            await asyncio.to_thread(_release_expired_holds)
        except Exception as exc:
            logging.getLogger(__name__).warning("Hold expiry failed (%s)", type(exc).__name__)
        try:
            await asyncio.to_thread(notification_service.dispatch_due, SessionLocal)
        except Exception as exc:  # keep the loop alive; the next round retries
            logging.getLogger(__name__).warning("Email dispatch failed (%s)", type(exc).__name__)
        await asyncio.sleep(EMAIL_DISPATCH_SECONDS)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Fail fast on startup if the password denylist is missing, unreadable, or empty.
    load_common_passwords()
    task = asyncio.create_task(_dispatch_emails()) if settings.email_dispatch_in_api else None
    yield
    if task is not None:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(
    title=settings.app_name,
    description="Event booking and management platform for customers, organizers and administrators.",
    version="0.1.0",
    debug=settings.debug and settings.environment == "development",
    lifespan=lifespan,
    # The interactive docs describe every endpoint: not for the public internet.
    docs_url=None if production else "/docs",
    redoc_url=None if production else "/redoc",
    openapi_url=None if production else "/openapi.json",
)

register_error_handlers(app)
configure_cors(app, settings.cors_origin_list)
app.add_middleware(RequestContextMiddleware)
if production or settings.allowed_host_list:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_host_list)
app.add_middleware(SecurityHeadersMiddleware, hsts=production)  # added last = outermost

app.include_router(system.router)
app.include_router(auth.router, prefix="/api/v1")
app.include_router(google_auth.router, prefix="/api/v1")
app.include_router(admin.router, prefix="/api/v1")
app.include_router(categories.router, prefix="/api/v1")
app.include_router(events.router, prefix="/api/v1")
app.include_router(admin_events.router, prefix="/api/v1")
app.include_router(ticket_type.router, prefix="/api/v1")
app.include_router(bookings.router, prefix="/api/v1")
app.include_router(payments.router, prefix="/api/v1")
app.include_router(webhooks.router, prefix="/api/v1")
app.include_router(admin_refunds.router, prefix="/api/v1")
app.include_router(tickets.router, prefix="/api/v1")
app.include_router(ticket_scan.router, prefix="/api/v1")
app.include_router(event_tickets.router, prefix="/api/v1")
app.include_router(admin_tickets.router, prefix="/api/v1")
app.include_router(organizer_analytics.router, prefix="/api/v1")
app.include_router(admin_analytics.router, prefix="/api/v1")
app.include_router(admin_system.router, prefix="/api/v1")