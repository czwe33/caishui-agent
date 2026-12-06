from decimal import Decimal

from pydantic import BaseModel


class AmountSummaryResponse(BaseModel):
    company_id: str | None
    month: str | None
    invoice_total: Decimal | None
    bank_income_total: Decimal | None
    bank_expense_total: Decimal | None
