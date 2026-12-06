from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.query import CompanyMonthPageFilter, CompanyMonthPageQuery


class BankTransactionQuery(CompanyMonthPageQuery):
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$", description="月份，格式 YYYY-MM")
    direction: Literal["收入", "支出"] | None = None


class BankTransactionFilter(CompanyMonthPageFilter):
    direction: Literal["收入", "支出"] | None = None


class BankTransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    company_id: str
    transaction_no: str
    transaction_date: date
    direction: str
    amount: Decimal
    counterparty_name: str
    remark: str | None
