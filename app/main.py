from fastapi import FastAPI

from app.core.config import get_settings
from app.core.error_handlers import register_error_handlers
from app.routers import admin, admin_events, auth, categories, events, system, ticket_type, bookings, payments, webhooks, admin_refunds, tickets, ticket_scan,event_tickets,admin_tickets,organizer_analytics, admin_analytics
from app.core.cors import configure_cors

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    description="Event booking and management platform for customers, organizers and administrators.",
    version="0.1.0",
    debug=settings.debug and settings.environment == "development",
)

register_error_handlers(app)
configure_cors(app, settings.cors_origin_list)

app.include_router(system.router)
app.include_router(auth.router, prefix="/api/v1")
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