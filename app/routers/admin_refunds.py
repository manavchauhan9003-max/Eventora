from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.database.session import DbSession
from app.dependencies.auth import require_role
from app.models.payment import RefundStatus
from app.models.user import UserRole
from app.schemas.common import Page, PageNumber, PageSize
from app.schemas.payment import RefundRead
from app.services import refund_service

router = APIRouter(
    prefix="/admin/refunds",
    tags=["Admin: refunds"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


@router.get("", response_model=Page[RefundRead])
def list_refunds(
    db: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    status_filter: Annotated[RefundStatus | None, Query(alias="status")] = None,
):
    """Every refund, newest first. Filter by `status=failed` to find ones needing attention."""
    refunds, total = refund_service.list_refunds(db, status_filter, page, page_size)
    return Page[RefundRead](
        items=[RefundRead.model_validate(r) for r in refunds], total=total, page=page, page_size=page_size
    )