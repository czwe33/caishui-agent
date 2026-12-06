from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.common.response import PageResponse, Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.agent_memory import MemoryQuery, MemoryResponse, MemoryRevisionResponse, MemorySaveRequest, MemoryStateRequest
from app.services import agent_memory_service


router = APIRouter(prefix="/memory", tags=["个人记忆"])


@router.get("", response_model=Response[PageResponse[MemoryResponse]])
def list_memories(data: Annotated[MemoryQuery, Query()], current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return Response.success(data=agent_memory_service.memory_page(db, current_user, data))


@router.get("/{memory_id}/history", response_model=Response[list[MemoryRevisionResponse]])
def get_memory_history(memory_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return Response.success(data=agent_memory_service.memory_history(db, current_user, memory_id))


@router.post("", response_model=Response[MemoryResponse])
def save_memory(data: MemorySaveRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    result = agent_memory_service.save_memory(db, current_user, data, {"kind": "settings"}, data.operation_id)
    return Response.success(data=result)


@router.put("/{memory_id}/status", response_model=Response[MemoryResponse])
def change_memory_state(memory_id: UUID, data: MemoryStateRequest,
                        current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    result = agent_memory_service.change_memory_state(db, current_user, memory_id, data, {"kind": "settings"}, data.operation_id)
    return Response.success(data=result)
