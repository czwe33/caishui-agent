from sqlalchemy import ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    __table_args__ = {"comment": "用户聊天会话"}

    id: Mapped[str] = mapped_column(String(36), primary_key=True, comment="会话编号")
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True, comment="所属用户")
    title: Mapped[str] = mapped_column(String(100), nullable=False, comment="会话标题")
    company_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False, comment="涉及的企业")
    checkpoint_id: Mapped[str | None] = mapped_column(String(36), comment="已提交的最近终态检查点")
    agent_id: Mapped[str | None] = mapped_column(String(36), comment="会话使用的 Agent")
