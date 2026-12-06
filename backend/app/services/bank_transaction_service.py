from sqlalchemy.orm import Session

from app.common.constants import BANK_DIRECTIONS, BusinessPermission
from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.bank_transaction import BankTransaction
from app.models.user import User
from app.schemas.bank_transaction import BankTransactionResponse
from app.services.permission_service import get_business_company_ids, require_business_permission
from app.utils.query import get_month_range, validate_page


def get_bank_transaction_page_list(
    db: Session, current_user: User, company_id: str | None = None, month: str | None = None,
    direction: str | None = None, page: int = 1, page_size: int = 20,
) -> PageResponse[BankTransactionResponse]:
    company_ids = get_business_company_ids(db, current_user, BusinessPermission.BANK_READ, company_id)
    validate_page(page, page_size)
    if direction is not None and direction not in BANK_DIRECTIONS:
        raise BusinessException(message="收支方向应为收入或支出", code=422)
    query = db.query(BankTransaction).filter(
        BankTransaction.company_id.in_(company_ids),
    )
    if month is not None:
        start, end = get_month_range(month)
        query = query.filter(BankTransaction.transaction_date.between(start, end))
    if direction is not None:
        query = query.filter(BankTransaction.direction == direction)
    total = query.count()
    items = query.order_by(
        BankTransaction.transaction_date, BankTransaction.company_id, BankTransaction.transaction_no
    ).offset((page - 1) * page_size).limit(page_size).populate_existing().all()
    return PageResponse[BankTransactionResponse](
        list=[BankTransactionResponse.model_validate(item) for item in items], total=total
    )


def get_bank_transaction(
    db: Session, current_user: User, company_id: str, transaction_no: str,
) -> BankTransactionResponse:
    require_business_permission(db, current_user, company_id, BusinessPermission.BANK_READ)
    item = db.get(BankTransaction, (company_id, transaction_no), populate_existing=True)
    if item is None:
        raise BusinessException(message="银行流水不存在", code=404)
    return BankTransactionResponse.model_validate(item)
