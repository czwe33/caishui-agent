from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.common.constants import BusinessPermission, DIRECTION_EXPENSE, DIRECTION_INCOME
from app.common.exceptions import BusinessException
from app.models.bank_transaction import BankTransaction
from app.models.invoice import Invoice
from app.models.user import User
from app.schemas.summary import AmountSummaryResponse
from app.services.permission_service import get_business_company_ids
from app.utils.query import get_month_range


def get_amount_summary(db: Session, current_user: User, company_id: str | None = None, month: str | None = None) -> AmountSummaryResponse:
    """三项金额分别计算，不将发票和流水关联，不推断付款关系。"""
    invoice_ids = get_business_company_ids(db, current_user, BusinessPermission.INVOICE_READ)
    bank_ids = get_business_company_ids(db, current_user, BusinessPermission.BANK_READ)
    if company_id is not None:
        if company_id not in invoice_ids and company_id not in bank_ids:
            raise BusinessException(message="没有该企业的访问权限", code=403)
        invoice_ids = [item for item in invoice_ids if item == company_id]
        bank_ids = [item for item in bank_ids if item == company_id]
    invoice_query = select(func.sum(Invoice.total_amount)).where(Invoice.company_id.in_(invoice_ids))
    bank_query = select(
        BankTransaction.direction, func.sum(BankTransaction.amount)
    ).where(BankTransaction.company_id.in_(bank_ids))
    if month is not None:
        start, end = get_month_range(month)
        invoice_query = invoice_query.where(Invoice.invoice_date.between(start, end))
        bank_query = bank_query.where(BankTransaction.transaction_date.between(start, end))
    invoice_total = db.scalar(invoice_query)
    bank_totals = dict(db.execute(bank_query.group_by(BankTransaction.direction)).all())
    zero = Decimal("0.00")
    return AmountSummaryResponse(
        company_id=company_id, month=month,
        invoice_total=(invoice_total if invoice_total is not None else zero) if invoice_ids else None,
        bank_income_total=bank_totals.get(DIRECTION_INCOME, zero) if bank_ids else None,
        bank_expense_total=bank_totals.get(DIRECTION_EXPENSE, zero) if bank_ids else None,
    )
