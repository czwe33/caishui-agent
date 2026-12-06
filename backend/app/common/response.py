from typing import Generic, List, TypeVar

from pydantic import BaseModel, Field


T = TypeVar("T")


class Response(BaseModel, Generic[T]):
    """统一封装返回格式。"""

    code: int
    message: str
    data: T | None = None

    @classmethod
    def success(cls, message: str = "请求成功", data: T | None = None):
        return cls(code=200, message=message, data=data)

    @classmethod
    def error(cls, code: int = 500, message: str = "请求失败"):
        return cls(code=code, message=message)


class PageResponse(BaseModel, Generic[T]):
    list: List[T] = Field(default_factory=list)
    total: int = 0
