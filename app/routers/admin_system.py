"""Operational visibility for administrators. Counts and statuses only: no secrets, no data."""
from fastapi import APIRouter
from pydantic import BaseModel

from app.database.session import DbSession
from app.dependencies.auth import AdminUser
from app.services import system_status_service

router = APIRouter(prefix="/admin/system", tags=["Admin system"])


class BackgroundJobs(BaseModel):
    status: str  # ok | stale | unknown
    heartbeat_age_seconds: int | None


class Outbox(BaseModel):
    pending: int
    overdue: int
    failed: int
    oldest_pending_age_seconds: int | None


class SystemStatus(BaseModel):
    database: str
    redis: str  # up | down | disabled
    background_jobs: BackgroundJobs
    email_outbox: Outbox


@router.get("/status", response_model=SystemStatus)
def system_status(admin: AdminUser, db: DbSession):
    return system_status_service.snapshot(db)