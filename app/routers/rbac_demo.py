from typing import Annotated

from fastapi import APIRouter, Depends

from app.dependencies.auth import require_role
from app.models.user import User
from app.schemas.user import AccessDemoResponse

router = APIRouter(prefix="/rbac-demo", tags=["RBAC demo"])


@router.get("/customer", response_model=AccessDemoResponse)
def customer_area(user: Annotated[User, Depends(require_role("customer"))]):
    return AccessDemoResponse(message="Customer area", user_id=user.id, role=user.role)


@router.get("/organizer", response_model=AccessDemoResponse)
def organizer_area(user: Annotated[User, Depends(require_role("organizer", "admin"))]):
    return AccessDemoResponse(message="Organizer area (organizers and admins)", user_id=user.id, role=user.role)


@router.get("/admin", response_model=AccessDemoResponse)
def admin_area(user: Annotated[User, Depends(require_role("admin"))]):
    return AccessDemoResponse(message="Admin area", user_id=user.id, role=user.role)