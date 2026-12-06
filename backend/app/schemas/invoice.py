from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictStr, model_validator
from app.common.constants import (
    FIELD_MATCH_ALL,
    FIELD_MATCH_ANY,
    FILL_STATUS_ALL,
    FILL_STATUS_EMPTY,
    FILL_STATUS_FILLED,
)
from app.schemas.query import CompanyMonthPageFilter


class InvoiceQuery(CompanyMonthPageFilter):
    """省略范围表示全部；自然语言是否已明确范围由模型结合对话确定。"""

    purpose_status: Literal[FILL_STATUS_ALL, FILL_STATUS_EMPTY, FILL_STATUS_FILLED] = FILL_STATUS_ALL
    remark_status: Literal[FILL_STATUS_ALL, FILL_STATUS_EMPTY, FILL_STATUS_FILLED] = FILL_STATUS_ALL
    field_match: Literal[FIELD_MATCH_ALL, FIELD_MATCH_ANY] = Field(default=FIELD_MATCH_ALL, description="用途和备注条件同时满足，或任一满足")
    min_amount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2, description="金额下限，包含边界")
    max_amount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2, description="金额上限，包含边界")

    @model_validator(mode="after")
    def validate_amount_range(self):
        if self.min_amount is not None and self.max_amount is not None and self.min_amount > self.max_amount:
            raise ValueError("金额下限不能大于上限")
        return self


class InvoicePeriodResponse(BaseModel):
    company_id: str
    company_name: str
    month: str
    invoice_count: int


class InvoiceScopeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str | None = Field(default=None, min_length=1, max_length=32, description="省略时查询当前用户可访问的全部企业")


class InvoiceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    company_id: str
    invoice_no: str
    invoice_date: date
    seller_name: str
    item_name: str
    total_amount: Decimal
    purpose: str | None
    remark: str | None


class InvoiceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: StrictStr | None = Field(default=None, max_length=500, description="仅要求修改用途时传入；未要求修改时省略，null表示明确清空，不是保持不变")
    remark: StrictStr | None = Field(default=None, max_length=500, description="仅要求修改备注时传入；未要求修改时省略，null表示明确清空，不是保持不变")

    @model_validator(mode="after")
    def validate_changes(self):
        """未传字段保持原值；显式 null 表示清空，禁止空请求。"""
        if not self.model_fields_set:
            raise ValueError("请提供要修改的用途或备注")
        return self
