from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.models.user import User
from app.schemas.auth import LoginRequest, LoginResponse
from app.services.user_service import get_user_info
from app.utils.jwt import create_access_token
from app.utils.password import verify_password


def login(db: Session, data: LoginRequest) -> LoginResponse:
    user = db.get(User, data.username)
    password = data.password.get_secret_value()
    if not user or not user.hashed_password or not verify_password(password, user.hashed_password):
        raise BusinessException(message="账号或密码错误", code=401)
    return LoginResponse(token=create_access_token(user.id, user.hashed_password), user=get_user_info(user))
