import asyncio
import json
from uuid import UUID

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import PageResponse, Response
from app.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.ai import ChatRequest, ChatResponse, ChatSupplement, ChatSupplementRequest, RunResponse, SessionListQuery, SessionResponse, SessionSummary
from app.schemas.chat_file import ChatFileListItem, ChatFileListQuery, ChatFileResponse
from app.schemas.monthly_close import CloseIssueSnapshot
from app.services import agent_runtime_service, agent_service, agent_store_service, chat_file_service, monthly_close_service


router = APIRouter(prefix="/ai", tags=["AI 财税助手"])


def _event_response(events):
    async def event_gen():
        async for event in events:
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(event_gen(), media_type="text/event-stream", headers=headers)


@router.get("/pending-issues", response_model=Response[list[CloseIssueSnapshot]])
def list_pending_issues(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return Response.success(data=monthly_close_service.list_pending_issues(db, current_user))


@router.get("/files", response_model=Response[PageResponse[ChatFileListItem]])
def list_uploaded_files(data: Annotated[ChatFileListQuery, Query()], current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return Response.success(data=chat_file_service.list_files(db, current_user, data))


@router.post("/files", response_model=Response[ChatFileResponse])
def upload_chat_file(file: UploadFile = File(...), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    content = file.file.read(chat_file_service.MAX_FILE_BYTES + 1)
    return Response.success(data=chat_file_service.upload_file(db, current_user, file.filename, content))


@router.post("/chat", response_model=Response[ChatResponse])
async def chat(data: ChatRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    result = await agent_service.run_agent(db, current_user, data)
    return Response.success(data=result)


@router.post("/chat/stream")
async def chat_stream(data: ChatRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if data.session_id:
        agent_store_service.get_owned_session(db, current_user.id, str(data.session_id))
    run = agent_runtime_service.start_run(current_user, data)
    return _event_response(run.subscribe())


@router.post("/run/{run_id}/pause", response_model=Response[None])
async def pause_run(run_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    await asyncio.to_thread(agent_store_service.request_pause, db, current_user, str(run_id))
    agent_runtime_service.signal_pause(current_user.id, str(run_id))
    return Response.success(message="已请求暂停")


@router.post("/run/{run_id}/supplements", response_model=Response[ChatSupplement])
async def supplement_run(
    run_id: UUID, data: ChatSupplementRequest, current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return Response.success(data=await agent_runtime_service.supplement_run(db, current_user, str(run_id), data))


@router.post("/run/{run_id}/continue")
async def continue_run(run_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    record, _ = agent_store_service.get_paused_checkpoint(db, current_user, str(run_id))
    data = ChatRequest.model_validate({**record.request, "session_id": record.session_id})
    run = agent_runtime_service.start_run(current_user, data, record)
    return _event_response(run.subscribe())


@router.get("/run/{run_id}/events")
async def watch_run(run_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    live = agent_runtime_service.active_stream(current_user.id, str(run_id))
    if live:
        try:
            agent_service.get_session(db, current_user, live.session_id)
        except BusinessException as exc:
            if exc.code != 404:
                raise
        return _event_response(live.subscribe())
    record = agent_service.get_run(db, current_user, run_id)

    async def saved_events():
        for event in agent_runtime_service.recent_segment(record.events):
            yield event

    return _event_response(saved_events())


@router.get("/session/list", response_model=Response[PageResponse[SessionSummary]])
def list_sessions(query: Annotated[SessionListQuery, Query()], current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    active_ids = agent_runtime_service.active_session_ids(current_user.id)
    return Response.success(data=agent_store_service.list_sessions(db, current_user, query, active_ids))


@router.get("/session/{session_id}", response_model=Response[SessionResponse])
def get_session(session_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    live = agent_runtime_service.active_run(current_user.id, str(session_id))
    try:
        result = agent_service.get_session(db, current_user, session_id)
    except BusinessException as exc:
        if not live or exc.code != 404:
            raise
        result = SessionResponse(session_id=session_id, messages=[])
    if live and not any(item.run_id == live.task.run_id for item in result.messages):
        result.active_task = live.task
    return Response.success(data=result)


@router.get("/run/{run_id}", response_model=Response[RunResponse])
def get_run(run_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return Response.success(data=agent_service.get_run(db, current_user, run_id))


@router.delete("/session/{session_id}", response_model=Response[None])
def delete_session(session_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if agent_runtime_service.active_run(current_user.id, str(session_id)):
        raise BusinessException(message="该会话正在处理消息，暂时不能删除", code=409)
    agent_store_service.delete_session(db, current_user.id, str(session_id))
    return Response.success(message="会话已删除")
