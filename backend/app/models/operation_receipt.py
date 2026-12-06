from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class OperationReceipt(Base):
    """只记录已和业务数据一起提交的发票写入。"""

    __tablename__ = "operation_receipts"

    operation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32))
    run_id: Mapped[str | None] = mapped_column(String(36), index=True)
    company_id: Mapped[str] = mapped_column(String(32))
    invoice_no: Mapped[str] = mapped_column(String(64))
    change_hash: Mapped[str] = mapped_column(String(64))
    fields: Mapped[list[str]] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)
