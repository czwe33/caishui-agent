import asyncio
import logging
from uuid import uuid4

from app.common.exceptions import BusinessException
from app.schemas.ai import ChatMention, ChatSupplement, PausedTask
from app.services import agent_service, agent_store_service, chat_file_service


logger = logging.getLogger(__name__)
_active = {}


class RunStream:
    """后台运行独立于某个 SSE 订阅，订阅可随页面切换重新连接。"""

    def __init__(self, user_id, session_id, run_id, task):
        self.user_id = user_id
        self.session_id = session_id
        self.run_id = run_id
        self.task = task
        self.events = []
        self.changed = asyncio.Event()
        self.pause_signal = asyncio.Event()
        self.finished = False
        self.worker = None
        self.manual_pause = False
        self.supplement = None

    def wake(self):
        changed = self.changed
        self.changed = asyncio.Event()
        changed.set()

    def publish(self, event):
        if event["type"] == "status":
            self.task = self.task.model_copy(update={
                "file_names": event.get("file_names", []), "task_reference": event.get("task_reference"),
                "supplements": [ChatSupplement.model_validate(item) for item in event.get("supplements", [])],
                "mentions": [ChatMention.model_validate(item) for item in event.get("mentions", [])],
            })
        self.events.append(event)
        self.wake()

    async def subscribe(self):
        offset = 0
        while True:
            while offset < len(self.events):
                yield self.events[offset]
                offset += 1
            if self.finished:
                return
            await self.changed.wait()


def active_run(user_id, session_id):
    return next((run for run in tuple(_active.values()) if run.user_id == user_id and run.session_id == session_id), None)


def active_session_ids(user_id):
    return {run.session_id for run in tuple(_active.values()) if run.user_id == user_id}


def active_stream(user_id, run_id):
    run = _active.get(run_id)
    return run if run and run.user_id == user_id else None


def signal_pause(user_id, run_id):
    run = active_stream(user_id, run_id)
    if run:
        run.manual_pause = True
        run.pause_signal.set()


async def supplement_run(db, current_user, run_id, data):
    agent_store_service.get_run(db, current_user.id, run_id, current_user)
    files = chat_file_service.accessible_files(db, current_user, data.file_ids) if data.file_ids else []
    run = active_stream(current_user.id, run_id)
    if not run or run.manual_pause or run.supplement:
        raise BusinessException(message="当前任务暂时无法接收补充，请保留草稿", code=409)
    supplement = ChatSupplement(
        id=uuid4(), message=data.message, file_ids=[item["id"] for item in files],
        file_names=[item["original_name"] for item in files],
    )
    receipt = asyncio.get_running_loop().create_future()
    run.supplement = supplement, receipt
    run.pause_signal.set()
    if not await asyncio.shield(receipt):
        raise BusinessException(message="本轮已结束或暂停，补充内容仍可再次发送", code=409)
    return supplement


async def _run_worker(run, current_user, data, resume_id):
    incoming = None
    receipt = None
    try:
        while True:
            restart = False
            async for event in agent_service.stream_agent(
                None, current_user, data, resume_run_id=resume_id, planned_run_id=run.run_id,
                new_session_id=run.session_id, pause_signal=run.pause_signal, supplement=incoming,
            ):
                if event["type"] == "status" and receipt is not None and not receipt.done():
                    receipt.set_result(True)
                if event.get("status") == "paused" and run.supplement and not run.manual_pause:
                    restart = True
                else:
                    run.publish(event)
            if not restart:
                break
            incoming, receipt = run.supplement
            run.supplement = None
            resume_id = run.run_id
            data = data.model_copy(update={"session_id": run.session_id})
            run.pause_signal = asyncio.Event()
    except Exception:
        logger.exception("后台执行未完成")
        run.publish({"type": "error", "code": 500, "message": "任务执行未完成"})
    finally:
        pending_receipts = [receipt]
        if run.supplement:
            pending_receipts.append(run.supplement[1])
        for pending in pending_receipts:
            if pending is not None and not pending.done():
                pending.set_result(False)
        run.finished = True
        _active.pop(run.run_id, None)
        run.wake()


def start_run(current_user, data, saved_record=None):
    session_id = str(data.session_id or uuid4())
    if active_run(current_user.id, session_id):
        raise BusinessException(message="该会话正在执行，请等待结果或暂停", code=409)
    resume_id = str(saved_record.run_id) if saved_record else None
    run_id = resume_id or str(uuid4())
    task = (agent_store_service.task_view(run_id, saved_record.request, saved_record.memories, saved_record.events)
            if saved_record else PausedTask(run_id=run_id, message=data.message))
    run = RunStream(current_user.id, session_id, run_id, task)
    _active[run_id] = run
    run.worker = asyncio.create_task(_run_worker(run, current_user, data, resume_id))
    return run


def recent_segment(events):
    events = [event.model_dump(mode="json", exclude_none=True) for event in events]
    start = next((i for i in range(len(events) - 1, -1, -1) if events[i]["type"] == "status"), 0)
    return events[start:]


async def stop_workers():
    workers = [run.worker for run in _active.values() if run.worker]
    for worker in workers:
        worker.cancel()
    if workers:
        await asyncio.gather(*workers, return_exceptions=True)
