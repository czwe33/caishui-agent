from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select

from app.common.exceptions import BusinessException
from app.models.agent_definition import AgentCapability, AgentDefinition
from app.schemas.agent_definition import AgentConfigDraft, AgentRequest, CapabilityRequest, ConfigDraft, ConfigDraftRef, SkillConfigDraft
from app.services import agent_definition_service, agent_store_service
from app.services.agent_tool_meta import (
    AGENT_AUTHOR_ID, AUTHORING_DRAFT_TOOLS, DELEGATE_AGENT_TOOL, MEMORY_TOOLS, MUTATION_TOOLS, SKILL_AUTHOR_ID, TOOL_SPECS,
)
from app.services.permission_service import can_manage_agents


_draft_adapter = TypeAdapter(ConfigDraft)


def require_authoring(user, agent_id, expected=None):
    if not can_manage_agents(user) or agent_id not in AUTHORING_DRAFT_TOOLS or (expected and agent_id != expected):
        raise BusinessException(message="当前 Agent 或账号没有创建草稿的权限", code=403)


def _available_capabilities(db, agent_id):
    known_tools = set(agent_definition_service.tool_ids()) - MEMORY_TOOLS
    if agent_id == AGENT_AUTHOR_ID:
        known_tools -= MUTATION_TOOLS
    rows = db.scalars(select(AgentCapability).where(AgentCapability.enabled.is_(True))
                      .order_by(AgentCapability.kind, AgentCapability.name)).all()
    return {row.id: row for row in rows if (row.kind == "tool" and row.id in known_tools)
            or (row.kind != "tool" and agent_id == AGENT_AUTHOR_ID)}


def get_catalog(db, user, agent_id):
    require_authoring(user, agent_id)
    available = _available_capabilities(db, agent_id)
    groups = {}
    for key, row in available.items():
        if row.kind == "tool":
            spec = TOOL_SPECS[key]
            groups.setdefault(spec.group, []).append({"id": key, "name": row.name, "returns": spec.returns,
                                                      "mutation": spec.mutation, "permission_scope": spec.permission_scope,
                                                      "parameters": list(spec.parameters)})
    return {
        "tools": groups,
        "skills": [{"id": row.id, "name": row.name, "instructions": row.config["instructions"][:600],
                    "tool_ids": [key for key in row.config.get("tool_ids", []) if key in available],
                    "unavailable_tools": [key for key in row.config.get("tool_ids", []) if key not in available]}
                   for row in available.values() if row.kind == "skill"],
        "knowledge": [{"id": row.id, "name": row.name} for row in available.values() if row.kind == "knowledge"],
        "model_profiles": list(agent_definition_service.model_profiles()) if agent_id == AGENT_AUTHOR_ID else [],
    }


def prepare_skill(db, user, agent_id, draft, previous=None):
    require_authoring(user, agent_id, SKILL_AUTHOR_ID)
    fields, notes = _draft_fields(draft, previous)
    if not fields.get("name") or not fields.get("instructions"):
        raise BusinessException(message="新 Skill 草稿需要名称与办理指引", code=422)
    tool_ids = list(dict.fromkeys(fields.get("tool_ids", [])))
    _require_references(db, agent_id, tool_ids)
    config = CapabilityRequest.model_validate({**fields, "kind": "skill", "tool_ids": tool_ids})
    return SkillConfigDraft(configuration=config, notes=notes)


def prepare_agent(db, user, agent_id, draft, previous=None):
    require_authoring(user, agent_id, AGENT_AUTHOR_ID)
    fields, notes = _draft_fields(draft, previous)
    if not all(fields.get(key) for key in ("name", "description", "system_prompt")):
        raise BusinessException(message="新子 Agent 草稿需要名称、职责描述和系统提示词", code=422)
    config = AgentRequest.model_validate({**fields, "enabled": False,
        "capability_ids": list(dict.fromkeys(fields.get("capability_ids", [])))})
    _require_references(db, agent_id, config.capability_ids)
    agent_definition_service.validate_agent_config(db, config)
    row = AgentDefinition(revision=0, **config.model_dump())
    profile = agent_definition_service.assemble_agent(db, user, row, delegated=True)
    unavailable = [f"{key}（{profile['unavailable_tools'][key]}）"
                   for key in config.capability_ids if key in profile["unavailable_tools"]]
    if unavailable:
        raise BusinessException(message="草稿中包含无法装配的工具：" + "、".join(unavailable), code=422)
    return AgentConfigDraft(configuration=config, notes=notes)


def _draft_fields(draft, previous):
    previous = previous or {}
    changes = draft.model_dump(exclude_none=True)
    notes = changes.pop("notes", previous.get("notes", []))
    return {**previous.get("configuration", {}), **changes}, notes


def _require_references(db, agent_id, keys):
    unavailable = sorted(set(keys) - _available_capabilities(db, agent_id).keys())
    if unavailable:
        raise BusinessException(message="草稿引用了当前不可选的配置：" + "、".join(unavailable), code=422)


def find_draft(agent_id, tools):
    tool_name = AUTHORING_DRAFT_TOOLS.get(agent_id)
    if tool_name:
        for call in reversed(tools):
            result = call.get("result") or {}
            if call.get("name") == tool_name and call.get("executed") and result.get("ok"):
                try:
                    draft = _draft_adapter.validate_python(result.get("data"))
                except ValidationError:
                    continue
                if draft.kind == ("skill" if agent_id == SKILL_AUTHOR_ID else "agent"):
                    return draft, call["id"]
    return None, None


def _tools_at_latest_scope(tools, memories):
    revision = len(memories.get("_supplements", []))
    return [call for call in tools if call.get("scope_revision", 0) == revision]


def completed_drafts(trace):
    if trace["status"] != "completed":
        return []
    tools = _tools_at_latest_scope(trace["tools"], trace["memories"])
    draft, _ = find_draft(trace.get("agent_id"), tools)
    if draft:
        return [ConfigDraftRef(run_id=trace["run_id"], kind=draft.kind, name=draft.configuration.name)]
    drafts = {}
    for call in tools:
        result = call.get("result") or {}
        if call.get("name") == DELEGATE_AGENT_TOOL and result.get("ok"):
            data = result.get("data") or {}
            if data.get("draft_kind"):
                run_id = data["child_run_id"]
                drafts[run_id] = ConfigDraftRef(run_id=run_id, kind=data["draft_kind"], name=data["draft_name"])
    return list(drafts.values())


def get_draft(db, user, run_id):
    if not can_manage_agents(user):
        raise BusinessException(message="当前账号没有管理 Agent 和能力的权限", code=403)
    run = agent_store_service.get_run(db, user.id, str(run_id), user)
    tools = run.tools if run.parent_run_id else _tools_at_latest_scope(run.tools, run.memories)
    draft, _ = find_draft(run.agent_id, tools)
    if run.status != "completed" or draft is None:
        raise BusinessException(message="本次运行没有可打开的配置草稿", code=404)
    return draft


def prior_draft(db, user, rows):
    for message in reversed(rows):
        drafts = message.get("config_drafts") or []
        if message["role"] == "assistant" and drafts:
            return get_draft(db, user, drafts[-1]["run_id"]).model_dump(mode="json")
    return None
