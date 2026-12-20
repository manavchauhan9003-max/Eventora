from fastapi import APIRouter, Depends

from app.database.session import DbSession
from app.dependencies.auth import require_role
from app.models.user import UserRole
from app.schemas.ticket import AdminTicketStatsRead
from app.services import ticket_report_service

router = APIRouter(
    prefix="/admin/tickets",
    tags=["Admin: tickets"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


@router.get("/stats", response_model=AdminTicketStatsRead)
def ticket_stats(db: DbSession):
    """System-wide ticket totals and scan outcomes."""
    return AdminTicketStatsRead.model_validate(ticket_report_service.admin_stats(db))