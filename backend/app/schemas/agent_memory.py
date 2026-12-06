from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from langchain_core.tools import InjectedToolCallId
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.monthly_close import CloseIssueReference


MemoryKind = Literal["preference", "presentation", "report", "bookmark"]
MemoryActivity = Literal["invoice", "bank", "summary", "pending_issue", "rules"]
MemoryStatus = Literal["active", "disabled", "deleted"]
CompanyId = Annotated[str, Field(min_length=1, max_length=32)]
MemoryName = Annotated[str, Field(min_length=1, max_length=100)]
MemoryInstruction = Annotated[str, Field(min_length=1, max_length=200)]


class MemorySchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TextPreferenceMemory(MemorySchema):
    kind: Literal["preference"]
    content: str = Field(min_length=1, max_length=1000)


class PresentationMemory(MemorySchema):
    kind: Literal["presentation"]
    format: MemoryInstruction | None = None
    detail: MemoryInstruction | None = None
    order: MemoryInstruction | None = None

    @model_validator(mode="after")
    def validate_fields(self):
        if not any((self.format, self.detail, self.order)):
            raise ValueError("请指定至少一项展示约定")
        return self


class ReportMemory(MemorySchema):
    kind: Literal["report"]
    metrics: list[MemoryInstruction] = Field(min_length=1, max_length=10)
    format: MemoryInstruction | None = None

    @model_validator(mode="after")
    def validate_metrics(self):
        if len(set(self.metrics)) != len(self.metrics):
            raise ValueError("报告指标不能重复")
        return self


class BookmarkMemory(MemorySchema):
    kind: Literal["bookmark"]
    issue: CloseIssueReference | None = None
    file_id: UUID | None = None

    @model_validator(mode="after")
    def validate_source(self):
        if bool(self.issue) == bool(self.file_id):
            raise ValueError("请选择一条待办或一个附件")
        return self


MemoryValue = Annotated[
    TextPreferenceMemory | PresentationMemory | ReportMemory | BookmarkMemory,
    Field(discriminator="kind"),
]


class MemoryItem(MemorySchema):
    name: MemoryName | None = None
    value: MemoryValue
    company_id: CompanyId | None = None
    activity: MemoryActivity | None = None

    @model_validator(mode="after")
    def validate_name(self):
        if self.name is None:
            if not isinstance(self.value, TextPreferenceMemory):
                raise ValueError("请填写名称")
            self.name = " ".join(self.value.content.split())[:60]
        return self


class MemorySave(MemorySchema):
    item: MemoryItem
    memory_id: UUID | None = None
    expected_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_version(self):
        if bool(self.memory_id) != bool(self.expected_version):
            raise ValueError("更正档案时请同时提交编号和当前版本")
        return self


class MemorySaveRequest(MemorySave):
    operation_id: UUID | None = None


class AgentMemorySave(MemorySave):
    source_quote: str = Field(min_length=1, max_length=500)
    tool_call_id: Annotated[str, InjectedToolCallId]


class LearnPreference(MemorySchema):
    source_quote: str = Field(min_length=1, max_length=500)
    tool_call_id: Annotated[str, InjectedToolCallId]


class MemoryStateChange(MemorySchema):
    status: MemoryStatus
    expected_version: int = Field(ge=1)


class MemoryStateRequest(MemoryStateChange):
    operation_id: UUID | None = None


class AgentMemoryStateChange(MemoryStateChange):
    memory_id: UUID
    source_quote: str = Field(min_length=1, max_length=500)
    tool_call_id: Annotated[str, InjectedToolCallId]


class MemoryQuery(MemorySchema):
    name: MemoryName | None = None
    kind: MemoryKind | None = None
    company_id: CompanyId | None = None
    activity: MemoryActivity | None = None
    include_disabled: bool = False
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=10, ge=1, le=50)


class MemorySource(MemorySchema):
    kind: Literal["chat", "settings", "learned"]
    session_id: UUID | None = None
    run_id: UUID | None = None
    supplement_id: UUID | None = None
    quote: str | None = None
    previous_run_id: UUID | None = None


class MemoryResponse(MemorySchema):
    id: UUID
    item: MemoryItem | None
    status: MemoryStatus
    version: int
    source: MemorySource | None
    updated_at: datetime


class MemoryRevisionResponse(MemorySchema):
    version: int
    operation: Literal["save", "active", "disabled", "deleted"]
    item: MemoryItem | None = None
    source: MemorySource | None = None
    recorded_at: datetime


class HistoryRecallQuery(MemorySchema):
    query: str | None = Field(default=None, min_length=1, max_length=120)
    company_id: CompanyId | None = None
    month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    page: int = Field(default=1, ge=1, le=100)

    @model_validator(mode="after")
    def validate_filter(self):
        if not any((self.query, self.company_id, self.month)):
            raise ValueError("请提供关键词、企业或月份")
        return self
