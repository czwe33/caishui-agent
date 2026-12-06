from sqlalchemy import CheckConstraint, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        UniqueConstraint("session_id", "sequence", name="uq_chat_message_sequence"),
        UniqueConstraint("run_id", "role", name="uq_chat_message_run_role"),
        CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_message_role"),
        CheckConstraint("sequence >= 1", name="ck_chat_message_sequence"),
        {"comment": "按顺序保存的用户消息与助手回答"},
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, comment="消息编号")
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, comment="会话内顺序，不是主键")
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    content: Mapped[str] = mapped_column(Text().with_variant(LONGTEXT(), "mysql"), nullable=False)
    steps: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False, comment="页面执行过程")
    status: Mapped[str] = mapped_column(String(20), default="completed", nullable=False)
