from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RuleMarkdownBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=30000)


class RuleContent(RuleMarkdownBody):
    rule_name: str = Field(min_length=1, max_length=120)
    company_ids: list[str] = Field(min_length=1)
    effective_from: date = Field(ge=date(1000, 1, 1))

    @field_validator("company_ids")
    @classmethod
    def validate_companies(cls, companies):
        if any(not company or len(company) > 32 for company in companies):
            raise ValueError("企业编号无效")
        if len(companies) != len(set(companies)):
            raise ValueError("适用企业重复")
        return companies


class RuleCreate(RuleContent):
    rule_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
    enabled: bool = True


class RuleMarkdownRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    markdown: str = Field(min_length=1, max_length=262144)


class RuleUpdate(RuleContent):
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class RuleStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class RuleSummary(BaseModel):
    id: str
    rule_id: str
    rule_name: str
    company_ids: list[str]
    effective_from: date
    enabled: bool
    source: str
    can_edit: bool


class RuleDetail(RuleSummary):
    content: str
    revision: str


class RuleList(BaseModel):
    rules: list[RuleSummary]
    writable_company_ids: list[str]
    can_sync: bool
