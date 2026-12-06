from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.schemas.auth import LoginRequest, LoginResponse
from app.services import auth_service


router = APIRouter(prefix="/auth", tags=["权限验证"])


@router.post("/login", response_model=Response[LoginResponse])
def login(data: LoginRequest, db: Session = Depends(get_db)):
    return Response.success(message="登录成功", data=auth_service.login(db, data))
