from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ChatFileListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class ChatFileItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    original_name: str
    format: Literal["xlsx", "docx", "pdf"]


class ChatFileListItem(ChatFileItem):
    create_time: datetime


class ChatFileResponse(ChatFileItem):
    content_hash: str


class FileReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: UUID
    part: Literal["markdown", "content", "table", "image"] = "markdown"
    sheet: str | None = Field(default=None, min_length=1, max_length=31)
    cell_range: str | None = Field(default=None, pattern=r"^[A-Z]{1,3}[1-9][0-9]{0,6}:[A-Z]{1,3}[1-9][0-9]{0,6}$")
    page: int | None = Field(default=None, ge=1, le=100000)
    block: int | None = Field(default=None, ge=1, le=100000)
    index: int | None = Field(default=None, ge=1, le=100000)
    column_start: int = Field(default=1, ge=1, le=16384)
    start: int = Field(default=1, ge=1, le=100000)
    count: int = Field(default=3, ge=1, le=10)
    query: str | None = Field(default=None, min_length=1, max_length=100)
    text_offset: int = Field(default=0, ge=0, le=1000000)
    markdown_offset: int = Field(default=0, ge=0, le=1000000)
    visual_question: str | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_selection(self):
        if self.visual_question and self.part != "image":
            raise ValueError("视觉问题需要先定位图片或 PDF 页面")
        if self.part not in ("markdown", "content") and self.cell_range:
            raise ValueError("单元格范围只用于读取工作表内容")
        return self


class FileColumnFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    column: str = Field(pattern=r"^[A-Z]{1,3}$")
    value: str = Field(max_length=300)


class FileTotalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_id: UUID
    sheet: str = Field(min_length=1, max_length=31)
    amount_column: str = Field(pattern=r"^[A-Z]{1,3}$")
    start_row: int = Field(ge=1, le=1048576)
    end_row: int = Field(ge=1, le=1048576)
    conditions: list[FileColumnFilter] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_rows(self):
        if self.end_row < self.start_row or self.end_row - self.start_row >= 10000:
            raise ValueError("请选择连续且不超过 10000 行的实际数据范围")
        return self
