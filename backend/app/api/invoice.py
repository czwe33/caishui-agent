from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.common.response import PageResponse, Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.invoice import InvoicePeriodResponse, InvoiceQuery, InvoiceResponse, InvoiceScopeQuery, InvoiceUpdateRequest
from app.services import invoice_service


router = APIRouter(prefix="/invoice", tags=["发票资料"])


@router.get("/list", response_model=Response[PageResponse[InvoiceResponse]])
def get_invoice_page_list(
    query: InvoiceQuery = Query(),
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    result = invoice_service.get_invoice_page_list(
        db, current_user, **query.model_dump()
    )
    return Response.success(data=result)


@router.get("/periods", response_model=Response[list[InvoicePeriodResponse]])
def get_invoice_periods(query: InvoiceScopeQuery = Query(), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return Response.success(data=invoice_service.get_invoice_periods(db, current_user, query.company_id))


@router.get("/{company_id}/{invoice_no}", response_model=Response[InvoiceResponse])
def get_invoice(
    company_id: str, invoice_no: str,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    return Response.success(data=invoice_service.get_invoice(db, current_user, company_id, invoice_no))


@router.patch("/{company_id}/{invoice_no}", response_model=Response[InvoiceResponse])
def update_invoice(
    company_id: str, invoice_no: str, data: InvoiceUpdateRequest,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
    operation_id: UUID | None = Header(default=None, alias="Idempotency-Key"),
):
    result = invoice_service.update_invoice(db, current_user, company_id, invoice_no, data, operation_id=operation_id)
    return Response.success(message="保存并核验成功", data=result)
