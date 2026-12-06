from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.company import Company


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        Index("ix_invoices_company_date", "company_id", "invoice_date"),
        {"comment": "发票明细"},
    )

    company_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        primary_key=True,
        comment="所属企业编号",
    )
    invoice_no: Mapped[str] = mapped_column(
        String(32), primary_key=True, comment="企业内发票编号，如F002"
    )
    invoice_date: Mapped[date] = mapped_column(
        Date, nullable=False, comment="开票日期"
    )
    seller_name: Mapped[str] = mapped_column(
        String(200), nullable=False, comment="销售方名称"
    )
    item_name: Mapped[str] = mapped_column(
        String(255), nullable=False, comment="票面项目名称"
    )
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(18, 2), nullable=False, comment="价税合计，单位元"
    )
    purpose: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="用途"
    )
    remark: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="发票备注"
    )

    company: Mapped[Company] = relationship(back_populates="invoices")
