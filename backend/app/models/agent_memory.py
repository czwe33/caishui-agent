from uuid import uuid4

from sqlalchemy import ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AgentMemory(Base):
    __tablename__ = "agent_memories"
    __table_args__ = (
        UniqueConstraint("user_id", "company_id", "activity", "kind", "key", name="uq_agent_memory_scope"),
        {"comment": "用户已确认的跨会话档案"},
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[str] = mapped_column(String(32), default="", comment="空字符串表示全部获授权企业")
    activity: Mapped[str] = mapped_column(String(32), default="", comment="空字符串表示通用")
    kind: Mapped[str] = mapped_column(String(24))
    key: Mapped[str] = mapped_column(String(64), comment="规范名称的摘要，删除后保留用于识别记录")
    name: Mapped[str | None] = mapped_column(String(100))
    value: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(12), default="active")
    source: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))


class AgentMemoryRevision(Base):
    __tablename__ = "agent_memory_revisions"
    __table_args__ = (
        UniqueConstraint("memory_id", "version", name="uq_agent_memory_version"),
        UniqueConstraint("operation_id", name="uq_agent_memory_operation"),
        {"comment": "档案变更与幂等记录"},
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    memory_id: Mapped[str] = mapped_column(ForeignKey("agent_memories.id", ondelete="CASCADE"))
    operation_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    operation: Mapped[str] = mapped_column(String(12))
    content: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
