from datetime import datetime, timedelta, timezone
from hmac import digest

import jwt

from app.common.exceptions import BusinessException
from app.config import settings


def credential_version(hashed_password: str) -> str:
    """绑定已验证的登录凭据，重设密码后使旧 token 失效。"""
    return digest(settings.JWT_SECRET_KEY.encode(), hashed_password.encode(), "sha256").hex()


def create_access_token(user_id: str, hashed_password: str) -> str:
    """沿用原项目创建 JWT 的方式，业务用户编号保留为字符串。"""
    if not settings.JWT_SECRET_KEY:
        raise BusinessException(message="请先配置 JWT_SECRET_KEY", code=503)
    expire = datetime.now(timezone.utc) + timedelta(hours=settings.JWT_EXPIRE_HOURS)
    payload = {"user_id": user_id, "exp": expire, "credential": credential_version(hashed_password)}
    return jwt.encode(payload, key=settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """解析并验证 JWT，身份及有效期必须由服务端签发。"""
    if not settings.JWT_SECRET_KEY:
        raise BusinessException(message="请先配置 JWT_SECRET_KEY", code=503)
    return jwt.decode(
        token,
        key=settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
        options={"require": ["user_id", "exp", "credential"]},
    )
