from pydantic import BaseModel, ConfigDict, Field


class CompanyMonthQuery(BaseModel):
    """查询必须明确企业与月份，不能默认为当前月份。"""

    model_config = ConfigDict(extra="forbid")

    company_id: str = Field(min_length=1, max_length=32)
    month: str = Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$", description="月份，格式 YYYY-MM")


class CompanyMonthPageQuery(CompanyMonthQuery):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class CompanyMonthFilter(BaseModel):
    """管理查询省略条件表示全部；企业范围仍受当前用户权限约束。"""

    model_config = ConfigDict(extra="forbid")

    company_id: str | None = Field(default=None, min_length=1, max_length=32)
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")


class CompanyMonthPageFilter(CompanyMonthFilter):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)
