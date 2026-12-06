from sqlalchemy import Boolean, CheckConstraint, JSON, String, false
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.common.constants import BusinessPermission, ROLE_USER, USER_ROLES, sql_in_clause
from app.database import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(sql_in_clause("role", USER_ROLES), name="ck_users_role"),
        {"comment": "用户及企业访问权限"},
    )

    id: Mapped[str] = mapped_column(
        String(32), primary_key=True, comment="用户编号，如U001"
    )
    name: Mapped[str] = mapped_column(
        String(50), nullable=False, comment="用户名称"
    )
    role: Mapped[str] = mapped_column(
        String(16), default=ROLE_USER, server_default=ROLE_USER, nullable=False, comment="user 普通用户，admin 管理员"
    )
    hashed_password: Mapped[str | None] = mapped_column(String(200), comment="登录密码哈希")
    can_manage_agents: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False, comment="管理员单独授予的 Agent 管理权限"
    )
    permissions: Mapped[dict[str, list[str]]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
        comment="按企业保存明确授予的业务权限列表",
    )

    @validates("permissions")
    def validate_permissions(self, key: str, value: dict):
        """权限使用统一取值；企业是否存在由业务服务另行检查。"""
        if not isinstance(value, dict):
            raise ValueError("权限必须为企业编号到权限值的字典")
        for company_id, permission in value.items():
            if not isinstance(company_id, str) or not company_id.strip():
                raise ValueError("权限中的企业编号不能为空")
            if not isinstance(permission, list) or any(
                not isinstance(item, str) or item not in tuple(BusinessPermission) for item in permission
            ):
                raise ValueError("企业权限必须是有效的业务权限列表")
        return value
