from sqlalchemy import ForeignKey, JSON, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import LONGBLOB, LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ChatFile(Base):
    """按登录用户保管的聊天原件，每个编号固定指向一份内容。"""

    __tablename__ = "chat_files"
    __table_args__ = (UniqueConstraint("user_id", "content_hash", name="uq_chat_file_content"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    original_name: Mapped[str] = mapped_column(String(255))
    format: Mapped[str] = mapped_column(String(8))
    content_hash: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary().with_variant(LONGBLOB(), "mysql"), deferred=True)


class ChatFileMarkdown(Base):
    __tablename__ = "chat_file_markdown"

    file_id: Mapped[str] = mapped_column(ForeignKey("chat_files.id", ondelete="CASCADE"), primary_key=True)
    parser_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    section_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    markdown: Mapped[str] = mapped_column(Text().with_variant(LONGTEXT(), "mysql"))
    source: Mapped[dict] = mapped_column(JSON)
    parser_input: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), deferred=True)
