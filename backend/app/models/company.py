from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.bank_transaction import BankTransaction
    from app.models.invoice import Invoice


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = {"comment": "企业信息"}

    id: Mapped[str] = mapped_column(
        String(32), primary_key=True, comment="企业编号，如C001"
    )
    name: Mapped[str] = mapped_column(
        String(100), nullable=False, comment="企业名称"
    )

    invoices: Mapped[list[Invoice]] = relationship(
        back_populates="company", passive_deletes="all"
    )
    bank_transactions: Mapped[list[BankTransaction]] = relationship(
        back_populates="company", passive_deletes="all"
    )
