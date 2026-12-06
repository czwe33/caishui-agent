from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.config import KBSearchStrategy


AgentId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,36}$")]
CapabilityId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_:-]{1,64}$")]
RuleId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
DraftNote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
DEFAULT_AGENT_ID = "A000"
MAX_AGENT_CAPABILITIES = 80
MAX_AGENT_MEMBERS = 20


class AgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=500)
    system_prompt: str = Field(default="", max_length=6000)
    model_profile: str = Field(default="default", min_length=1, max_length=40)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tool_calls: int | None = Field(default=None, ge=0, le=100)
    read_max_retries: int | None = Field(default=None, ge=0, le=5)
    kb_search_strategy: KBSearchStrategy | None = None
    recursion_limit: int | None = Field(default=None, ge=12, le=500)
    enabled: bool = True
    admin_only: bool = False
    read_only: bool = True
    capability_ids: list[CapabilityId] = Field(default_factory=list, max_length=MAX_AGENT_CAPABILITIES)
    delegate_ids: list[AgentId] = Field(default_factory=list, max_length=MAX_AGENT_MEMBERS)


class AgentUpdate(AgentRequest):
    revision: int = Field(ge=1)


class CapabilityStatus(BaseModel):
    enabled: bool
    revision: int = Field(ge=1)


class AgentChoice(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: AgentId
    name: str
    description: str


class SkillChoice(BaseModel):
    id: CapabilityId
    name: str


class AgentMentionMember(AgentChoice):
    skills: list[SkillChoice]


class AgentMentionChoices(BaseModel):
    skills: list[SkillChoice]
    members: list[AgentMentionMember]


class AgentDetail(AgentRequest):
    model_config = ConfigDict(from_attributes=True)

    id: AgentId
    revision: int


class AgentRevisionDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    revision: int
    config: AgentRequest
    create_time: datetime


class AgentPreviewRequest(AgentRequest):
    agent_id: AgentId | None = None
    delegated: bool = False


class AgentPreviewTool(BaseModel):
    id: CapabilityId
    name: str
    group: str
    permissions: list[str]
    permission_scope: str
    requires_attachment: bool = False


class AgentPreview(BaseModel):
    configuration: AgentRequest
    model_name: str | None
    temperature: float
    max_tool_calls: int
    read_max_retries: int
    kb_search_strategy: KBSearchStrategy
    recursion_limit: int
    system_prompt: str
    tools: list[AgentPreviewTool]
    unavailable_tools: dict[str, str]
    unavailable_capabilities: dict[str, str]
    skills: list[SkillChoice]
    members: list[AgentChoice]
    rule_ids: list[RuleId] | None


class AgentImpactEntry(BaseModel):
    id: AgentId
    name: str
    enabled: bool
    reasons: list[str]


class AgentImpactSession(BaseModel):
    id: UUID
    status: Literal["running", "paused"]


class AgentImpactTask(BaseModel):
    id: UUID
    company_id: str
    month: str


class AgentImpact(BaseModel):
    agents: list[AgentImpactEntry]
    running_sessions: int
    paused_sessions: int
    own_sessions: list[AgentImpactSession]
    pending_tasks: int
    own_tasks: list[AgentImpactTask]


class CapabilityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: Literal["skill", "knowledge"]
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    instructions: str = Field(default="", max_length=4000)
    tool_ids: list[CapabilityId] = Field(default_factory=list, max_length=24)
    rule_ids: list[RuleId] = Field(default_factory=list, max_length=60)

    @model_validator(mode="after")
    def validate_kind(self):
        if self.kind == "skill" and (not self.instructions or self.rule_ids):
            raise ValueError("Skill 需填写办理指引，可引用工具")
        if self.kind == "knowledge" and (not self.rule_ids or self.instructions or self.tool_ids):
            raise ValueError("知识能力需指定规则编号")
        return self


class CapabilityUpdate(CapabilityRequest):
    revision: int = Field(ge=1)


class SkillDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=80)
    instructions: str | None = Field(default=None, min_length=1, max_length=4000)
    tool_ids: list[CapabilityId] | None = Field(default=None, max_length=24)
    notes: list[DraftNote] | None = Field(default=None, max_length=8)


class AgentDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    system_prompt: str | None = Field(default=None, min_length=1, max_length=6000)
    model_profile: str | None = Field(default=None, min_length=1, max_length=40)
    capability_ids: list[CapabilityId] | None = Field(default=None, max_length=80)
    notes: list[DraftNote] | None = Field(default=None, max_length=8)


class SkillConfigDraft(BaseModel):
    kind: Literal["skill"] = "skill"
    configuration: CapabilityRequest
    notes: list[str]


class AgentConfigDraft(BaseModel):
    kind: Literal["agent"] = "agent"
    configuration: AgentRequest
    notes: list[str]


ConfigDraft = Annotated[SkillConfigDraft | AgentConfigDraft, Field(discriminator="kind")]


class ConfigDraftRef(BaseModel):
    run_id: UUID
    kind: Literal["skill", "agent"]
    name: str


class CapabilityDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: CapabilityId
    kind: Literal["tool", "skill", "knowledge"]
    name: str
    enabled: bool
    revision: int
    config: dict
    tool_group: str | None = None


class CapabilityRevisionDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    revision: int
    name: str
    enabled: bool
    config: dict
    create_time: datetime


class DelegateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: AgentId
    goal: str = Field(min_length=1, max_length=4000)
    company_id: str | None = Field(default=None, min_length=1, max_length=32)
    month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    file_ids: list[UUID] = Field(default_factory=list, max_length=8)
    upstream_artifact_ids: list[UUID] = Field(default_factory=list, max_length=5)


class ArtifactReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_id: UUID
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)


class DelegationFinding(BaseModel):
    description: str = Field(min_length=1, max_length=600)
    invoice_no: str | None = Field(default=None, max_length=32)
    evidence_ids: list[str] = Field(default_factory=list, max_length=12)


class DelegationResult(BaseModel):
    status: Literal["completed", "partial", "needs_input"]
    summary: str = Field(min_length=1, max_length=1000)
    findings: list[DelegationFinding] = Field(default_factory=list, max_length=100)
    missing_inputs: list[str] = Field(default_factory=list, max_length=12)
