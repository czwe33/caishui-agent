from collections import defaultdict

from sqlalchemy import func, or_, select

from app.common.constants import CloseStatus, EDITABLE_INVOICE_FIELDS
from app.common.exceptions import BusinessException
from app.models.agent_definition import AgentCapability, AgentDefinition
from app.models.agent_run import AgentRun
from app.models.chat_session import ChatSession
from app.models.monthly_close import MonthlyClose
from app.schemas.agent_definition import AgentRequest, DEFAULT_AGENT_ID
from app.schemas.monthly_close import CloseTaskListQuery
from app.services import agent_definition_service, agent_service, agent_store_service, monthly_close_service
from app.services.agent_tool_meta import AGENT_COORDINATION_TOOLS, CHAT_FILE_TOOLS, INVOICE_ISSUES_TOOL, TOOL_SPECS


def preview_agent(db, user, *, draft=None, agent_id=None, delegated=False):
    """生成配置预览。仅装配指引和工具定义，不加载会话或调用模型。"""
    if draft is None:
        row = agent_definition_service.get_agent_definition(db, agent_id)
        configuration = AgentRequest.model_validate(row, from_attributes=True)
    else:
        configuration = AgentRequest.model_validate(draft.model_dump(exclude={"agent_id", "delegated"}))
        agent_definition_service.validate_agent_config(db, configuration, draft.agent_id)
        row = AgentDefinition(id=draft.agent_id, revision=0, **configuration.model_dump())
        delegated = draft.delegated
    profile = agent_definition_service.assemble_agent(db, user, row, delegated=delegated)
    names = set(profile["tools"])
    if profile["candidates"]:
        names.update(AGENT_COORDINATION_TOOLS)
    capabilities = db.scalars(select(AgentCapability).where(AgentCapability.id.in_(row.capability_ids)))
    registered = {item.id: item for item in capabilities}
    return {
        "configuration": configuration,
        "model_name": agent_definition_service.model_profiles().get(profile["profile"]) or None,
        **{key: profile[key] for key in ("temperature", "max_tool_calls", "recursion_limit", "read_max_retries", "kb_search_strategy")},
        "system_prompt": agent_service.render_agent_instructions(
            agent_service.AgentOptions(), profile, names, profile["read_only"], delegated,
        ),
        "tools": [
            {"id": key, "name": spec.label, "group": spec.group, "permissions": spec.permissions,
             "permission_scope": spec.permission_scope, "requires_attachment": key in CHAT_FILE_TOOLS}
            for key, spec in TOOL_SPECS.items() if key in names
        ],
        "unavailable_tools": profile["unavailable_tools"],
        "unavailable_capabilities": {
            key: "能力已停用" if key in registered else "未登记"
            for key in row.capability_ids if key not in registered or not registered[key].enabled
        },
        "skills": profile["skills"],
        "members": profile["candidates"],
        "rule_ids": profile["rule_ids"],
    }


def _related_agents(db, agent_id, capability_id):
    agents = db.scalars(select(AgentDefinition).order_by(AgentDefinition.id)).all()
    if agent_id:
        agent_definition_service.get_agent_definition(db, agent_id)
        return [
            {"id": item.id, "name": item.name, "enabled": item.enabled,
             "reasons": ["当前 Agent" if item.id == agent_id else "配置为可分派成员"]}
            for item in agents if item.id == agent_id or agent_id in item.delegate_ids
        ]
    capability = db.get(AgentCapability, capability_id)
    if capability is None:
        raise BusinessException(message="能力不存在", code=404)
    skills = {}
    if capability.kind == "tool":
        for item in db.scalars(select(AgentCapability).where(AgentCapability.kind == "skill")):
            if capability_id in item.config.get("tool_ids", []):
                skills[item.id] = item.name
    result = []
    for agent in agents:
        reasons = ["直接绑定"] if capability_id in agent.capability_ids else []
        reasons.extend(f"由 Skill「{skills[key]}」引用" for key in agent.capability_ids if key in skills)
        if reasons:
            result.append({"id": agent.id, "name": agent.name, "enabled": agent.enabled, "reasons": reasons})
    return result


def _record_task_links(row, links):
    reference = row.memories.get("_task_reference") or {}
    issue = reference.get("issue") or {}
    if reference.get("task_id") and issue.get("id"):
        links[reference["task_id"]].add(issue["id"])
    for call in row.tools:
        result = call.get("result") or {}
        if call.get("name") != INVOICE_ISSUES_TOOL or not result.get("ok"):
            continue
        task = result.get("data")
        if not isinstance(task, dict) or not task.get("id"):
            continue
        for invoice in (call.get("args") or {}).get("invoices", []):
            for field in invoice.get("fields", []):
                if field in EDITABLE_INVOICE_FIELDS and invoice.get("invoice_no"):
                    item = monthly_close_service.invoice_followup_issue(invoice["invoice_no"], field)
                    links[task["id"]].add(item.id)


def _active_sessions(db, run_ids):
    if not run_ids:
        return {}
    rows = db.execute(
        select(AgentRun.session_id, AgentRun.status, ChatSession.user_id)
        .join(ChatSession, ChatSession.id == AgentRun.session_id)
        .where(AgentRun.parent_run_id.is_(None), AgentRun.status.in_(("running", "paused")),
               AgentRun.id.in_(run_ids))
        .order_by(AgentRun.update_time.desc())
    )
    sessions = {}
    for row in rows:
        sessions.setdefault(row.session_id, row)
    return sessions


def change_impact(db, user, *, agent_id=None, capability_id=None):
    """全局影响只返回计数，逐条资料按当前用户的可见范围返回。"""
    agents = _related_agents(db, agent_id, capability_id)
    effective_agent = func.coalesce(AgentRun.agent_id, ChatSession.agent_id, DEFAULT_AGENT_ID)
    target = AgentRun.request["target_agent_id"].as_string()
    configured_ids = {agent_id} if agent_id else {item["id"] for item in agents}
    conditions = [effective_agent.in_(configured_ids), target.in_(configured_ids)]
    if capability_id:
        conditions.append(AgentRun.memories["_agent"]["versions"][capability_id].as_integer().is_not(None))
    rows = db.execute(
        select(AgentRun.id, AgentRun.parent_run_id, AgentRun.status, AgentRun.tools, AgentRun.memories,
               AgentRun.request, effective_agent.label("effective_agent"))
        .join(ChatSession, ChatSession.id == AgentRun.session_id)
        .where(or_(*conditions))
    )
    active_ids, links = set(), defaultdict(set)
    for row in rows:
        snapshot = row.memories.get("_agent") or {}
        affected = row.effective_agent in configured_ids
        if capability_id and "versions" in snapshot:
            affected = capability_id in snapshot["versions"]
        targeted = row.request.get("target_agent_id") in configured_ids
        if affected or targeted:
            if row.parent_run_id or row.status in ("running", "paused"):
                active_ids.add(row.parent_run_id or row.id)
            _record_task_links(row, links)
    sessions = _active_sessions(db, active_ids)
    own_sessions = []
    for row in sessions.values():
        if row.user_id != user.id:
            continue
        try:
            agent_store_service.conversation_access(db, user, row.session_id)
        except BusinessException as exc:
            if exc.code not in (403, 404):
                raise
        else:
            own_sessions.append({"id": row.session_id, "status": row.status})
    pending = set()
    if links:
        for task in db.scalars(select(MonthlyClose).where(MonthlyClose.id.in_(links), MonthlyClose.status == CloseStatus.OPEN)):
            if any(item["id"] in links[task.id] and item["status"] == CloseStatus.OPEN for item in task.issues):
                pending.add(task.id)
    own_tasks = []
    if pending:
        own_tasks = [
            {"id": task.id, "company_id": task.company_id, "month": task.month}
            for task in monthly_close_service.list_tasks(db, user, CloseTaskListQuery()) if task.id in pending
        ]
    return {
        "agents": agents,
        "running_sessions": sum(row.status == "running" for row in sessions.values()),
        "paused_sessions": sum(row.status == "paused" for row in sessions.values()),
        "own_sessions": own_sessions,
        "pending_tasks": len(pending),
        "own_tasks": own_tasks,
    }
