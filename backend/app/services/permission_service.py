from sqlalchemy.orm import Session

from app.common.constants import ADMIN_ONLY_PERMISSIONS, BusinessPermission, ROLE_ADMIN
from app.common.exceptions import BusinessException
from app.models.company import Company
from app.models.user import User
from app.services.user_service import get_current_user


def is_admin(user: User) -> bool:
    """角色只用于授权管理和知识库入口；业务读写一律按企业权限判断，不做角色绕过。"""
    return user.role == ROLE_ADMIN


def can_manage_agents(user: User) -> bool:
    return is_admin(user) or user.can_manage_agents is True


def company_permissions(user: User, company_id: str) -> frozenset[str]:
    value = user.permissions.get(company_id)
    granted = frozenset(value) if isinstance(value, list) else frozenset()
    return granted if is_admin(user) else granted - ADMIN_ONLY_PERMISSIONS


def has_company_access(user: User, company_id: str) -> bool:
    return bool(company_permissions(user, company_id))


def has_business_permission(user: User, company_id: str, permission: BusinessPermission) -> bool:
    return permission in company_permissions(user, company_id)


def require_business_permission(db: Session, current_user: User, company_id: str, permission: BusinessPermission):
    message = "没有该企业的修改权限" if permission == BusinessPermission.INVOICE_EDIT else "没有该企业的对应业务权限"
    return require_company_access(db, current_user, company_id, permission, message=message)


def require_company_access(db: Session, current_user: User, company_id: str, *permissions: BusinessPermission,
                           message: str = "没有该企业的访问权限"):
    """指定操作时校验许可的权限项。仅定位企业范围时要求至少一项有效授权。"""
    user = get_current_user(db, current_user.id)
    granted = company_permissions(user, company_id)
    if not granted or (permissions and granted.isdisjoint(permissions)):
        raise BusinessException(message=message, code=403)
    company = db.get(Company, company_id)
    if company is None:
        raise BusinessException(message="企业不存在", code=404)
    return company


def get_business_company_ids(db: Session, current_user: User, permission: BusinessPermission, company_id: str | None = None):
    if company_id is not None:
        require_business_permission(db, current_user, company_id, permission)
        return [company_id]
    user = get_current_user(db, current_user.id)
    ids = [item for item in user.permissions if has_business_permission(user, item, permission)]
    return [item.id for item in db.query(Company).filter(Company.id.in_(ids)).all()]


def accessible_company_ids(user: User) -> list[str]:
    return [company_id for company_id in user.permissions if has_company_access(user, company_id)]
