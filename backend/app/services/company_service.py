from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.constants import BusinessPermission
from app.models.company import Company
from app.models.user import User
from app.schemas.company import CompanyResponse
from app.services.permission_service import accessible_company_ids, get_business_company_ids
from app.services.user_service import get_current_user


def _get_companies(db, company_ids):
    items = db.scalars(select(Company).where(Company.id.in_(company_ids)).order_by(Company.id)).all()
    return [CompanyResponse.model_validate(item) for item in items]


def get_company_list(db: Session, current_user: User, permission: BusinessPermission | None = None) -> list[CompanyResponse]:
    """仅返回当前用户具有读取权限的企业。"""
    if permission is None:
        company_ids = accessible_company_ids(get_current_user(db, current_user.id))
    else:
        company_ids = get_business_company_ids(db, current_user, permission)
    return _get_companies(db, company_ids)


def get_agent_companies(db: Session, user: User) -> list[CompanyResponse]:
    return _get_companies(db, accessible_company_ids(user))
