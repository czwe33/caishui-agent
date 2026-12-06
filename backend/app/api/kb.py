from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_current_admin
from app.models.user import User
from app.schemas.kb import (
    RuleCreate, RuleDetail, RuleList, RuleMarkdownBody, RuleMarkdownRequest, RuleStatusUpdate, RuleUpdate,
)
from app.services import kb_service


router = APIRouter(prefix="/kb", tags=["知识库管理"])


@router.get("/rules", response_model=Response[RuleList])
def list_rules(current_user: User = Depends(get_current_admin), db: Session = Depends(get_db)):
    return Response.success(data=kb_service.list_rules(db, current_user))


@router.post("/rules/sync", response_model=Response)
def sync_rules(current_user: User = Depends(get_current_admin), db: Session = Depends(get_db)):
    kb_service.resync_rules(db, current_user)
    return Response.success(message="知识库同步完成")


@router.get("/rules/{document_id}", response_model=Response[RuleDetail])
def get_rule(document_id: str, current_user: User = Depends(get_current_admin), db: Session = Depends(get_db)):
    return Response.success(data=kb_service.get_rule_detail(db, current_user, document_id))


@router.post("/rules/markdown-preview", response_model=Response[RuleCreate | RuleMarkdownBody])
def preview_rule_markdown(data: RuleMarkdownRequest, _: User = Depends(get_current_admin)):
    return Response.success(data=kb_service.preview_rule_markdown(data.markdown))


@router.post("/rules", response_model=Response[RuleDetail])
def create_rule(data: RuleCreate, current_user: User = Depends(get_current_admin), db: Session = Depends(get_db)):
    return Response.success(data=kb_service.save_rule(db, current_user, data))


@router.put("/rules/{document_id}", response_model=Response[RuleDetail])
def update_rule(document_id: str, data: RuleUpdate, current_user: User = Depends(get_current_admin), db: Session = Depends(get_db)):
    return Response.success(data=kb_service.save_rule(db, current_user, data, document_id))


@router.patch("/rules/{document_id}/status", response_model=Response[RuleDetail])
def update_rule_status(document_id: str, data: RuleStatusUpdate, current_user: User = Depends(get_current_admin), db: Session = Depends(get_db)):
    return Response.success(data=kb_service.save_rule(db, current_user, data, document_id))
