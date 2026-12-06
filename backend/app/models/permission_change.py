from uuid import uuid4

from sqlalchemy import ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PermissionChange(Base):
    __tablename__ = "permission_changes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    operator_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    changes: Mapped[dict] = mapped_column(JSON, nullable=False)
    system_changes: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), comment="系统级权限变更")
