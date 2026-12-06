from contextlib import contextmanager

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.models.company import Company
from app.models.user import User


@contextmanager
def business_write(db: Session, company_id: str, user_id: str, failure_message: str = "写入未能确认，请查询当前记录核实"):
    """统一获取企业、用户锁。调用方随后校验权限，锁任务和业务行，再写入和核验。"""
    try:
        if db.get(Company, company_id, with_for_update=True) is None:
            raise BusinessException(message="企业不存在", code=404)
        user = db.get(User, user_id, with_for_update=True, populate_existing=True)
        if user is None:
            raise BusinessException(message="当前用户不存在", code=401)
        db.info["business_write_user"] = user
        yield user
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise BusinessException(message=failure_message, code=500) from exc
    except Exception:
        db.rollback()
        raise
    finally:
        db.info.pop("business_write_user", None)
