from sqlalchemy.orm import Session

from app.common.constants import ADMIN_ONLY_PERMISSIONS, PERMISSION_PREREQUISITES, ROLE_ADMIN
from app.common.exceptions import BusinessException
from app.models.company import Company
from app.models.permission_change import PermissionChange
from app.models.user import User
from app.schemas.company import CompanyResponse
from app.schemas.user import (
    UserIdentityResponse,
    UserPermissionListResponse,
    UserPermissionUpdateRequest,
)


def get_current_user(db: Session, user_id: str) -> User:
    """身份仅由服务端传入，权限始终读取数据库当前值。"""
    if not user_id:
        raise BusinessException(message="请先登录", code=401)
    locked_user = db.info.get("business_write_user")
    if locked_user is not None and locked_user.id == user_id:
        return locked_user
    user = db.get(User, user_id, populate_existing=True)
    if user is None:
        raise BusinessException(message="当前用户不存在", code=401)
    return user


def get_user_info(user: User) -> UserIdentityResponse:
    identity = UserIdentityResponse.model_validate(user)
    if user.role == ROLE_ADMIN:
        identity.can_manage_agents = True
    return identity


def get_user_permissions(db: Session) -> UserPermissionListResponse:
    """管理入口列出系统内的企业，供管理员分配权限。"""
    users = db.query(User).order_by(User.id).all()
    companies = db.query(Company).order_by(Company.id).all()
    return UserPermissionListResponse(
        users=[get_user_info(user) for user in users],
        companies=[CompanyResponse.model_validate(company) for company in companies],
        permission_prerequisites=PERMISSION_PREREQUISITES,
        admin_only_permissions=sorted(ADMIN_ONLY_PERMISSIONS),
    )


def update_user_permissions(
    db: Session, user_id: str, data: UserPermissionUpdateRequest, operator: User,
) -> UserIdentityResponse:
    """仅修改本次传入的授权，分别记录企业和系统级权限变化。"""
    user = db.query(User).filter(User.id == user_id).populate_existing().with_for_update().one_or_none()
    if user is None:
        raise BusinessException(message="用户不存在", code=404)
    if user.role == ROLE_ADMIN and data.can_manage_agents is not None:
        raise BusinessException(message="管理员默认拥有 Agent 管理权限", code=422)

    company_ids = {
        company_id for (company_id,) in db.query(Company.id).filter(Company.id.in_(data.permissions)).all()
    }
    if data.permissions.keys() - company_ids:
        raise BusinessException(message="权限配置中包含不存在的企业", code=400)

    permissions = dict(user.permissions)
    changes = {}
    for company_id, permission in data.permissions.items():
        before = set(permissions.get(company_id, []))
        after = set(permission or [])
        if any(item in after and parent not in after for item, parent in PERMISSION_PREREQUISITES.items()):
            raise BusinessException(message="请同时勾选操作需要的查看权限", code=422)
        if user.role != ROLE_ADMIN and not ADMIN_ONLY_PERMISSIONS.isdisjoint(after):
            raise BusinessException(message="该权限只能分配给管理员", code=422)
        if before != after:
            changes[company_id] = {"before": sorted(before), "after": sorted(after)}
        if not after:
            permissions.pop(company_id, None)
        else:
            permissions[company_id] = sorted(after)

    user.permissions = permissions
    system_changes = None
    if data.can_manage_agents is not None and data.can_manage_agents != user.can_manage_agents:
        system_changes = {"can_manage_agents": {"before": user.can_manage_agents, "after": data.can_manage_agents}}
        user.can_manage_agents = data.can_manage_agents
    if changes or system_changes:
        db.add(PermissionChange(operator_id=operator.id, user_id=user.id, changes=changes, system_changes=system_changes))
    result = get_user_info(user)
    db.commit()
    return result

