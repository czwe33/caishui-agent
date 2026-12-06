from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.common.constants import BusinessPermission
from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.company import CompanyResponse
from app.services import company_service


router = APIRouter(prefix="/company", tags=["企业查询"])


@router.get("/list", response_model=Response[list[CompanyResponse]])
def get_company_list(
    permission: BusinessPermission | None = None,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    return Response.success(data=company_service.get_company_list(db, current_user, permission))
