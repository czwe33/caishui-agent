from sqlalchemy import Boolean, ForeignKey, Index, JSON, String, Text
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("uq_agent_run_delegation", "parent_run_id", "delegation_key", unique=True),
        {"comment": "每轮模型与工具的完整执行记录"},
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, comment="执行编号")
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True)
    agent_id: Mapped[str | None] = mapped_column(String(36))
    parent_run_id: Mapped[str | None] = mapped_column(String(36))
    delegation_key: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    request: Mapped[dict] = mapped_column(JSON, nullable=False)
    model_calls: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    tools: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    memories: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    company_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    events: Mapped[list] = mapped_column(JSON, default=list, nullable=False, comment="状态、工具和流式输出过程")
    answer: Mapped[str] = mapped_column(Text().with_variant(LONGTEXT(), "mysql"), default="", nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    pause_requested: Mapped[bool | None] = mapped_column(Boolean, comment="用户请求在下一安全边界暂停")
    paused_checkpoint_id: Mapped[str | None] = mapped_column(String(36), comment="可继续的暂停检查点")
