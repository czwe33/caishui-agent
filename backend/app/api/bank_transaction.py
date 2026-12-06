from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.response import PageResponse, Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.bank_transaction import BankTransactionFilter, BankTransactionResponse
from app.services import bank_transaction_service


router = APIRouter(prefix="/bank-transaction", tags=["银行流水"])


@router.get("/list", response_model=Response[PageResponse[BankTransactionResponse]])
def get_bank_transaction_page_list(
    query: BankTransactionFilter = Query(),
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    result = bank_transaction_service.get_bank_transaction_page_list(
        db, current_user, query.company_id, query.month,
        query.direction, query.page, query.page_size
    )
    return Response.success(data=result)


@router.get("/{company_id}/{transaction_no}", response_model=Response[BankTransactionResponse])
def get_bank_transaction(
    company_id: str, transaction_no: str,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    result = bank_transaction_service.get_bank_transaction(
        db, current_user, company_id, transaction_no
    )
    return Response.success(data=result)
