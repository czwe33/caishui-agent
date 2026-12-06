import json
from uuid import NAMESPACE_URL, uuid5

from langchain_core.messages import HumanMessage
from pydantic import ValidationError

from app.common.exceptions import BusinessException
from app.models.agent_artifact import AgentArtifact
from app.models.agent_run import AgentRun
from app.schemas.agent_definition import DelegationResult, DelegateRequest
from app.services import agent_authoring_service, agent_definition_service, agent_store_service, chat_file_service, user_service
from app.services.agent_tool_meta import AUTHORING_DRAFT_TOOLS
from app.services.permission_service import require_company_access


def current_agent(db, user_id, context, tool_name=None):
    user = user_service.get_current_user(db, user_id)
    snapshot = context.get("agent")
    if snapshot is None:
        raise BusinessException(message="本轮未配置 Agent 调度", code=409)
    return user, agent_definition_service.verify_runtime(db, user, snapshot, tool_name)


def prepare_delegation(db, user_id, context, call, parent_run_id):
    """仅传递本轮任务、授权范围和明确引用的附件。"""
    user, root = current_agent(db, user_id, context)
    data = DelegateRequest.model_validate(call["args"])
    candidate_ids = {item["id"] for item in root["candidates"]}
    selected = context.get("target_agent_id")
    if data.agent_id not in candidate_ids or (selected and selected != data.agent_id):
        raise BusinessException(message="本轮无权分派给该 Agent", code=403)
    root_company = context.get("company_id") or (context.get("task_reference") or {}).get("company_id")
    if root_company and data.company_id not in (None, root_company):
        raise BusinessException(message="子任务企业超出本轮范围", code=403)
    if context.get("scope_month") and data.month not in (None, context["scope_month"]):
        raise BusinessException(message="子任务日期超出本轮范围", code=403)
    company_id = data.company_id or root_company
    month = data.month or context.get("scope_month")
    upstream = []
    access = {}
    for artifact_id in dict.fromkeys(data.upstream_artifact_ids):
        item, source = read_artifact(db, user_id, context, artifact_id)
        source_company, source_month = source.request.get("company_id"), source.request.get("month")
        if (company_id and source_company and company_id != source_company) or (month and source_month and month != source_month):
            raise BusinessException(message="上游产物超出子任务的企业或日期范围", code=403)
        company_id = company_id or source_company
        month = month or source_month
        agent_store_service.merge_access(access, source.memories.get("_access", {}))
        upstream.append({"artifact_id": item.id, "findings": item.content["findings"][:50]})
    if company_id:
        if set(access) - {company_id}:
            raise BusinessException(message="上游产物包含子任务范围外的企业资料", code=403)
        require_company_access(db, user, company_id)
        access.setdefault(company_id, [])
    file_ids = list(dict.fromkeys(map(str, data.file_ids)))
    if set(file_ids) - set(context.get("file_ids", [])):
        raise BusinessException(message="子任务附件未在当前会话引用", code=403)
    attachments = chat_file_service.accessible_files(db, user, file_ids)
    child = agent_definition_service.runtime_agent(db, user, data.agent_id, delegated=True)
    skill_versions = context.get("skill_versions", {}) if selected else {}
    agent_definition_service.select_skills(child, skill_versions)
    if any(child["versions"][key] != version for key, version in skill_versions.items()):
        raise BusinessException(message="所选 Skill 已更新，请重新发起本轮任务", code=409)
    child_id = str(uuid5(NAMESPACE_URL, f"{parent_run_id}:{call['id']}"))
    revision = context["scope_revision"]
    child_context = {
        "delegated": True, "agent": child, "company_id": company_id,
        "scope_month": month,
        "skill_versions": skill_versions,
        "input_context": {
            "company_id": company_id, "month": month,
            "attachments": attachments, "today": context["input_context"].get("today"),
            "upstream_artifacts": upstream,
        },
        "access": access, "company_ids": sorted(access),
        "run_id": child_id, "session_id": context["session_id"], "file_ids": file_ids,
        "kb_revision": context.get("kb_revision"), "history": [], "read_only_resume": True,
        "scope_revision": revision,
    }
    inputs = HumanMessage(content=data.goal)
    return child_context, inputs


def extract_artifact(trace):
    """从子运行实际输出校验交接结构，证据编号必须对应成功工具。"""
    draft, tool_call_id = agent_authoring_service.find_draft(trace.get("agent_id"), trace["tools"])
    if draft:
        kind = "Skill" if draft.kind == "skill" else "子 Agent"
        summary = f"已生成{kind}草稿《{draft.configuration.name}》，可在对话中打开并审核保存。"
        return DelegationResult(status="completed", summary=summary, findings=[{
            "description": summary, "evidence_ids": [tool_call_id],
        }]), [{"run_id": trace["run_id"], "tool_call_id": tool_call_id, "tool": AUTHORING_DRAFT_TOOLS[trace["agent_id"]]}]
    output = next((call["output"]["content"] for call in reversed(trace["model_calls"])
                   if call["kind"] == "agent" and call.get("output")), "")
    content = str(output).strip()
    if content.startswith("```") and content.endswith("```"):
        content = content.partition("\n")[2][:-3].strip()
    try:
        result = DelegationResult.model_validate_json(content)
    except ValidationError:
        return DelegationResult(status="partial", summary="子 Agent 没有提交有效的结构化交接结果"), []
    evidence = {}
    for call in trace["tools"]:
        if not (call.get("result") or {}).get("ok"):
            continue
        data = call["result"].get("data")
        data = data if isinstance(data, dict) else {}
        evidence[call["id"]] = {
            "run_id": trace["run_id"], "tool_call_id": call["id"], "tool": call["name"],
            "location": {key: value for key, value in call["args"].items() if key in
                         ("file_id", "part", "sheet", "cell_range", "page", "block", "index", "column_start",
                          "start", "text_offset", "markdown_offset", "start_row", "end_row", "company_id", "month")},
            "content_hash": data.get("content_hash"),
        }
    findings = [item for item in result.findings if item.evidence_ids and all(key in evidence for key in item.evidence_ids)]
    if result.status == "completed" and not findings:
        result = result.model_copy(update={"status": "partial", "findings": [],
                                           "summary": "子 Agent 未提交可核对的发现，请查看子运行轨迹。"})
    elif len(findings) != len(result.findings):
        result = result.model_copy(update={"status": "partial", "findings": findings,
                                           "summary": "部分发现缺少可核对的工具证据，请查阅已验证的条目。"})
    return result, list(evidence.values())


def read_artifact(db, user_id, context, artifact_id, checked=None):
    user, root = current_agent(db, user_id, context)
    item = db.get(AgentArtifact, str(artifact_id))
    if item is None or item.parent_run_id != context["run_id"]:
        raise BusinessException(message="交接产物不属于当前运行", code=404)
    if item.scope_revision != context["scope_revision"]:
        raise BusinessException(message="任务范围已更新，请重新分派核对", code=409)
    record = agent_store_service.get_run(db, user_id, item.child_run_id, user)
    if record.agent_id not in {member["id"] for member in root["candidates"]}:
        raise BusinessException(message="产生该结果的 Agent 不再可用", code=403)
    if record.memories.get("_kb_revision") != context.get("kb_revision"):
        raise BusinessException(message="业务规则已更新，请重新核对", code=409)
    child = agent_definition_service.runtime_agent(db, user, record.agent_id, delegated=True)
    previous = record.memories.get("_agent", {})
    if child["revision"] != previous.get("revision") or child["versions"] != previous.get("versions"):
        raise BusinessException(message="产物来源的 Agent 或能力已更新，请重新核对", code=409)
    chat_file_service.accessible_files(db, user, record.request.get("file_ids", []))
    checked = set() if checked is None else checked
    checked.add(item.id)
    for upstream_id in record.request.get("upstream_artifact_ids", []):
        if str(upstream_id) not in checked:
            read_artifact(db, user_id, context, upstream_id, checked)
    return item, record


def artifact_receipt(item, record):
    draft, _ = agent_authoring_service.find_draft(record.agent_id, record.tools)
    return {"status": item.content["status"], "summary": item.summary,
            "artifact_id": item.id, "child_run_id": str(record.run_id),
            "missing_inputs": item.content["missing_inputs"],
            **({"draft_kind": draft.kind, "draft_name": draft.configuration.name} if draft else {})}
