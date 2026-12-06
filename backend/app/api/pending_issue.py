from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.monthly_close import PendingIssueCancelRequest, PendingIssueResponse
from app.services import monthly_close_service


router = APIRouter(prefix="/pending-issues", tags=["待办事项"])


@router.get("", response_model=Response[list[PendingIssueResponse]])
def list_issues(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return Response.success(data=monthly_close_service.list_user_issues(db, current_user))


@router.post("/{task_id}/cancel", response_model=Response[None])
def cancel_issue(
    task_id: str, data: PendingIssueCancelRequest,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    monthly_close_service.cancel_issue(db, current_user, task_id, data.issue_id, data.reason)
    return Response.success(message="事项已取消")
