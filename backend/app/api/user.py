from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_admin, get_current_user
from app.models.user import User
from app.schemas.user import (
    UserIdentityResponse,
    UserPermissionListResponse,
    UserPermissionUpdateRequest,
)
from app.services import user_service


router = APIRouter(prefix="/user", tags=["用户信息"])


@router.get("/me", response_model=Response[UserIdentityResponse])
def get_user_info(current_user: User = Depends(get_current_user)):
    return Response.success(data=user_service.get_user_info(current_user))


@router.get("/permissions", response_model=Response[UserPermissionListResponse])
def get_user_permissions(db: Session = Depends(get_db), _: User = Depends(get_current_admin)):
    return Response.success(data=user_service.get_user_permissions(db))


@router.patch("/{user_id}/permissions", response_model=Response[UserIdentityResponse])
def update_user_permissions(
    user_id: str, data: UserPermissionUpdateRequest,
    db: Session = Depends(get_db), current_user: User = Depends(get_current_admin),
):
    return Response.success(message="权限已保存", data=user_service.update_user_permissions(db, user_id, data, current_user))
