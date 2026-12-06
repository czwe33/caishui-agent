"""会话、消息和执行记录通过 SQLAlchemy 保存到项目数据库。"""

import json
from collections import defaultdict
from os.path import commonprefix
from threading import Lock
from uuid import uuid4

from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, load_only

from app.common.constants import BusinessPermission
from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.config import settings
from app.database import _utc_now
from app.models import AgentRun, ChatMessage, ChatSession
from app.models.invoice import Invoice
from app.models.operation_receipt import OperationReceipt
from app.schemas.ai import AgentEvent, PausedTask, RunResponse, SessionListQuery, SessionResponse, SessionSummary
from app.services.agent_memory_service import stale_profile_calls
from app.services.agent_tool_meta import GAP_WORKFLOW_TOOL, MEMORY_TOOLS, RULE_TOOLS
from app.services.checkpoint_service import SqlAlchemyCheckpointSaver, thread_config
from app.services.context_service import history_sources, history_user_sources
from app.services.permission_service import company_permissions


# 只有旧轨迹缺少逐项访问记录时，才按当时可能含有的资料域保守核对。
HISTORICAL_TRACE_READ_PERMISSIONS = (BusinessPermission.INVOICE_READ, BusinessPermission.BANK_READ, BusinessPermission.RULES_READ)


_locks = {}
_lock_guard = Lock()


def require_active_run(db: Session, user_id: str, run_id: str):
    row = db.scalar(select(AgentRun).join(ChatSession).where(
        AgentRun.id == str(run_id), ChatSession.user_id == user_id
    ).execution_options(populate_existing=True))
    if row is None or row.status != "running":
        raise BusinessException(message="本轮执行已结束，请查询当前数据后继续", code=409)
    return row


def get_lock(key: str):
    with _lock_guard:
        return _locks.setdefault(key, Lock())


def sanitize(data):
    text = json.dumps(data, ensure_ascii=False, default=str)
    for secret in (settings.LLM_API_KEY, settings.DATABASE_URL, settings.JWT_SECRET_KEY):
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return json.loads(text)


def get_owned_session(db: Session, user_id: str, session_id: str, lock=False) -> ChatSession:
    query = select(ChatSession).where(ChatSession.id == str(session_id), ChatSession.user_id == user_id)
    if lock:
        query = query.with_for_update()
    item = db.scalar(query.execution_options(populate_existing=True))
    if item is None:
        raise BusinessException(message="会话不存在或不属于当前用户", code=404)
    return item


def create_session(db: Session, user_id: str, session_id: str, title: str, agent_id=None):
    item = ChatSession(id=str(session_id), user_id=user_id, title=title[:100], company_ids=[], agent_id=agent_id)
    db.add(item)
    db.commit()
    return item


def run_elapsed_ms(memories):
    elapsed = (memories.get("_timing") or {}).get("elapsed_ms")
    return elapsed if isinstance(elapsed, (int, float)) and 0 <= elapsed < float("inf") else None


def task_view(run_id, request, memories, events):
    content, stage, first_token = "", "正在思考…", True
    for event in events:
        if isinstance(event, AgentEvent):
            event = event.model_dump(mode="json", exclude_none=True)
        kind = event["type"]
        if kind == "status":
            first_token = True
            if not content and stage == "正在思考…":
                stage = event.get("message", stage)
        elif kind == "token":
            content = ("" if first_token else content) + event.get("content", "")
            first_token = False
            stage = ""
        elif kind == "tool_start":
            stage = "正在" + (event.get("label") or event.get("name") or "处理") + "…"
        elif kind == "tool_end":
            stage = (event.get("label") or event.get("name") or "工具") + "完成"
        elif kind == "done" and event.get("status") == "paused" and event.get("message"):
            stage = event["message"]
    return PausedTask(run_id=run_id, message=request["message"], content=content, stage=stage,
                      elapsed_ms=run_elapsed_ms(memories),
                      supplements=memories.get("_supplements", []),
                      mentions=memories.get("_mentions", []),
                      file_names=[file["original_name"] for file in memories.get("_attached_files", [])],
                      task_reference=memories.get("_task_reference"))


def paused_task(db, session_id):
    item = db.scalar(select(AgentRun).where(
        AgentRun.session_id == session_id, AgentRun.parent_run_id.is_(None), AgentRun.status == "paused",
        AgentRun.paused_checkpoint_id.is_not(None),
    ).order_by(AgentRun.update_time.desc()).limit(1))
    if item is None:
        return None
    return task_view(item.id, item.request, item.memories, item.events)


def request_pause(db, current_user, run_id):
    record = get_run(db, current_user.id, run_id, current_user)
    get_owned_session(db, current_user.id, str(record.session_id), lock=True)
    item = db.get(AgentRun, run_id, with_for_update=True, populate_existing=True)
    if item.status == "paused" and item.paused_checkpoint_id:
        db.rollback()
        return False
    if item.status != "running":
        raise BusinessException(message="任务已经结束", code=409)
    item.pause_requested = True
    db.commit()
    return True


def pause_is_requested(db, user_id, run_id):
    return bool(require_active_run(db, user_id, run_id).pause_requested)


def clear_pause_request(db, user_id, run_id):
    require_active_run(db, user_id, run_id).pause_requested = False
    db.commit()


def set_initial_checkpoint(db, user_id, session_id, checkpoint_id):
    session = get_owned_session(db, user_id, session_id, lock=True)
    session.checkpoint_id = checkpoint_id
    db.commit()


def get_paused_checkpoint(db, current_user, run_id):
    record = get_run(db, current_user.id, run_id, current_user)
    item = db.get(AgentRun, run_id, populate_existing=True)
    if item.status != "paused" or not item.paused_checkpoint_id:
        raise BusinessException(message="当前任务没有可继续的暂停状态", code=409)
    return record, item.paused_checkpoint_id


def begin_resume(db, user_id, session_id, run_id, checkpoint_id):
    get_owned_session(db, user_id, session_id, lock=True)
    item = db.get(AgentRun, run_id, with_for_update=True, populate_existing=True)
    if item.status != "paused" or item.paused_checkpoint_id != checkpoint_id:
        raise BusinessException(message="暂停状态已经变化，请刷新会话", code=409)
    item.status = "running"
    # 暂停节点恢复时仍需进入 interrupt()，再清除请求标志。
    item.pause_requested = True
    db.commit()


def recover_interrupted_runs(session_factory):
    """单工作进程启动时标记上次中止的运行，避免重放未确认的工具。"""
    saver = SqlAlchemyCheckpointSaver(session_factory)
    with session_factory() as db:
        for row in db.scalars(select(AgentRun).where(AgentRun.status == "running")).all():
            checkpoint = saver.get_tuple(thread_config(row.session_id)) if not row.parent_run_id else None
            values = checkpoint.checkpoint["channel_values"] if checkpoint else {}
            if values.get("run_id") == row.id:
                row.status = "paused"
                row.paused_checkpoint_id = checkpoint.config["configurable"]["checkpoint_id"]
                row.memories = {**row.memories, "_recover_from_checkpoint": True}
                message = "服务已重启，可继续查询并核实已执行的操作"
            else:
                row.status = "error"
                message = "服务已重启，未找到本轮检查点，请重新发起查询"
            row.pause_requested = False
            row.error = message
            row.events = [*row.events, AgentEvent(type="done" if row.status == "paused" else "error",
                          status=row.status, message=message, run_id=row.id, session_id=row.session_id).model_dump(mode="json", exclude_none=True)]
        db.commit()


def merge_access(access, incoming):
    for company_id, permissions in incoming.items():
        access[company_id] = sorted(set(access.get(company_id, ())) | set(permissions))


def _run_access(run):
    """旧全范围结果只能在证据足以确定数据来源时继续开放。"""
    saved = run.memories.get("_access")
    if saved is not None:
        return saved
    access = {company_id: list(HISTORICAL_TRACE_READ_PERMISSIONS) for company_id in run.company_ids}
    for call in run.tools:
        result = call.get("result") or {}
        if not result.get("ok"):
            continue
        name = call.get("name")
        if name not in ("query_invoices", "list_invoice_periods", "query_amount_summary"):
            continue
        data = result.get("data")
        company_id = (call.get("args") or {}).get("company_id") or run.request.get("company_id")
        if company_id:
            access.setdefault(company_id, list(HISTORICAL_TRACE_READ_PERMISSIONS))
            continue
        if name == "query_amount_summary":
            if not isinstance(data, dict) or any(data.get(key) is not None for key in (
                "invoice_total", "bank_income_total", "bank_expense_total",
            )):
                return None
            continue
        if name == "query_invoices":
            if not isinstance(data, dict) or not isinstance(data.get("list"), list) or data.get("total") != len(data["list"]):
                return None
            data = data["list"]
        if not isinstance(data, list) or any(not isinstance(row, dict) or not row.get("company_id") for row in data):
            return None
        for row in data:
            access.setdefault(row["company_id"], [BusinessPermission.INVOICE_READ])
    return access


def _can_access(user, access):
    if access is None:
        return False
    for company_id, permissions in access.items():
        granted = company_permissions(user, company_id)
        if not granted or not granted.issuperset(permissions):
            return False
    return True


def _require_access(user, access):
    if not _can_access(user, access):
        raise BusinessException(message="没有该记录涉及的资料权限，或旧记录的资料范围无法核实", code=403)


def _session_runs(db, session_ids):
    return db.scalars(select(AgentRun).where(AgentRun.session_id.in_(session_ids)).options(
        load_only(AgentRun.session_id, AgentRun.company_ids, AgentRun.memories),
    )).all()


def _session_access(session, runs):
    access = {}
    for run in runs:
        current = _run_access(run)
        if current is None:
            return None
        merge_access(access, current)
    for company_id in session.company_ids:
        access.setdefault(company_id, list(HISTORICAL_TRACE_READ_PERMISSIONS))
    return access


def conversation_access(db, user, session_id):
    session = get_owned_session(db, user.id, session_id)
    runs = _session_runs(db, [session.id])
    access = _session_access(session, runs)
    _require_access(user, access)
    return access


def load_session(db: Session, user_id: str, session_id: str, current_user=None):
    item = get_owned_session(db, user_id, session_id)
    runs = _session_runs(db, [item.id])
    access = {}
    if current_user is not None:
        access = _session_access(item, runs)
        _require_access(current_user, access)
    references = {run.id: run.memories["_task_reference"] for run in runs if "_task_reference" in run.memories}
    attachments = {run.id: [file["original_name"] for file in run.memories["_attached_files"]]
                   for run in runs if "_attached_files" in run.memories}
    durations = {run.id: run_elapsed_ms(run.memories) for run in runs}
    drafts = {run.id: run.memories["_config_drafts"] for run in runs if "_config_drafts" in run.memories}
    supplements = {run.id: run.memories["_supplements"] for run in runs if "_supplements" in run.memories}
    mentions = {run.id: run.memories["_mentions"] for run in runs if "_mentions" in run.memories}
    messages = db.scalars(select(ChatMessage).where(ChatMessage.session_id == item.id).order_by(ChatMessage.sequence)).all()
    return {
        "session_id": item.id, "title": item.title, "agent_id": item.agent_id, "company_ids": sorted(set(item.company_ids) | set(access)),
        "_access": access, "checkpoint_id": item.checkpoint_id, "paused_task": paused_task(db, item.id),
        "messages": [
            {"message_id": message.id, "sequence": message.sequence, "role": message.role, "content": message.content, "run_id": message.run_id,
             "steps": list(message.steps), "status": message.status,
             "elapsed_ms": durations.get(message.run_id) if message.role == "assistant" else None,
             "config_drafts": drafts.get(message.run_id, []) if message.role == "assistant" else [],
             "supplements": supplements.get(message.run_id, []) if message.role == "assistant" else [],
             "task_reference": references.get(message.run_id) if message.role == "user" else None,
             "mentions": mentions.get(message.run_id, []) if message.role == "user" else [],
             "file_names": attachments.get(message.run_id, []) if message.role == "user" else []}
            for message in messages
        ],
    }


def filter_outdated_rule_answers(messages, user_id, session_id, revision, db: Session):
    """历史仍可查阅，给模型的历史只保留可继续使用的答复。"""
    run_ids = [item["run_id"] for item in messages if item["role"] == "assistant" and item.get("run_id")]
    if not run_ids:
        return messages
    rows = db.execute(select(AgentRun.id, AgentRun.memories, AgentRun.tools).join(ChatSession).where(
        ChatSession.id == session_id, ChatSession.user_id == user_id, AgentRun.id.in_(run_ids),
    )).all()
    stale_runs = set()
    obsolete_quotes = {}
    for run_id, memories, tools in rows:
        previous = memories.get("_kb_revision")
        if previous is not None:
            stale = previous != revision
        else:
            stale = any(call.get("name") in RULE_TOOLS for call in tools)
        stale_memory_calls = stale_profile_calls(db, user_id, tools, memories.get("_presentation_refs", []))
        if stale or stale_memory_calls:
            stale_runs.add(run_id)
        quotes = _stale_memory_quotes(tools, stale_memory_calls)
        if quotes:
            obsolete_quotes[run_id] = quotes
    placeholder = "这条历史答复已省略。涉及规则或个人档案时请重新查询当前资料。"
    turn_ids = {item["sequence"] - 1: item["run_id"] for item in messages if item["role"] == "assistant"}
    result = []
    for item in messages:
        run_id = item.get("run_id") or (turn_ids.get(item["sequence"]) if item["role"] == "user" else None)
        current = dict(item)
        if item["role"] == "assistant" and run_id in stale_runs:
            current["content"] = placeholder
        if quotes := obsolete_quotes.get(run_id):
            current["content"] = _hide_stale_memory_quotes(current["content"], quotes)
            current["supplements"] = [{**supplement, "message": _hide_stale_memory_quotes(supplement["message"], quotes)}
                                      for supplement in item.get("supplements", [])]
        result.append(current)
    return result


def _stale_memory_quotes(tools, stale_calls):
    return sorted({call["args"]["source_quote"] for call in tools
                   if call["id"] in stale_calls and call["name"] in ("remember_profile", "learn_preference")
                   and (call.get("args") or {}).get("source_quote")}, key=len, reverse=True)


def _hide_stale_memory_quotes(message, quotes):
    if not message:
        return message
    for quote in quotes:
        message = message.replace(quote, "[失效偏好已省略]")
    return message


def delete_session(db: Session, user_id: str, session_id: str):
    """只删除当前用户的会话；消息和执行记录由外键级联删除。"""
    lock = get_lock(f"session:{user_id}:{session_id}")
    if not lock.acquire(blocking=False):
        raise BusinessException(message="该会话正在处理消息，暂时不能删除", code=409)
    try:
        item = get_owned_session(db, user_id, session_id, lock=True)
        db.delete(item)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise BusinessException(message="会话删除失败，请刷新列表后确认", code=500) from exc
    finally:
        lock.release()


def list_sessions(
    db: Session, current_user, query: SessionListQuery, active_session_ids: set[str] | None = None,
) -> PageResponse[SessionSummary]:
    # 小规模比赛数据直接过滤会话涉及的企业，撤销权限后不在列表泄漏旧标题。
    items = db.scalars(select(ChatSession).where(ChatSession.user_id == current_user.id).order_by(ChatSession.update_time.desc(), ChatSession.id)).all()
    runs_by_session = defaultdict(list)
    if items:
        for run in _session_runs(db, [item.id for item in items]):
            runs_by_session[run.session_id].append(run)
    readable = [item for item in items if _can_access(current_user, _session_access(item, runs_by_session[item.id]))]
    active_session_ids = active_session_ids or set()
    # 运行中的旧会话也要在收起后的历史列表中可见。
    readable.sort(key=lambda item: item.id not in active_session_ids)
    start = (query.page - 1) * query.page_size
    return PageResponse[SessionSummary](total=len(readable), list=[
        SessionSummary(
            session_id=item.id, title=item.title, create_time=item.create_time,
            update_time=item.update_time, running=item.id in active_session_ids,
        )
        for item in readable[start:start + query.page_size]
    ])


def _pack_model_calls(calls):
    """同轮复用已记录的输入消息，系统消息变化时复用公共前缀。"""
    indices = {}
    system_messages = {}
    packed = []
    for call in calls:
        item = dict(call)
        messages = item.get("messages")
        if isinstance(messages, list):
            item.pop("messages")
            entries = []
            for position, message in enumerate(messages):
                key = json.dumps(message, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                index = indices.get(key)
                content = message.get("content") if isinstance(message, dict) else None
                system_slot = (call.get("kind"), position) if (
                    isinstance(content, str) and message.get("role") == "system"
                ) else None
                if index is not None:
                    entries.append({"ref": index})
                else:
                    index = indices[key] = len(indices)
                    entry = {"message": message}
                    previous = system_messages.get(system_slot)
                    if previous is not None:
                        base_index, base_content = previous
                        prefix_length = len(commonprefix((base_content, content)))
                        if prefix_length >= 128:
                            entry = {
                                "base": base_index, "prefix": prefix_length,
                                "message": {**message, "content": content[prefix_length:]},
                            }
                    entries.append(entry)
                if system_slot is not None:
                    system_messages[system_slot] = (index, content)
            item["message_entries"] = entries
        packed.append(item)
    return packed


def _expand_model_calls(calls):
    """还原每次调用的原始消息顺序，兼容已有完整消息记录。"""
    messages = []
    expanded = []
    for call in calls:
        item = dict(call)
        entries = item.pop("message_entries", None)
        if entries is not None:
            inputs = []
            for entry in entries:
                if "ref" in entry:
                    message = messages[entry["ref"]]
                else:
                    message = entry["message"]
                    if "base" in entry:
                        prefix = messages[entry["base"]]["content"][:entry["prefix"]]
                        message = {**message, "content": prefix + message["content"]}
                    messages.append(message)
                inputs.append(message)
            item["messages"] = inputs
        expanded.append(item)
    return expanded


def _assign_run(db: Session, user_id: str, data: RunResponse) -> AgentRun:
    get_owned_session(db, user_id, str(data.session_id), lock=True)
    record = sanitize(data.model_dump(mode="json"))
    item = db.scalar(select(AgentRun).where(AgentRun.id == record["run_id"]).with_for_update().execution_options(populate_existing=True))
    if item is None:
        item = AgentRun(id=record["run_id"], session_id=record["session_id"])
        db.add(item)
    elif item.session_id != record["session_id"]:
        raise BusinessException(message="执行记录与会话不一致", code=409)
    elif item.status != "running" and item.status != record["status"]:
        raise BusinessException(message="本轮执行状态已经变更，不能覆盖已结束的记录", code=409)
    record["model_calls"] = _pack_model_calls(record["model_calls"])
    for name in ("agent_id", "parent_run_id", "delegation_key", "status", "request", "model_calls", "tools", "memories", "company_ids", "events", "answer", "error"):
        setattr(item, name, record[name])
    return item


def save_run(db: Session, user_id: str, data: RunResponse, paused_checkpoint_id=None):
    item = _assign_run(db, user_id, data)
    if paused_checkpoint_id:
        item.paused_checkpoint_id = paused_checkpoint_id
    db.commit()


def get_run(db: Session, user_id: str, run_id: str, current_user=None) -> RunResponse:
    item = db.scalar(select(AgentRun).join(ChatSession).where(AgentRun.id == str(run_id), ChatSession.user_id == user_id))
    if item is None:
        raise BusinessException(message="运行记录不存在或不属于当前用户", code=404)
    if current_user is not None:
        _require_access(current_user, _run_access(item))
        if "_access" not in item.memories:
            # 旧模型输入可能包含本会话更早的工具结果。
            session = get_owned_session(db, user_id, item.session_id)
            _require_access(current_user, _session_access(session, _session_runs(db, [session.id])))
    children = db.scalars(select(AgentRun).where(AgentRun.parent_run_id == item.id).order_by(AgentRun.create_time)).all()
    tools = [dict(record) for record in item.tools]
    receipts = {receipt.operation_id: receipt for receipt in db.scalars(select(OperationReceipt).where(
        OperationReceipt.run_id == item.id, OperationReceipt.user_id == user_id,
    ))} if any(record.get("operation_id") for record in tools) else {}
    for record in tools:
        if not (receipt := receipts.get(record.get("operation_id"))):
            continue
        if current_user is not None and BusinessPermission.INVOICE_READ not in company_permissions(current_user, receipt.company_id):
            continue
        current = db.get(Invoice, (receipt.company_id, receipt.invoice_no), populate_existing=True)
        matches = current is not None and all(getattr(current, field) == receipt.result[field] for field in receipt.fields)
        record["receipt"] = {"operation_id": receipt.operation_id, "status": "committed",
                             "current_matches": matches, "fields": receipt.fields}
    return RunResponse(
        run_id=item.id, session_id=item.session_id,
        agent_id=item.agent_id, parent_run_id=item.parent_run_id, delegation_key=item.delegation_key,
        children=[{"run_id": row.id, "agent_id": row.agent_id, "name": row.memories.get("_agent", {}).get("name", row.agent_id),
                   "status": row.status} for row in children if current_user is None or _can_access(current_user, _run_access(row))],
        model_calls=_expand_model_calls(item.model_calls), tools=tools,
        **{name: getattr(item, name) for name in ("status", "request", "memories", "company_ids", "events", "answer", "error")},
    )


def read_context_source(db, user, session_id, data, revision):
    session = load_session(db, user.id, session_id, user)
    if data.run_id:
        run = get_run(db, user.id, str(data.run_id), user)
        if run.parent_run_id:
            raise BusinessException(message="子运行结果请通过本轮授权的交接产物读取", code=403)
        if str(run.session_id) != session_id:
            raise BusinessException(message="运行结果不属于当前会话", code=404)
        call = next((item for item in run.tools if item["id"] == data.tool_call_id and "result" in item), None)
        if call is None:
            raise BusinessException(message="没有对应的工具结果", code=404)
        if call["id"] in stale_profile_calls(db, user.id, [call]):
            raise BusinessException(message="该个人档案已变更或删除，请查询当前有效档案", code=409)
        result = call["result"]
        if run.memories.get("_kb_revision") != revision and not data.historical:
            if call["name"] in RULE_TOOLS or call["name"] == GAP_WORKFLOW_TOOL:
                raise BusinessException(message="规则资料已变更，请重新查询适用规则", code=409)
            result = dict(result)
            result.pop("rule_sources", None)
            result.pop("checks", None)
            result.pop("gap_checks", None)
        content = json.dumps(result, ensure_ascii=False)
        ref = {"run_id": str(data.run_id), "tool_call_id": data.tool_call_id}
        if data.historical:
            ref.update(historical=True, rule_revision=run.memories.get("_kb_revision"))
    else:
        completed = filter_outdated_rule_answers(
            [item for item in session["messages"] if item["status"] == "completed"], user.id, session_id, revision, db,
        )
        if data.query:
            rows = [item for item in history_user_sources(completed) if item["content"].strip()]
            matched = [item for item in reversed(rows) if data.query.casefold() in item["content"].casefold()]
            return {"list": [{"message_id": item["message_id"], "sequence": item["sequence"],
                              "preview": item["content"][:150]} for item in matched[data.offset:data.offset + 10]],
                    "total": len(matched), "next_offset": data.offset + 10 if data.offset + 10 < len(matched) else None}
        row = next((item for item in history_sources(completed) if item["message_id"] == str(data.message_id)
                    and item["content"].strip()), None)
        if row is None:
            raise BusinessException(message="没有对应的会话消息", code=404)
        content = row["content"]
        ref = {"message_id": row["message_id"]}
    end = data.offset + data.limit
    return {"source": ref, "content": content[data.offset:end], "next_offset": end if end < len(content) else None}


def search_history(db, user, data, *, exclude_session=None):
    """从已完成回合派生跨会话线索。每条命中保留原话及成功工具的编号。"""
    statement = select(AgentRun, ChatSession.title).join(ChatSession).where(
        ChatSession.user_id == user.id, AgentRun.parent_run_id.is_(None), AgentRun.status == "completed",
    ).options(load_only(AgentRun.id, AgentRun.session_id, AgentRun.request, AgentRun.memories,
                        AgentRun.company_ids, AgentRun.tools, AgentRun.create_time))
    if exclude_session:
        statement = statement.where(AgentRun.session_id != exclude_session)
    if data.company_id:
        if not company_permissions(user, data.company_id):
            raise BusinessException(message="没有该企业的历史资料权限", code=403)
        statement = statement.where(cast(AgentRun.company_ids, Text).contains(json.dumps(data.company_id), autoescape=True))
    if data.month:
        statement = statement.where(or_(cast(AgentRun.tools, Text).contains(data.month, autoescape=True),
                                        cast(AgentRun.request, Text).contains(data.month, autoescape=True)))
    if data.query:
        encoded = json.dumps(data.query)[1:-1]
        supplements = cast(AgentRun.memories["_supplements"], Text)
        statement = statement.where(or_(
            AgentRun.request["message"].as_string().contains(data.query, autoescape=True),
            supplements.contains(data.query, autoescape=True),
            supplements.contains(encoded, autoescape=True),
            cast(AgentRun.tools, Text).contains(data.query, autoescape=True),
            ChatSession.title.contains(data.query, autoescape=True),
        ))
    entries = []
    access_by_session = {}
    private_titles = {}
    page_size = 5
    start = (data.page - 1) * page_size
    visible = 0
    for run, title in db.execute(statement.order_by(AgentRun.create_time.desc(), AgentRun.id)):
        if run.session_id not in access_by_session:
            try:
                access_by_session[run.session_id] = conversation_access(db, user, run.session_id)
            except BusinessException as exc:
                if exc.code not in (403, 404):
                    raise
                access_by_session[run.session_id] = None
        access = access_by_session[run.session_id]
        if access is None or not _can_access(user, _run_access(run)):
            continue
        quotes = _stale_memory_quotes(run.tools, stale_profile_calls(db, user.id, run.tools))
        if data.query and any(data.query.casefold() in quote.casefold() for quote in quotes):
            continue
        if run.session_id not in private_titles:
            original_tools = db.scalar(select(AgentRun.tools).join(ChatMessage, ChatMessage.run_id == AgentRun.id)
                                       .where(ChatMessage.session_id == run.session_id, ChatMessage.role == "assistant")
                                       .order_by(ChatMessage.sequence).limit(1))
            private_titles[run.session_id] = (
                bool(_stale_memory_quotes(original_tools, stale_profile_calls(db, user.id, original_tools)))
                if original_tools else False
            )
        visible += 1
        if visible <= start:
            continue
        if len(entries) >= page_size:
            break
        assistant = db.scalar(select(ChatMessage).where(ChatMessage.run_id == run.id, ChatMessage.role == "assistant")
                              .options(load_only(ChatMessage.sequence)))
        message_id = db.scalar(select(ChatMessage.id).where(
            ChatMessage.session_id == run.session_id, ChatMessage.sequence == assistant.sequence - 1, ChatMessage.role == "user",
        )) if assistant else None
        sources = [{"message_id": message_id, "text": _hide_stale_memory_quotes(run.request.get("message", ""), quotes)}] if message_id else []
        sources.extend({"message_id": item["id"], "text": _hide_stale_memory_quotes(item["message"], quotes)}
                       for item in run.memories.get("_supplements", []) if item.get("message"))
        if data.query:
            sources.sort(key=lambda source: data.query.casefold() in source["text"].casefold(), reverse=True)
        previews = []
        for source in sources[:2]:
            begin = max(0, source["text"].casefold().find((data.query or "").casefold()) - 40)
            previews.append({"message_id": source["message_id"], "excerpt": source["text"][begin:begin + 160]})
        tools = [{"name": item["name"], "tool_call_id": item["id"],
                  "scope": {key: (item.get("args") or {})[key] for key in ("company_id", "month", "invoice_no", "transaction_no")
                            if (item.get("args") or {}).get(key) is not None}}
                 for item in run.tools if (item.get("result") or {}).get("ok") and item.get("name") not in MEMORY_TOOLS]
        entries.append(({
            "session_id": run.session_id, "title": "历史会话" if private_titles[run.session_id] else title, "run_id": run.id,
            "recorded_at": run.create_time.isoformat(timespec="seconds") + "Z",
            "sources": previews, "tools": tools[-4:],
        }, access))
    return entries, visible > start + page_size


def event_steps(events) -> list[str]:
    """沿用 lab-agent 页面中的状态、工具开始 / 完成和结果预览。"""
    steps = []
    for event in events:
        if event["type"] == "status":
            steps.append(event.get("message", "正在思考…"))
        elif event["type"] == "tool_start":
            steps.append(f"开始：{event.get('label', event.get('name', '工具'))}")
        elif event["type"] == "tool_end":
            steps.append(f"完成：{event.get('label', event.get('name', '工具'))}")
            if event.get("preview"):
                steps.append(f"结果预览：{event['preview']}")
        elif event["type"] == "error":
            steps.append(event.get("message", "本轮未完成"))
    return steps


def save_turn(db: Session, user_id: str, data: RunResponse, checkpoint_id=None):
    """同一事务保存运行结果和一对消息，重复收尾不重复插入。"""
    if data.status not in ("completed", "error", "cancelled"):
        raise BusinessException(message="只有已结束的运行可以保存聊天消息", code=422)
    session = get_owned_session(db, user_id, str(data.session_id), lock=True)
    existing = db.scalar(select(ChatMessage.id).where(ChatMessage.run_id == str(data.run_id), ChatMessage.role == "assistant"))
    item = _assign_run(db, user_id, data)
    item.pause_requested = False
    item.paused_checkpoint_id = None
    if existing is None:
        db.flush()
        sequence = db.scalar(select(func.max(ChatMessage.sequence)).where(ChatMessage.session_id == session.id)) or 0
        content = item.answer or item.error or "本轮未完成，请查询当前数据确认"
        db.add_all([
            ChatMessage(
                id=str(uuid4()), session_id=session.id, sequence=sequence + 1, role="user", content=item.request["message"],
                status=data.status, steps=[],
                run_id=item.id if {"_task_reference", "_attached_files", "_mentions"} & item.memories.keys() else None,
            ),
            ChatMessage(id=str(uuid4()), session_id=session.id, run_id=str(data.run_id), sequence=sequence + 2, role="assistant", content=content, status=data.status, steps=event_steps(item.events)),
        ])
    session.company_ids = sorted(set(session.company_ids) | set(data.company_ids))
    if checkpoint_id:
        session.checkpoint_id = checkpoint_id
    session.update_time = _utc_now()
    db.commit()


def tool_attempted_business(call):
    """区分已调工具但被服务拒绝的记录与可能已进入业务操作的记录。"""
    if call.get("status") in ("blocked", "skipped"):
        return False
    return call.get("executed", True)
