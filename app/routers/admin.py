from fastapi import APIRouter, Depends, HTTPException, status

from app.database.session import DbSession
from app.dependencies.auth import require_role
from app.models.user import UserRole
from app.schemas.user import RoleUpdate, UserRead
from app.services import user_service

# Router-level dependency: EVERY route in this file is admin-only (deny by default).
router = APIRouter(
    prefix="/admin",
    tags=["Admin"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


@router.patch("/users/{user_id}/role", response_model=UserRead)
def update_user_role(user_id: int, payload: RoleUpdate, db: DbSession):
    """Promote a user to organizer, or set them back to customer."""
    try:
        return user_service.change_role(db, user_id, payload.role)
    except user_service.UserNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    except user_service.AdminRoleProtectedError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admin accounts cannot be modified through this endpoint",
        )