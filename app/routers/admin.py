from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database.session import DbSession
from app.dependencies.auth import require_role
from app.models.user import UserRole
from app.schemas.category import CategoryRead, CategoryWrite
from app.schemas.common import Page, PageNumber, PageSize, PathId
from app.schemas.user import RoleUpdate, UserRead
from app.services import category_service, user_service

# Router-level dependency: EVERY route in this file is admin-only (deny by default).
router = APIRouter(
    prefix="/admin",
    tags=["Admin"],
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)


@router.get("/users", response_model=Page[UserRead])
def list_users(
    db: DbSession,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    role: UserRole | None = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
):
    """Admin-only user directory with optional name/email search and role filter."""
    users, total = user_service.list_users(db, q=q, role=role, page=page, page_size=page_size)
    return Page[UserRead](
        items=[UserRead.model_validate(u) for u in users],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.patch("/users/{user_id}/role", response_model=UserRead)
def update_user_role(user_id: PathId, payload: RoleUpdate, db: DbSession):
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


@router.post(
    "/categories", response_model=CategoryRead, status_code=status.HTTP_201_CREATED
)
def create_category(payload: CategoryWrite, db: DbSession):
    try:
        return category_service.create_category(db, payload.name)
    except category_service.CategoryAlreadyExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Category already exists"
        )


@router.patch("/categories/{category_id}", response_model=CategoryRead)
def rename_category(category_id: PathId, payload: CategoryWrite, db: DbSession):
    try:
        return category_service.rename_category(db, category_id, payload.name)
    except category_service.CategoryNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Category not found"
        )
    except category_service.CategoryAlreadyExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Category already exists"
        )
