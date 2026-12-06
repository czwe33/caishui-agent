from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.common.constants import (
    EDITABLE_INVOICE_FIELDS,
    GAP_CHECK_AUTO,
    GAP_CHECK_READ_ONLY,
    GAP_CHECK_SKIP,
    INVOICE_FIELD_PURPOSE,
    INVOICE_FIELD_REMARK,
)
from app.schemas.invoice import InvoiceQuery, InvoiceUpdateRequest
from app.schemas.agent_definition import AgentId, CapabilityId, ConfigDraftRef
from app.schemas.query import CompanyMonthFilter, CompanyMonthQuery, CompanyMonthPageQuery
from app.schemas.monthly_close import CloseIssueReference, CloseIssueSnapshot


InvoiceEditableField = Literal[INVOICE_FIELD_PURPOSE, INVOICE_FIELD_REMARK]
GapCheckMode = Literal[GAP_CHECK_AUTO, GAP_CHECK_READ_ONLY, GAP_CHECK_SKIP]
GAP_CHECK_DESCRIPTION = "默认查票后检查并记待办。明确不登记时用 read_only，明确不检查或仅为写入定位、核实时用 skip。"


class ChatRequest(BaseModel):
    """客户端只提交新消息，历史与身份由服务端取得。"""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    session_id: UUID | None = None
    agent_id: AgentId | None = None
    target_agent_id: AgentId | None = None
    skill_ids: list[CapabilityId] = Field(default_factory=list, max_length=8)
    company_id: str | None = Field(default=None, min_length=1, max_length=32)
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    task_reference: CloseIssueReference | None = None
    file_ids: list[UUID] = Field(default_factory=list, max_length=8)

    @field_validator("message")
    @classmethod
    def validate_message(cls, value):
        if not value.strip():
            raise ValueError("请输入对话内容")
        return value


class ChatSupplementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(default="", max_length=4000)
    file_ids: list[UUID] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_content(self):
        if not self.message and not self.file_ids:
            raise ValueError("请填写补充内容或添加附件")
        return self


class ChatSupplement(BaseModel):
    id: UUID
    message: str
    file_ids: list[UUID] = Field(default_factory=list)
    file_names: list[str] = Field(default_factory=list)


class ChatMention(BaseModel):
    kind: Literal["agent", "skill"]
    name: str


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    run_id: UUID | None = None
    config_drafts: list[ConfigDraftRef] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    status: Literal["completed", "paused", "error", "cancelled"] = "completed"
    elapsed_ms: float | None = Field(default=None, ge=0)
    supplements: list[ChatSupplement] = Field(default_factory=list)
    mentions: list[ChatMention] = Field(default_factory=list)
    task_reference: CloseIssueSnapshot | None = None
    file_names: list[str] = Field(default_factory=list)


class ChatResponse(BaseModel):
    session_id: UUID
    run_id: UUID
    content: str


class PausedTask(BaseModel):
    run_id: UUID
    message: str
    file_names: list[str] = Field(default_factory=list)
    content: str = ""
    stage: str = ""
    elapsed_ms: float | None = Field(default=None, ge=0)
    supplements: list[ChatSupplement] = Field(default_factory=list)
    mentions: list[ChatMention] = Field(default_factory=list)
    task_reference: CloseIssueSnapshot | None = None


class SessionResponse(BaseModel):
    session_id: UUID
    messages: list[ChatMessage]
    title: str = ""
    agent_id: AgentId | None = None
    paused_task: PausedTask | None = None
    active_task: PausedTask | None = None


class SessionListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class SessionSummary(BaseModel):
    session_id: UUID
    title: str
    create_time: datetime
    update_time: datetime
    running: bool = False


class AgentEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["status", "tool_start", "tool_end", "token", "done", "error"]
    session_id: UUID | None = None
    run_id: UUID | None = None
    config_drafts: list[ConfigDraftRef] | None = None
    name: str | None = None
    label: str | None = None
    preview: str | None = None
    content: str | None = None
    message: str | None = None
    code: int | None = None
    status: Literal["completed", "error", "paused"] | None = None
    elapsed_ms: float | None = Field(default=None, ge=0)
    supplements: list[ChatSupplement] | None = None
    file_names: list[str] | None = None
    task_reference: CloseIssueSnapshot | None = None
    mentions: list[ChatMention] | None = None


class ToolResponse(BaseModel):
    ok: bool
    code: int
    message: str
    data: Any = None


class NoArgsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ContextSourceQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: UUID | None = None
    historical: bool = False
    message_id: UUID | None = None
    query: str | None = Field(default=None, min_length=1, max_length=100)
    run_id: UUID | None = None
    tool_call_id: str | None = Field(default=None, min_length=1, max_length=200)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=1200, ge=1, le=2000)

    @model_validator(mode="after")
    def validate_source(self):
        if bool(self.run_id) != bool(self.tool_call_id) or sum(bool(value) for value in (self.message_id, self.query, self.run_id)) != 1:
            raise ValueError("请选择一个消息编号、会话搜索词或完整的运行及工具调用编号")
        return self


class InvoiceKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str = Field(min_length=1, max_length=32)
    invoice_no: str = Field(min_length=1, max_length=32)


class InvoiceSaveRequest(InvoiceKeyRequest):
    changes: InvoiceUpdateRequest


class AgentMonthScope(CompanyMonthFilter):
    """区分未提供月份与明确查询全部；不改变管理接口的可选筛选。"""

    all_months: bool = Field(default=False, description="仅用户明确全部月份时为true；未说月份不能当作全部，请先追问。")

    @model_validator(mode="after")
    def validate_month_scope(self):
        if self.month is None and not self.all_months:
            raise ValueError("请先向用户明确月份；明确全部月份才可使用all_months=true")
        if self.month is not None and self.all_months:
            raise ValueError("具体月份与全部月份不能同时指定")
        return self


class AgentInvoiceQuery(InvoiceQuery, AgentMonthScope):
    """Agent查询保留全部筛选能力，但必须明确月份范围。"""

    invoice_nos: list[str] | None = Field(default=None, min_length=1, max_length=100)
    gap_check: GapCheckMode = Field(default=GAP_CHECK_AUTO, description=GAP_CHECK_DESCRIPTION)


class AgentInvoiceDetailRequest(InvoiceKeyRequest):
    gap_check: GapCheckMode = Field(default=GAP_CHECK_AUTO, description=GAP_CHECK_DESCRIPTION)


class InvoiceGapCheckRequest(CompanyMonthQuery):
    invoice_nos: list[str] | None = Field(
        default=None, min_length=1, max_length=100, description="用户指定的发票编号；省略时检查该月全部发票"
    )
    fields: list[InvoiceEditableField] = Field(
        default_factory=lambda: list(EDITABLE_INVOICE_FIELDS), min_length=1, max_length=2,
        description="用户限定检查用途或备注时只传对应字段"
    )
    record_task: bool = Field(default=True, description="用户明确只检查、不记录待办时传 false")


class InvoiceGapCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    field: InvoiceEditableField
    min_amount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    max_amount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)

    @model_validator(mode="after")
    def validate_range(self):
        if self.min_amount is not None and self.max_amount is not None and self.min_amount > self.max_amount:
            raise ValueError("金额下限不能大于上限")
        return self


class InvoiceGapPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["applicable", "out_of_scope", "uncertain"]
    checks: list[InvoiceGapCondition] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_checks(self):
        if (self.status == "applicable") != bool(self.checks):
            raise ValueError("只有适用的规则才应提供筛选条件")
        return self


class BankKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: str = Field(min_length=1, max_length=32)
    transaction_no: str = Field(min_length=1, max_length=32)


class RuleSearchRequest(CompanyMonthQuery):
    query: str = Field(min_length=1, max_length=1000)


class ChildRunSummary(BaseModel):
    run_id: UUID
    agent_id: AgentId
    name: str
    status: str


class RunResponse(BaseModel):
    """完整证据与客户端工具预览分开；模型输入和工具输出保持原结构。"""

    run_id: UUID
    session_id: UUID
    agent_id: AgentId | None = None
    parent_run_id: UUID | None = None
    delegation_key: str | None = None
    children: list[ChildRunSummary] = Field(default_factory=list)
    status: str
    request: dict[str, Any]
    model_calls: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    memories: dict[str, Any]
    company_ids: list[str]
    answer: str = ""
    error: str | None = None
    events: list[AgentEvent] = Field(default_factory=list)
