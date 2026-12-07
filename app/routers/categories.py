from fastapi import APIRouter

from app.database.session import DbSession
from app.schemas.category import CategoryRead
from app.services import category_service

router = APIRouter(prefix="/categories", tags=["Categories"])


@router.get("", response_model=list[CategoryRead])
def list_categories(db: DbSession):
    """Public list, used to fill filter dropdowns."""
    return category_service.list_categories(db)