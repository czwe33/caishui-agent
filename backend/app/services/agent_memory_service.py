import hashlib
import unicodedata
from uuid import uuid4

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.database import _utc_now
from app.models.agent_memory import AgentMemory, AgentMemoryRevision
from app.models.user import User
from app.schemas.agent_memory import (
    BookmarkMemory, MemoryItem, MemoryQuery, MemoryResponse,
    MemoryRevisionResponse, MemorySave, MemorySource, MemoryStateChange, TextPreferenceMemory,
)
from app.services import chat_file_service, monthly_close_service
from app.services.permission_service import require_company_access


def _key(name):
    normalized = unicodedata.normalize("NFKC", name)
    return hashlib.sha256(" ".join(normalized.casefold().split()).encode()).hexdigest()


def _item(row):
    if row.status == "deleted":
        return None
    return MemoryItem(name=row.name, value=row.value, company_id=row.company_id or None, activity=row.activity or None)


def _response(row):
    return MemoryResponse(id=row.id, item=_item(row), status=row.status, version=row.version,
                          source=row.source, updated_at=row.update_time)


def visible_memory(db, user, row):
    result = _response(row)
    try:
        memory_target(db, user, result.item)
    except BusinessException as exc:
        if exc.code not in (403, 404):
            raise
        return result.model_copy(update={"item": None, "source": None})
    return result.model_copy(update={"source": _visible_source(db, user, row.source)})


def _visible_source(db, user, source):
    if not source:
        return None
    if not source.get("session_id"):
        return MemorySource.model_validate(source)
    from app.services.agent_store_service import conversation_access

    try:
        conversation_access(db, user, source["session_id"])
    except BusinessException as exc:
        if exc.code not in (403, 404):
            raise
        return MemorySource(kind=source["kind"])
    return MemorySource.model_validate(source)


def memory_target(db, user, item):
    """保存和应用记忆时复核企业、待办和附件，返回可审计的授权范围。"""
    access = {}
    if item is None:
        return access, None
    if item.company_id:
        require_company_access(db, user, item.company_id)
        access[item.company_id] = []
    value = item.value
    resolved = None
    if isinstance(value, BookmarkMemory):
        if value.issue:
            issue, required = monthly_close_service.get_issue_reference(db, user, value.issue)
            if item.company_id and item.company_id != issue.company_id:
                raise BusinessException(message="待办与档案企业范围不一致", code=422)
            access[issue.company_id] = sorted(required)
            resolved = issue.model_dump(mode="json")
        else:
            resolved = chat_file_service.accessible_files(db, user, [value.file_id])[0]
    return access, resolved


def _owned(db, user_id, memory_id, *, lock=False):
    statement = select(AgentMemory).where(AgentMemory.user_id == user_id, AgentMemory.id == str(memory_id))
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    row = db.scalar(statement)
    if row is None:
        raise BusinessException(message="找不到这条记忆", code=404)
    return row


def _lock_user(db, user_id):
    user = db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
    if user is None:
        raise BusinessException(message="找不到当前用户", code=404)
    return user


def _operation_key(user_id, operation_id):
    return hashlib.sha256(f"{user_id}:{operation_id or uuid4()}".encode()).hexdigest()


def _previous_operation(db, key):
    return db.scalar(select(AgentMemoryRevision).where(AgentMemoryRevision.operation_id == key).with_for_update())


def _record_revision(db, user, row, key, operation):
    try:
        db.flush()
        item = _item(row)
        result = visible_memory(db, user, row)
        db.add(AgentMemoryRevision(memory_id=row.id, version=row.version, operation_id=key, operation=operation,
                                   content={"item": item.model_dump(mode="json"), "source": row.source} if item else None))
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise BusinessException(message="记忆版本发生冲突，请读取最新版本", code=409) from exc
    return result


def list_memories(db: Session, user: User, data: MemoryQuery, *, for_agent=False):
    statement = select(AgentMemory).where(AgentMemory.user_id == user.id, AgentMemory.status != "deleted")
    if data.kind:
        statement = statement.where(AgentMemory.kind == data.kind)
    if data.name:
        statement = statement.where(or_(
            AgentMemory.key == _key(data.name),
            and_(AgentMemory.kind == "preference", AgentMemory.name.contains(data.name, autoescape=True)),
        ))
    if for_agent:
        company = AgentMemory.company_id.in_(("", data.company_id or ""))
        activity = AgentMemory.activity.in_(("", data.activity or ""))
        named_target = AgentMemory.kind.in_(("report", "bookmark"))
        if data.name and not data.company_id:
            company = or_(company, named_target)
        if data.name and not data.activity:
            activity = or_(activity, named_target)
        statement = statement.where(company, activity)
        if not data.include_disabled:
            statement = statement.where(AgentMemory.status == "active")
    else:
        if data.company_id:
            statement = statement.where(AgentMemory.company_id == data.company_id)
        if data.activity:
            statement = statement.where(AgentMemory.activity == data.activity)
    rows = db.scalars(statement.order_by(AgentMemory.update_time.desc(), AgentMemory.id)).all()
    visible = []
    for row in rows:
        try:
            access, target = memory_target(db, user, _item(row))
        except BusinessException as exc:
            if exc.code not in (403, 404):
                raise
            if for_agent:
                continue
            # 权限撤销后仍可管理自己的档案状态；关联内容继续隔离。
            visible.append((_response(row).model_copy(update={"item": None, "source": None}), {}, None))
            continue
        response = _response(row)
        response.source = None if for_agent else _visible_source(db, user, row.source)
        visible.append((response, access, target))
    if for_agent:
        visible.sort(key=lambda entry: bool(entry[0].item.company_id) + bool(entry[0].item.activity), reverse=True)
    start = (data.page - 1) * data.page_size
    return visible[start:start + data.page_size], len(visible)


def memory_page(db: Session, user: User, data: MemoryQuery):
    rows, total = list_memories(db, user, data)
    return PageResponse(list=[row for row, _, _ in rows], total=total)


def memory_history(db: Session, user: User, memory_id):
    row = _owned(db, user.id, memory_id)
    memory_target(db, user, _item(row))
    revisions = db.scalars(select(AgentMemoryRevision).where(AgentMemoryRevision.memory_id == row.id)
                           .order_by(AgentMemoryRevision.version.desc())).all()
    result = []
    for revision in revisions:
        content = revision.content or {}
        item = MemoryItem.model_validate(content["item"]) if content.get("item") else None
        memory_target(db, user, item)
        result.append(MemoryRevisionResponse(version=revision.version, operation=revision.operation,
                                             item=item, source=_visible_source(db, user, content.get("source")),
                                             recorded_at=revision.create_time))
    return result


def save_memory(db: Session, user: User, data: MemorySave, source, operation_id=None):
    user = _lock_user(db, user.id)
    operation_key = _operation_key(user.id, operation_id)
    previous = _previous_operation(db, operation_key)
    if previous:
        row = _owned(db, user.id, previous.memory_id, lock=True)
        memory_target(db, user, _item(row))
        return visible_memory(db, user, row)
    item = data.item
    memory_target(db, user, item)
    name_key = item.value.content if isinstance(item.value, TextPreferenceMemory) else item.name
    scope = {"kind": item.value.kind, "key": _key(name_key), "company_id": item.company_id or "", "activity": item.activity or ""}
    # MySQL 即使已锁定用户，普通 SELECT 仍可能读到鉴权时打开的旧快照。
    same_scope = db.scalar(select(AgentMemory).filter_by(user_id=user.id, **scope)
                           .with_for_update().execution_options(populate_existing=True))
    row = _owned(db, user.id, data.memory_id, lock=True) if data.memory_id else same_scope
    if row is not None and data.memory_id and row.kind != item.value.kind:
        raise BusinessException(message="更正记忆时请沿用原类型", code=422)
    if same_scope is not None and row is not None and same_scope.id != row.id:
        raise BusinessException(message="该范围已有同名记忆", code=409)
    if row is not None and data.memory_id and data.expected_version != row.version:
        raise BusinessException(message="记忆已被更新，请读取最新版本后更正", code=409)
    if row is not None and source["kind"] == "learned":
        # 已有手动或停用、删除的记录由用户管理，学习流程不恢复旧记录。
        return visible_memory(db, user, row)
    if row is not None and (row.status == "active" or data.memory_id) and _item(row) == item:
        return visible_memory(db, user, row)
    if row is not None and row.status != "deleted" and not data.memory_id:
        raise BusinessException(message="已有同名记忆，请读取最新版本后更正", code=409)
    value = item.value.model_dump(mode="json")
    if row is None:
        row = AgentMemory(user_id=user.id, name=item.name, value=value, source=source, **scope)
        db.add(row)
    else:
        for field, value_for_field in scope.items():
            setattr(row, field, value_for_field)
        row.name, row.value, row.source = item.name, value, source
        if row.status == "deleted":
            row.status = "active"
        row.version, row.update_time = row.version + 1, _utc_now()
    return _record_revision(db, user, row, operation_key, "save")


def change_memory_state(db: Session, user: User, memory_id, data: MemoryStateChange, source, operation_id=None):
    user = _lock_user(db, user.id)
    row = _owned(db, user.id, memory_id, lock=True)
    operation_key = _operation_key(user.id, operation_id)
    previous = _previous_operation(db, operation_key)
    if previous:
        if previous.memory_id != row.id:
            raise BusinessException(message="操作编号已用于另一条记忆", code=409)
        return visible_memory(db, user, row)
    if row.version != data.expected_version:
        raise BusinessException(message="记忆已被更新，请读取最新版本", code=409)
    if row.status == data.status:
        return visible_memory(db, user, row)
    if row.status == "deleted":
        raise BusinessException(message="已删除的记忆需要由用户重新保存", code=409)
    if data.status == "active":
        memory_target(db, user, _item(row))
    row.status, row.version, row.update_time = data.status, row.version + 1, _utc_now()
    row.source = source
    if data.status == "deleted":
        row.name = row.value = row.source = None
        db.execute(update(AgentMemoryRevision).where(AgentMemoryRevision.memory_id == row.id).values(content=None))
    return _record_revision(db, user, row, operation_key, data.status)


def conversation_memory_source(run, quote):
    """来源只从已登记的本轮本人消息与中途补充中选取。"""
    for item in reversed(run.memories.get("_supplements", [])):
        if quote in item.get("message", ""):
            return {"kind": "chat", "session_id": run.session_id, "run_id": run.id,
                    "supplement_id": item["id"], "quote": quote}
    if quote in run.request.get("message", ""):
        return {"kind": "chat", "session_id": run.session_id, "run_id": run.id, "quote": quote}
    raise BusinessException(message="找不到本轮用户确认这项记忆的原话", code=422)


def learn_preference(db: Session, user: User, run, quote, operation_id):
    source = conversation_memory_source(run, quote)
    source["kind"] = "learned"
    data = MemorySave(item=MemoryItem(value=TextPreferenceMemory(kind="preference", content=quote)))
    result = save_memory(db, user, data, source, operation_id)
    return {"stored": result.status == "active", "id": str(result.id), "version": result.version, "status": result.status}


def has_file_bookmarks(db, user_id):
    return db.scalar(select(AgentMemory.id).where(
        AgentMemory.user_id == user_id, AgentMemory.kind == "bookmark", AgentMemory.status == "active",
        AgentMemory.value["file_id"].as_string().is_not(None),
    ).limit(1)) is not None


def presentation_defaults(db, user_id):
    rows = db.scalars(select(AgentMemory).where(
        AgentMemory.user_id == user_id, AgentMemory.kind == "presentation", AgentMemory.status == "active",
        AgentMemory.company_id == "", AgentMemory.activity == "",
    )).all()
    options = {}
    for row in rows:
        for key, value in row.value.items():
            if key != "kind" and value is not None:
                options.setdefault(key, set()).add(value)
    defaults = {name: next(iter(values)) for name, values in options.items() if len(values) == 1}
    refs = [{"id": row.id, "version": row.version} for row in rows
            if any(row.value.get(key) == value for key, value in defaults.items())]
    return defaults, refs


def personal_preference_texts(db, user_id):
    rows = db.scalars(select(AgentMemory).where(
        AgentMemory.user_id == user_id, AgentMemory.kind == "preference", AgentMemory.status == "active",
        AgentMemory.company_id == "", AgentMemory.activity == "",
    ).order_by(AgentMemory.update_time.desc(), AgentMemory.id)).all()
    # 明确保存的偏好优先，按预算载入短列表；资料始终可按需查询。
    rows.sort(key=lambda row: (row.source or {}).get("kind") == "learned")
    texts, refs = [], []
    remaining = 4000
    for row in rows[:10]:
        value = row.value["content"]
        if len(value) > remaining:
            break
        texts.append({"content": value, "learned": (row.source or {}).get("kind") == "learned"})
        refs.append({"id": row.id, "version": row.version})
        remaining -= len(value)
    return texts, refs


def stale_profile_calls(db, user_id, calls, defaults=()):
    """在再次把档案工具结果交给模型前核对引用版本。"""
    references = {"presentation_defaults": {item["id"]: item["version"] for item in defaults}}
    for call in calls:
        result = call.get("result") or {}
        if call.get("name") not in ("find_profile", "remember_profile", "change_profile_state", "learn_preference") or not result.get("ok"):
            continue
        payload = result.get("data") or {}
        rows = payload.get("list", []) if call["name"] == "find_profile" else [payload]
        references[call["id"]] = {item["id"]: item["version"] for item in rows if "id" in item and "version" in item}
    ids = {id_ for versions in references.values() for id_ in versions}
    current = dict(db.execute(select(AgentMemory.id, AgentMemory.version).where(
        AgentMemory.user_id == user_id, AgentMemory.id.in_(ids),
    )).all()) if ids else {}
    return {call_id for call_id, versions in references.items()
            if any(current.get(id_) != version for id_, version in versions.items())}
