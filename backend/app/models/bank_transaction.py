from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.constants import BANK_DIRECTIONS, sql_in_clause
from app.database import Base

if TYPE_CHECKING:
    from app.models.company import Company


class BankTransaction(Base):
    __tablename__ = "bank_transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_bank_transactions_amount"),
        CheckConstraint(
            sql_in_clause("direction", BANK_DIRECTIONS),
            name="ck_bank_transactions_direction",
        ),
        Index("ix_bank_transactions_company_date", "company_id", "transaction_date"),
        {"comment": "银行流水明细"},
    )

    company_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        primary_key=True,
        comment="所属企业编号",
    )
    transaction_no: Mapped[str] = mapped_column(
        String(32), primary_key=True, comment="企业内流水编号，如T001"
    )
    transaction_date: Mapped[date] = mapped_column(
        Date, nullable=False, comment="交易日期"
    )
    direction: Mapped[str] = mapped_column(
        String(2), nullable=False, comment="收入或支出"
    )
    amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, comment="正数金额，单位元"
    )
    counterparty_name: Mapped[str] = mapped_column(
        String(200), nullable=False, comment="对方名称"
    )
    remark: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="流水备注"
    )

    company: Mapped[Company] = relationship(back_populates="bank_transactions")
