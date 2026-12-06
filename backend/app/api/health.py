from fastapi import APIRouter

from app.common.response import Response
from app.schemas.health import HealthResponse
from app.services import health_service


router = APIRouter(prefix="/health", tags=["应用状态"])


@router.get("", response_model=Response[HealthResponse])
def get_health():
    data = health_service.get_health()
    return Response.success(data=data)
