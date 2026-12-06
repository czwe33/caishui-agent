from uuid import uuid4

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.common.exceptions import BusinessException
from app.config import settings
from app.models.agent_definition import AgentCapability, AgentCapabilityRevision, AgentDefinition, AgentDefinitionRevision
from app.schemas.agent_definition import (
    AgentChoice, AgentDetail, AgentRequest, DEFAULT_AGENT_ID, MAX_AGENT_CAPABILITIES, MAX_AGENT_MEMBERS,
)
from app.services.agent_tool_meta import (
    AGENT_AUTHOR_ID, AGENT_COORDINATION_TOOLS, AUTHORING_CATALOG_TOOL, AUTHORING_DRAFT_TOOLS, AUTHORING_TOOLS,
    GAP_WORKFLOW_TOOL, MEMORY_TOOLS, MUTATION_TOOLS, RULE_TOOLS, SKILL_AUTHOR_ID, TOOL_SPECS,
)
from app.services.permission_service import can_manage_agents, is_admin


DEFAULT_KNOWLEDGE = "knowledge:default"
FILE_REVIEW_AGENT = "A005"
INVOICE_REVIEW_AGENT = "A002"
FILE_REVIEW_SKILL = "skill:read-documents"
INVOICE_REVIEW_SKILL = "skill:review-invoices"
FILE_REVIEW_TOOLS = ["read_chat_file", "total_chat_file_rows"]
INVOICE_REVIEW_TOOLS = ["query_invoices", "get_invoice_detail", "list_invoice_periods",
                        "get_tax_rules", GAP_WORKFLOW_TOOL, "list_monthly_close_tasks"]
AUTHORING_PROMPT = (
    "先读取可用配置目录。根据用户的业务目标明确输入、办理步骤、何时追问、输出和核对依据。"
    "企业、日期等每次运行才确定的值写成待确认范围。优先复用已启用的能力，只依赖目录中真实存在的功能。"
    "金额、授权与实际保存由财税服务核验。遇到缺少的系统能力，写明限制，不能承诺可办理。"
    "需求不足以起草时先问具体问题。新建时调用本角色的草稿工具提交完整配置。"
    "用户要求修订上一份草稿时调用同一个草稿工具并设置 revise=true，只传明确修改的字段，由程序保留其余字段。"
    "工具验证失败时按返回原因纠正。提交成功后简要解释设计和限制，告诉用户可在会话里打开草稿。"
)
AUTHORING_AGENTS = {
    SKILL_AUTHOR_ID: (
        "Skill 创建助手", "根据财税业务需求起草可复用的 Skill，生成办理指引并推荐现有工具。",
        "你负责创建 Skill。把任务写成可反复执行的办理指引，说明适用场景、必要输入、办理步骤和输出。"
        "无需工具的文字指引可以提交空工具列表。只有业务明确涉及修改时才推荐写入工具，并写明用户确认和保存后核验。",
    ),
    AGENT_AUTHOR_ID: (
        "子 Agent 创建助手", "根据财税业务需求设计专业子 Agent 的职责、系统提示词、模型档位和能力绑定。",
        "你负责创建只读专业子 Agent。职责描述要让协调者知道何时分派。"
        "系统提示词要说明专业范围、办理逻辑、异常和交付内容。模型档位从目录选择，优先用 default。"
        "生成的配置默认停用，用户可在管理页检查后决定何时启用及绑定给父 Agent。",
    ),
}


def model_profiles():
    return {"default": settings.LLM_MODEL, **{key: model for key, model in settings.LLM_MODEL_PROFILES.items()
                                            if model and key != "default" and len(key) <= 40}}


def tool_ids():
    return [name for name, spec in TOOL_SPECS.items()
            if not spec.reserved and name not in AGENT_COORDINATION_TOOLS and name not in AUTHORING_TOOLS]


def default_agent():
    return AgentDefinition(
        id=DEFAULT_AGENT_ID, name="财税助手", description="办理财税查询、规则解释和发票待办。",
        system_prompt="", model_profile="default", enabled=True, admin_only=False,
        read_only=False, revision=1, capability_ids=[*tool_ids(), DEFAULT_KNOWLEDGE, FILE_REVIEW_SKILL, INVOICE_REVIEW_SKILL],
        delegate_ids=[],
    )


def seed_catalog(db: Session):
    """工具执行入口来自代码注册表，数据库保存可复用能力的管理配置。"""
    existing = {row.id: row for row in db.scalars(select(AgentCapability))}
    for name in tool_ids():
        spec = TOOL_SPECS[name]
        config = {
            "parameters": list(spec.parameters), "returns": spec.returns,
            "permissions": [item.value for item in spec.permissions],
            "permission_scope": spec.permission_scope, "mutation": spec.mutation,
        }
        row = existing.get(name)
        if row is None:
            db.add(AgentCapability(id=name, kind="tool", name=spec.label, config=config))
        elif row.name != spec.label or row.config != config:
            row.name, row.config = spec.label, config
            row.revision += 1
    if DEFAULT_KNOWLEDGE not in existing:
        db.add(AgentCapability(id=DEFAULT_KNOWLEDGE, kind="knowledge", name="适用财税规则",
                               config={"all_applicable": True}))
    for key, name, instructions, tools in (
        (FILE_REVIEW_SKILL, "附件资料核对", "先读附件结构，再按任务定位所需区间，保留原文位置并指出歧义。", FILE_REVIEW_TOOLS),
        (INVOICE_REVIEW_SKILL, "发票必填项复核", "核对来源中的发票编号，按当前适用规则检查必填字段，说明规则版本。", INVOICE_REVIEW_TOOLS),
    ):
        if key not in existing:
            db.add(AgentCapability(id=key, kind="skill", name=name,
                                   config={"instructions": instructions, "tool_ids": tools, "rule_ids": []}))
    if db.get(AgentDefinition, FILE_REVIEW_AGENT) is None:
        db.add(AgentDefinition(
            id=FILE_REVIEW_AGENT, name="资料核对", description="读取用户明确提供的附件，定位表格记录和出处。",
            system_prompt="根据本次任务读取附件。核对表头和业务对象，说明歧义，返回可定位到原文的发现。",
            read_only=True, capability_ids=[FILE_REVIEW_SKILL],
        ))
    if db.get(AgentDefinition, INVOICE_REVIEW_AGENT) is None:
        db.add(AgentDefinition(
            id=INVOICE_REVIEW_AGENT, name="票据复核", description="按企业和月份检查发票必填字段，并说明适用规则。",
            system_prompt="核对来源中的发票编号与系统记录。使用发票缺项检查能力，说明适用规则和仍需补充的字段。",
            read_only=True, capability_ids=[INVOICE_REVIEW_SKILL, DEFAULT_KNOWLEDGE],
        ))
    new_authors = []
    for key, (name, description, prompt) in AUTHORING_AGENTS.items():
        if db.get(AgentDefinition, key) is None:
            db.add(AgentDefinition(id=key, name=name, description=description, system_prompt=prompt + AUTHORING_PROMPT))
            new_authors.append(key)
    root = db.get(AgentDefinition, DEFAULT_AGENT_ID)
    if root is None:
        root = default_agent()
        root.delegate_ids = [FILE_REVIEW_AGENT, INVOICE_REVIEW_AGENT, *AUTHORING_AGENTS]
        db.add(root)
    for agent_id, previous, current in (
        (DEFAULT_AGENT_ID, [*tool_ids(), DEFAULT_KNOWLEDGE], default_agent().capability_ids),
        (FILE_REVIEW_AGENT, FILE_REVIEW_TOOLS, [FILE_REVIEW_SKILL]),
        (INVOICE_REVIEW_AGENT, [*INVOICE_REVIEW_TOOLS, DEFAULT_KNOWLEDGE], [INVOICE_REVIEW_SKILL, DEFAULT_KNOWLEDGE]),
    ):
        row = db.get(AgentDefinition, agent_id)
        if row and row.revision == 1 and row.capability_ids == previous:
            row.capability_ids = current
            row.revision += 1
    if new_authors and not inspect(root).pending:
        members = list(dict.fromkeys([*root.delegate_ids, *new_authors]))[:20]
        if members != root.delegate_ids:
            root.delegate_ids = members
            root.revision += 1
    db.flush()
    seen = set(db.execute(select(AgentCapabilityRevision.capability_id, AgentCapabilityRevision.revision)).all())
    for row in db.scalars(select(AgentCapability)):
        if (row.id, row.revision) not in seen:
            _record_revision(db, row)
    known = set(db.execute(select(AgentDefinitionRevision.agent_id, AgentDefinitionRevision.revision)).all())
    for row in db.scalars(select(AgentDefinition)):
        if (row.id, row.revision) not in known:
            _record_agent_revision(db, row)
    db.flush()


def _record_revision(db, row):
    db.add(AgentCapabilityRevision(capability_id=row.id, revision=row.revision, name=row.name,
                                  enabled=row.enabled, config=row.config))


def _record_agent_revision(db, row):
    detail = AgentDetail.model_validate(row)
    db.add(AgentDefinitionRevision(agent_id=row.id, revision=row.revision,
                                   config=detail.model_dump(exclude={"id", "revision"})))


def list_choices(db, user):
    rows = db.scalars(select(AgentDefinition).order_by(AgentDefinition.id)).all()
    return [AgentChoice.model_validate(row) for row in rows or [default_agent()]
            if row.enabled and _can_use_agent(row, user)]


def _can_use_agent(row, user):
    return (not row.admin_only or is_admin(user)) and (row.id not in AUTHORING_AGENTS or can_manage_agents(user))


def _capabilities(db, ids):
    return {row.id: row for row in db.scalars(select(AgentCapability).where(AgentCapability.id.in_(ids)))}


def resolve_agent(db, user, agent_id):
    row = db.get(AgentDefinition, agent_id, populate_existing=True)
    if row is None and agent_id == DEFAULT_AGENT_ID:
        row = default_agent()
    if row is None or not row.enabled:
        raise BusinessException(message="指定的 Agent 不可用", code=404)
    if not _can_use_agent(row, user):
        raise BusinessException(message="你没有使用该 Agent 的权限", code=403)
    return row


def runtime_agent(db, user, agent_id, *, delegated=False):
    row = resolve_agent(db, user, agent_id)
    implicit_default = inspect(row).transient and row.id == DEFAULT_AGENT_ID
    return assemble_agent(db, user, row, delegated=delegated, implicit_default=implicit_default)


def execution_limits(row, delegated):
    budget = row.max_tool_calls
    if budget is None:
        budget = min(12, settings.AGENT_MAX_TOOL_CALLS) if delegated else settings.AGENT_MAX_TOOL_CALLS
    return {
        "temperature": row.temperature if row.temperature is not None else 0,
        "max_tool_calls": budget,
        "read_max_retries": row.read_max_retries if row.read_max_retries is not None else settings.AGENT_READ_MAX_RETRIES,
        "kb_search_strategy": row.kb_search_strategy or settings.KB_SEARCH_STRATEGY,
        "recursion_limit": row.recursion_limit if row.recursion_limit is not None
        else max(settings.AGENT_RECURSION_LIMIT, 4 * budget + 16),
    }


def assemble_agent(db, user, row, *, delegated=False, implicit_default=False):
    if row.id in AUTHORING_AGENTS:
        return {
            "id": row.id, "name": row.name, "revision": row.revision, "profile": row.model_profile,
            "prompt": row.system_prompt, "read_only": True, "delegated": delegated,
            "tools": sorted((AUTHORING_CATALOG_TOOL, AUTHORING_DRAFT_TOOLS[row.id])),
            "skills": [], "rule_ids": [], "versions": {}, "candidates": [], "unavailable_tools": {},
            **execution_limits(row, delegated),
        }
    rows = _capabilities(db, row.capability_ids)
    enabled = [rows[key] for key in row.capability_ids if key in rows and rows[key].enabled]
    tools = set(tool_ids()) if implicit_default else {
        item.id for item in enabled if item.kind == "tool"
    }
    skills = [item for item in enabled if item.kind == "skill"]
    declared_by_skill = {key for item in skills for key in item.config.get("tool_ids", [])}
    referenced = _capabilities(db, declared_by_skill)
    for skill in skills:
        tools.update(key for key in skill.config.get("tool_ids", [])
                     if key in referenced and referenced[key].enabled)
    knowledge = [item for item in enabled if item.kind == "knowledge"]
    all_rules = any(item.config.get("all_applicable") for item in knowledge)
    rule_ids = None if all_rules or implicit_default else sorted({
        key for item in knowledge for key in item.config.get("rule_ids", [])
    })
    read_only = row.read_only or delegated
    if read_only:
        tools.difference_update(MUTATION_TOOLS)
    if delegated:
        tools.difference_update(MEMORY_TOOLS)
    if not delegated:
        candidates = []
        for target in db.scalars(select(AgentDefinition).where(AgentDefinition.id.in_(row.delegate_ids))):
            if target.enabled and _can_use_agent(target, user):
                candidates.append(AgentChoice.model_validate(target).model_dump())
    else:
        candidates = []
    if rule_ids == []:
        tools.difference_update(RULE_TOOLS)
    if not {"query_invoices", "get_tax_rules"}.issubset(tools):
        tools.discard(GAP_WORKFLOW_TOOL)
    tools.intersection_update(tool_ids())
    versions = {item.id: item.revision for item in enabled}
    versions.update({key: item.revision for key, item in referenced.items() if key in tools})
    declared_tools = declared_by_skill | {item.id for item in rows.values() if item.kind == "tool"}
    return {
        "id": row.id, "name": row.name, "revision": row.revision, "profile": row.model_profile,
        "prompt": row.system_prompt, "read_only": read_only, "delegated": delegated,
        "tools": sorted(tools), "skills": [
            {"id": item.id, "name": item.name, "instructions": item.config["instructions"]} for item in skills
        ],
        "rule_ids": rule_ids, "versions": versions, "candidates": candidates,
        **execution_limits(row, delegated),
        "unavailable_tools": {
            key: _tool_unavailability(key, rows.get(key) or referenced.get(key), read_only, delegated, rule_ids)
            for key in sorted(declared_tools - tools)
        },
    }


def _tool_unavailability(key, item, read_only, delegated, rule_ids):
    if key not in TOOL_SPECS or item is None or TOOL_SPECS[key].reserved:
        return "工具未注册"
    if not item.enabled:
        return "工具已停用"
    if read_only and key in MUTATION_TOOLS:
        return "当前执行方式只读"
    if delegated and key in MEMORY_TOOLS:
        return "子任务只使用本次交接资料"
    if rule_ids == [] and key in RULE_TOOLS:
        return "缺少已启用的知识范围"
    if key == GAP_WORKFLOW_TOOL:
        return "需要查询发票及读取适用规则"
    return "当前 Agent 未装配此工具"


def list_mentions(db, user, agent_id):
    profile = runtime_agent(db, user, agent_id)
    return {
        "skills": profile["skills"],
        "members": [
            {**member, "skills": runtime_agent(db, user, member["id"], delegated=True)["skills"]}
            for member in profile["candidates"]
        ],
    }


def select_skills(profile, skill_ids):
    available = {item["id"]: item for item in profile["skills"]}
    if set(skill_ids) - available.keys():
        raise BusinessException(message="所选 Skill 已停用或未绑定到实际执行的 Agent", code=403)
    return [available[key] for key in dict.fromkeys(skill_ids)]


def verify_runtime(db, user, snapshot, tool_name=None):
    """运行沿用开始时的配置，执行前复核当前仍批准该范围。"""
    current = runtime_agent(db, user, snapshot["id"], delegated=snapshot["delegated"])
    if tool_name and (tool_name not in snapshot["tools"] or tool_name not in current["tools"]):
        reason = current["unavailable_tools"].get(tool_name)
        if reason:
            raise BusinessException(message=reason, code=403)
        raise BusinessException(message="该 Agent 无权调用此工具", code=403)
    previous_rules, current_rules = snapshot["rule_ids"], current["rule_ids"]
    rules_narrowed = current_rules is not None and (previous_rules is None or not set(previous_rules).issubset(current_rules))
    tool_contract_changed = any(current["versions"].get(key) != snapshot["versions"].get(key) for key in snapshot["tools"])
    if (
        current["read_only"] and not snapshot["read_only"]
        or not set(snapshot["tools"]).issubset(current["tools"])
        or not snapshot["versions"].keys() <= current["versions"].keys()
        or rules_narrowed
        or tool_contract_changed
    ):
        raise BusinessException(message="Agent 的可用能力或授权范围已变更，请重新发起任务", code=409)
    approved_members = {item["id"] for item in current["candidates"]}
    return {**snapshot, "candidates": [item for item in snapshot["candidates"] if item["id"] in approved_members]}


def get_agent_definition(db, agent_id, *, lock=False):
    row = db.get(AgentDefinition, agent_id, with_for_update=lock, populate_existing=lock)
    if row is None:
        raise BusinessException(message="Agent 不存在", code=404)
    return row


def list_agent_revisions(db, agent_id):
    get_agent_definition(db, agent_id)
    return db.scalars(select(AgentDefinitionRevision).where(AgentDefinitionRevision.agent_id == agent_id)
                      .order_by(AgentDefinitionRevision.revision.desc())).all()


def validate_agent_config(db, data: AgentRequest, agent_id=None):
    if data.model_profile not in model_profiles():
        raise BusinessException(message="模型档位未配置", code=422)
    if agent_id in AUTHORING_AGENTS and (data.capability_ids or data.delegate_ids or not data.read_only):
        raise BusinessException(message="创建助手使用固定的只读草稿工具，不能绑定业务能力或分派成员", code=422)
    if set(data.capability_ids) - _capabilities(db, data.capability_ids).keys():
        raise BusinessException(message="包含不存在的能力", code=422)
    members = set(db.scalars(select(AgentDefinition.id).where(AgentDefinition.id.in_(data.delegate_ids))))
    if set(data.delegate_ids) != members or agent_id in members:
        raise BusinessException(message="分派目标不存在或指向本 Agent", code=422)


def _attach_to_default(db, item_id, *, member):
    root = get_agent_definition(db, DEFAULT_AGENT_ID, lock=True)
    field = "delegate_ids" if member else "capability_ids"
    ids = getattr(root, field)
    limit = MAX_AGENT_MEMBERS if member else MAX_AGENT_CAPABILITIES
    if len(ids) >= limit:
        raise BusinessException(message="财税助手的绑定数量已达上限，可取消关联后单独保存", code=422)
    setattr(root, field, [*ids, item_id])
    root.revision += 1
    _record_agent_revision(db, root)


def save_agent(db, data, agent_id=None, *, attach_to_default=False):
    row = get_agent_definition(db, agent_id, lock=True) if agent_id else None
    if row and row.revision != data.revision:
        raise BusinessException(message="Agent 已更新，请刷新后再保存", code=409)
    validate_agent_config(db, data, agent_id)
    if row is None:
        row = AgentDefinition(id=uuid4().hex)
        db.add(row)
    else:
        row.revision += 1
    tunables = {"temperature", "max_tool_calls", "recursion_limit", "read_max_retries", "kb_search_strategy"}
    preserve = tunables - data.model_fields_set if agent_id else set()
    for key, value in data.model_dump(exclude={"revision", *preserve}).items():
        setattr(row, key, list(dict.fromkeys(value)) if isinstance(value, list) else value)
    db.flush()
    _record_agent_revision(db, row)
    if attach_to_default:
        _attach_to_default(db, row.id, member=True)
    db.commit()
    return AgentDetail.model_validate(row)


def change_agent_status(db, agent_id, data):
    row = get_agent_definition(db, agent_id, lock=True)
    if row.revision != data.revision:
        raise BusinessException(message="Agent 已更新，请刷新后再操作", code=409)
    if row.enabled != data.enabled:
        row.enabled = data.enabled
        row.revision += 1
        _record_agent_revision(db, row)
    db.commit()
    return AgentDetail.model_validate(row)


def save_capability(db, data, capability_id=None, *, attach_to_default=False):
    if attach_to_default and data.kind != "skill":
        raise BusinessException(message="只能通过此入口关联 Skill", code=422)
    row = db.get(AgentCapability, capability_id, with_for_update=True) if capability_id else None
    if capability_id and row is None:
        raise BusinessException(message="能力不存在", code=404)
    if row and row.revision != data.revision:
        raise BusinessException(message="能力已更新，请刷新后再保存", code=409)
    if row and (row.kind != data.kind or row.id == DEFAULT_KNOWLEDGE):
        raise BusinessException(message="该能力只支持更改启停状态", code=422)
    if set(data.tool_ids) - set(tool_ids()):
        raise BusinessException(message="Skill 包含未注册的工具", code=422)
    if data.kind == "knowledge":
        from app.services.kb_service import load_rules

        known = {item["metadata"]["rule_id"] for item in load_rules()}
        if set(data.rule_ids) - known:
            raise BusinessException(message="知识能力包含不存在的规则编号", code=422)
    if row is None:
        row = AgentCapability(id=f"{data.kind}:{uuid4().hex}", kind=data.kind)
        db.add(row)
    else:
        row.revision += 1
    row.name, row.enabled = data.name, data.enabled
    row.config = data.model_dump(exclude={"kind", "name", "enabled", "revision"})
    db.flush()
    _record_revision(db, row)
    if attach_to_default:
        _attach_to_default(db, row.id, member=False)
    db.commit()
    return row


def change_capability_status(db, capability_id, data):
    row = db.get(AgentCapability, capability_id, with_for_update=True)
    if row is None:
        raise BusinessException(message="能力不存在", code=404)
    if row.revision != data.revision:
        raise BusinessException(message="能力已更新，请刷新后再操作", code=409)
    if row.enabled != data.enabled:
        row.enabled = data.enabled
        row.revision += 1
        _record_revision(db, row)
    db.commit()
    return row
