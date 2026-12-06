from hmac import compare_digest

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.database import get_db
from app.models.user import User
from app.services import user_service
from app.services.permission_service import can_manage_agents, is_admin
from app.utils.jwt import credential_version, decode_access_token


bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db),
) -> User:
    """沿用原项目 Bearer Token 鉴权，权限始终读取数据库当前值。"""
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="请登录或重新登录",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if not credentials:
        raise credentials_error
    try:
        payload = decode_access_token(credentials.credentials)
    except InvalidTokenError:
        raise credentials_error from None
    user_id = payload.get("user_id")
    if not isinstance(user_id, str) or not user_id:
        raise credentials_error
    user = user_service.get_current_user(db, user_id)
    proof = payload.get("credential")
    if not user.hashed_password or not isinstance(proof, str) or not compare_digest(
        proof.encode(), credential_version(user.hashed_password).encode()
    ):
        raise credentials_error
    return user


def get_current_admin(user: User = Depends(get_current_user)) -> User:
    if not is_admin(user):
        raise BusinessException(message="只有管理员可以执行此操作", code=403)
    return user


def get_agent_manager(user: User = Depends(get_current_user)) -> User:
    if not can_manage_agents(user):
        raise BusinessException(message="没有 Agent 管理权限", code=403)
    return user

