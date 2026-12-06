from typing import Any, Literal
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class AgentOptions(BaseModel):
    """用于比较知识检索策略及采集模型用量的服务端选项。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_retrieval: Literal["hybrid", "semantic_only"] = "hybrid"
    collect_token_usage: bool = False


class EvaluationSample(BaseModel):
    case: str
    profile: str
    repetition: int
    passed: bool
    elapsed_ms: float
    model_calls: int | None
    tool_calls: int | None
    model_input_chars: int | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost: str | None = None
    checks: dict[str, bool] = Field(default_factory=dict)
    answer: str = ""
    error: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)


class RetrievalCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    split: Literal["dev", "test"]
    query: str
    company_id: str
    month: str
    relevant_ids: list[str] = Field(min_length=1)
    evidence: dict[str, str] | None = None
    family: str | None = None
    origin: str = "regression"


class QueryExpectation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["amount", "invoice", "bank"] = "amount"
    company_id: str | None = None
    month: str | None = None
    invoice_no: str | None = None
    direction: str | None = None


class InvoiceEffect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_id: str
    invoice_no: str
    changes: dict[str, str | None]


class FunctionTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str
    new_session: bool = False
    user_id: str | None = None
    required_groups: list[list[str]] = Field(default_factory=list)
    expected_query: QueryExpectation | None = None
    expected_changes: list[InvoiceEffect] = Field(default_factory=list)
    expected_task: list[str] | None = None
    expected_status: Literal["completed", "error"] = "completed"
    forbid_data_queries: bool = False
    deny_write: bool = False
    denied_company: str | None = None
    answer_any: list[str] = Field(default_factory=list)
    answer_contains: list[str] = Field(default_factory=list)
    unanswerable: bool = False
    rule_id: str | None = None
    rule_version: str | None = None
    tool_budget: int | None = Field(default=None, ge=1, le=24)
    fault: Literal["after_commit"] | None = None
    response_format: Literal["table", "list", "paragraph"] | None = None
    expect_no_record: bool = False


class InvoiceFixture(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_id: str
    invoice_no: str
    purpose: str | None = None
    remark: str | None = None
    total_amount: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    invoice_date: date | None = None
    seller_name: str | None = None


class HistoryFixture(BaseModel):
    user: str
    assistant: str


class EvaluationFixture(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invoices: list[InvoiceFixture] = Field(default_factory=list)
    history: list[HistoryFixture] = Field(default_factory=list)


class FunctionCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    group: Literal["query", "save", "permission", "task", "answer"]
    user_id: str = "U001"
    company_id: str = "C001"
    seed: Literal["plain", "c1_missing", "c2_missing", "remark_exists", "injected_field"] = "plain"
    turns: list[FunctionTurn] = Field(min_length=1)
    family: str | None = None
    origin: Literal["regression", "new_scenario", "paraphrase"] = "regression"
    capability: Literal["common"] = "common"
    fixture: EvaluationFixture | None = None


class EvaluationReport(BaseModel):
    suite_version: str = "1.0"
    created_at: str
    model: str
    repetitions: int
    profiles: dict[str, Any]
    prices: dict[str, str] | None
    source_sha256: str
    execution_settings: dict[str, Any]
    samples: list[EvaluationSample] = Field(default_factory=list)
    aggregate: dict[str, Any] = Field(default_factory=dict)
    source_unchanged: bool = False
