from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.response import Response
from app.database import get_db
from app.dependencies.auth import get_agent_manager, get_current_user
from app.models.agent_definition import AgentCapability, AgentCapabilityRevision, AgentDefinition
from app.models.user import User
from app.schemas.agent_definition import (
    AgentChoice, AgentDetail, AgentId, AgentImpact, AgentMentionChoices, AgentPreview, AgentPreviewRequest,
    AgentRequest, AgentRevisionDetail, AgentUpdate,
    CapabilityDetail, CapabilityId, CapabilityRequest, CapabilityRevisionDetail, CapabilityStatus, CapabilityUpdate, ConfigDraft,
)
from app.services import agent_authoring_service, agent_definition_service, agent_inspection_service
from app.services.agent_tool_meta import TOOL_SPECS


router = APIRouter(prefix="/agents", tags=["Agent 与能力管理"])


@router.get("/available", response_model=Response[list[AgentChoice]])
def list_available(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return Response.success(data=agent_definition_service.list_choices(db, user))


@router.get("/models", response_model=Response[list[str]], dependencies=[Depends(get_agent_manager)])
def list_models():
    return Response.success(data=list(agent_definition_service.model_profiles()))


@router.get("/drafts/{run_id}", response_model=Response[ConfigDraft])
def get_config_draft(run_id: UUID, user: User = Depends(get_agent_manager), db: Session = Depends(get_db)):
    return Response.success(data=agent_authoring_service.get_draft(db, user, run_id))


@router.get("/{agent_id}/members", response_model=Response[list[AgentChoice]])
def list_members(agent_id: AgentId, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return Response.success(data=agent_definition_service.runtime_agent(db, user, agent_id)["candidates"])


@router.get("/{agent_id}/mentions", response_model=Response[AgentMentionChoices])
def list_mentions(agent_id: AgentId, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return Response.success(data=AgentMentionChoices.model_validate(agent_definition_service.list_mentions(db, user, agent_id)))


@router.get("", response_model=Response[list[AgentDetail]], dependencies=[Depends(get_agent_manager)])
def list_agents(db: Session = Depends(get_db)):
    return Response.success(data=db.scalars(select(AgentDefinition).order_by(AgentDefinition.id)).all())


@router.post("", response_model=Response[AgentDetail], dependencies=[Depends(get_agent_manager)])
def create_agent(data: AgentRequest, attach_to_default: bool = False, db: Session = Depends(get_db)):
    return Response.success(data=agent_definition_service.save_agent(db, data, attach_to_default=attach_to_default))


@router.put("/{agent_id}", response_model=Response[AgentDetail], dependencies=[Depends(get_agent_manager)])
def update_agent(agent_id: AgentId, data: AgentUpdate, db: Session = Depends(get_db)):
    return Response.success(data=agent_definition_service.save_agent(db, data, agent_id))


@router.patch("/{agent_id}/status", response_model=Response[AgentDetail], dependencies=[Depends(get_agent_manager)])
def change_agent_status(agent_id: AgentId, data: CapabilityStatus, db: Session = Depends(get_db)):
    return Response.success(data=agent_definition_service.change_agent_status(db, agent_id, data))


@router.get("/{agent_id}/revisions", response_model=Response[list[AgentRevisionDetail]], dependencies=[Depends(get_agent_manager)])
def list_agent_revisions(agent_id: AgentId, db: Session = Depends(get_db)):
    return Response.success(data=agent_definition_service.list_agent_revisions(db, agent_id))


@router.get("/{agent_id}/preview", response_model=Response[AgentPreview])
def preview_saved_agent(agent_id: AgentId, delegated: bool = False, user: User = Depends(get_agent_manager),
                        db: Session = Depends(get_db)):
    return Response.success(data=agent_inspection_service.preview_agent(db, user, agent_id=agent_id, delegated=delegated))


@router.post("/preview", response_model=Response[AgentPreview])
def preview_agent_draft(data: AgentPreviewRequest, user: User = Depends(get_agent_manager), db: Session = Depends(get_db)):
    return Response.success(data=agent_inspection_service.preview_agent(db, user, draft=data))


@router.get("/{agent_id}/impact", response_model=Response[AgentImpact])
def get_agent_impact(agent_id: AgentId, user: User = Depends(get_agent_manager), db: Session = Depends(get_db)):
    return Response.success(data=agent_inspection_service.change_impact(db, user, agent_id=agent_id))


@router.get("/capabilities", response_model=Response[list[CapabilityDetail]], dependencies=[Depends(get_agent_manager)])
def list_capabilities(db: Session = Depends(get_db)):
    rows = db.scalars(select(AgentCapability).order_by(AgentCapability.kind, AgentCapability.name)).all()
    capabilities = [CapabilityDetail.model_validate(row).model_copy(update={
        "tool_group": TOOL_SPECS[row.id].group if row.kind == "tool" and row.id in TOOL_SPECS else None,
    }) for row in rows]
    return Response.success(data=capabilities)


@router.get("/capabilities/{capability_id}/revisions", response_model=Response[list[CapabilityRevisionDetail]],
            dependencies=[Depends(get_agent_manager)])
def list_capability_revisions(capability_id: CapabilityId, db: Session = Depends(get_db)):
    rows = db.scalars(select(AgentCapabilityRevision).where(AgentCapabilityRevision.capability_id == capability_id)
                      .order_by(AgentCapabilityRevision.revision.desc())).all()
    return Response.success(data=rows)


@router.get("/capabilities/{capability_id}/impact", response_model=Response[AgentImpact])
def get_capability_impact(capability_id: CapabilityId, user: User = Depends(get_agent_manager), db: Session = Depends(get_db)):
    return Response.success(data=agent_inspection_service.change_impact(db, user, capability_id=capability_id))


@router.post("/capabilities", response_model=Response[CapabilityDetail], dependencies=[Depends(get_agent_manager)])
def create_capability(data: CapabilityRequest, attach_to_default: bool = False, db: Session = Depends(get_db)):
    return Response.success(data=agent_definition_service.save_capability(db, data, attach_to_default=attach_to_default))


@router.put("/capabilities/{capability_id}", response_model=Response[CapabilityDetail], dependencies=[Depends(get_agent_manager)])
def update_capability(capability_id: CapabilityId, data: CapabilityUpdate, db: Session = Depends(get_db)):
    return Response.success(data=agent_definition_service.save_capability(db, data, capability_id))


@router.patch("/capabilities/{capability_id}", response_model=Response[CapabilityDetail], dependencies=[Depends(get_agent_manager)])
def change_capability_status(capability_id: CapabilityId, data: CapabilityStatus, db: Session = Depends(get_db)):
    return Response.success(data=agent_definition_service.change_capability_status(db, capability_id, data))


@router.get("/{agent_id}", response_model=Response[AgentDetail], dependencies=[Depends(get_agent_manager)])
def get_agent(agent_id: AgentId, db: Session = Depends(get_db)):
    return Response.success(data=agent_definition_service.get_agent_definition(db, agent_id))
