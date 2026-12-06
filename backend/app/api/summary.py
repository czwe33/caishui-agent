from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.query import CompanyMonthFilter
from app.schemas.summary import AmountSummaryResponse
from app.services import summary_service


router = APIRouter(prefix="/summary", tags=["金额统计"])


@router.get("", response_model=Response[AmountSummaryResponse])
def get_amount_summary(
    query: CompanyMonthFilter = Query(),
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    result = summary_service.get_amount_summary(db, current_user, query.company_id, query.month)
    return Response.success(data=result)
