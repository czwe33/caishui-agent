from app.config import settings
from app.schemas.health import HealthResponse


def get_health():
    """检查应用进程"""
    return HealthResponse(
        name=settings.APP_NAME, version=settings.APP_VERSION, status="ok"
    )
