from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.common.constants import CloseStatus, INVOICE_FIELD_PURPOSE, INVOICE_FIELD_REMARK
from app.schemas.query import CompanyMonthQuery


class ReviewIssue(BaseModel):
    id: str
    domain: Literal["invoice"]
    message: str
    status: CloseStatus = CloseStatus.OPEN
    reason: str | None = None
    invoice_no: str | None = None


class MonthlyCloseResponse(CompanyMonthQuery):
    id: str
    status: CloseStatus
    issues: list[ReviewIssue]


class CloseCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=1, max_length=200)


class InvoiceIssueRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    invoice_no: str = Field(min_length=1, max_length=32)


InvoiceIssueField = Literal[INVOICE_FIELD_PURPOSE, INVOICE_FIELD_REMARK]


class InvoiceIssueItem(InvoiceIssueRequest):
    fields: list[InvoiceIssueField] = Field(min_length=1, max_length=2)


class InvoiceIssuesRequest(CompanyMonthQuery):
    model_config = ConfigDict(extra="forbid")

    invoices: list[InvoiceIssueItem] = Field(min_length=1, max_length=100)
    reopen_cancelled: bool = False


class CloseTaskListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str | None = Field(default=None, min_length=1, max_length=32)
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")


class CloseIssueReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(min_length=1, max_length=36)
    issue_id: str = Field(min_length=1, max_length=160)


class CloseIssueSnapshot(CompanyMonthQuery):
    task_id: str
    company_name: str
    issue: ReviewIssue


class PendingIssueResponse(CloseIssueSnapshot):
    can_cancel: bool


class PendingIssueCancelRequest(CloseCancelRequest):
    issue_id: str = Field(min_length=1, max_length=160)


class CloseTaskIssueCancelRequest(CompanyMonthQuery, CloseCancelRequest):
    task_id: str = Field(min_length=1, max_length=36)
    issue_id: str = Field(min_length=1, max_length=160)
