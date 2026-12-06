"""Agent 工具的标签与类别集中登记，避免工具名散落在各服务里各写一遍。"""

from dataclasses import dataclass

from app.common.constants import BusinessPermission as Permission


@dataclass(frozen=True)
class ToolSpec:
    """一个工具的展示名和所属类别；类别决定它在哪些流程里被特殊处理。"""

    label: str
    data: bool = False
    memory: bool = False
    month_scoped: bool = False
    mutation: bool = False
    rule: bool = False
    hybrid_only: bool = False
    invoice_query: bool = False
    write_confirm: bool = False
    reserved: bool = False
    parameters: tuple[str, ...] = ()
    returns: str = ""
    permissions: tuple[Permission, ...] = ()
    permission_scope: str = ""
    group: str = "通用"


GAP_WORKFLOW_TOOL = "check_invoice_gaps"
INVOICE_ISSUES_TOOL = "register_monthly_invoice_issues"
DELEGATE_AGENT_TOOL = "delegate_agent"
READ_AGENT_ARTIFACT_TOOL = "read_agent_artifact"
AGENT_COORDINATION_TOOLS = frozenset((DELEGATE_AGENT_TOOL, READ_AGENT_ARTIFACT_TOOL))
SKILL_AUTHOR_ID = "A090"
AGENT_AUTHOR_ID = "A091"
AUTHORING_CATALOG_TOOL = "read_authoring_catalog"
SKILL_DRAFT_TOOL = "prepare_skill_draft"
AGENT_DRAFT_TOOL = "prepare_agent_draft"
AUTHORING_DRAFT_TOOLS = {SKILL_AUTHOR_ID: SKILL_DRAFT_TOOL, AGENT_AUTHOR_ID: AGENT_DRAFT_TOOL}
AUTHORING_TOOLS = frozenset((AUTHORING_CATALOG_TOOL, *AUTHORING_DRAFT_TOOLS.values()))
CHAT_FILE_TOOLS = frozenset(("read_chat_file", "total_chat_file_rows"))

TOOL_SPECS: dict[str, ToolSpec] = {
    DELEGATE_AGENT_TOOL: ToolSpec(label="分派子 Agent", group="Agent 协作"),
    READ_AGENT_ARTIFACT_TOOL: ToolSpec(label="读取交接产物", group="Agent 协作"),
    AUTHORING_CATALOG_TOOL: ToolSpec(label="读取可用配置目录", group="Agent 与能力管理",
                                    returns="供草拟配置的已启用工具、能力及模型档位", permission_scope="管理 Agent 和能力"),
    SKILL_DRAFT_TOOL: ToolSpec(label="生成 Skill 草稿", group="Agent 与能力管理", parameters=("draft", "revise"),
                              returns="校验后的 Skill 草稿", permission_scope="管理 Agent 和能力"),
    AGENT_DRAFT_TOOL: ToolSpec(label="生成 Agent 草稿", group="Agent 与能力管理", parameters=("draft", "revise"),
                              returns="校验后的 Agent 草稿", permission_scope="管理 Agent 和能力"),
    "list_companies": ToolSpec(label="查询可访问企业", group="企业资料", returns="可访问企业的编号与名称"),
    "read_context_source": ToolSpec(label="回查会话原文与工具结果", group="会话与记忆", memory=True,
                                    parameters=("session_id", "message_id", "query", "run_id", "tool_call_id", "historical", "offset", "limit"),
                                    returns="会话的可定位片段及下一页位置", permission_scope="当前用户拥有会话和资料仍可访问"),
    "search_history": ToolSpec(label="查找历史会话线索", group="会话与记忆", memory=True, parameters=("query", "company_id", "month", "page"),
                               returns="原话和成功工具的引用", permission_scope="本人会话及当前资料访问权限"),
    "find_profile": ToolSpec(label="读取个人记忆", group="会话与记忆", memory=True,
                              parameters=("name", "kind", "company_id", "activity", "include_disabled", "page"),
                              returns="适用的已确认档案、版本和作用域", permission_scope="本人档案且关联资料仍可访问"),
    "remember_profile": ToolSpec(label="保存或更正个人记忆", group="会话与记忆", memory=True, mutation=True,
                                 parameters=("item", "memory_id", "expected_version", "source_quote"),
                                 returns="保存后的档案和版本", permission_scope="本人、当前消息确认以及合法的档案范围"),
    "learn_preference": ToolSpec(label="主动保存长期偏好", group="会话与记忆", memory=True, mutation=True,
                                 parameters=("source_quote",), returns="是否保存及已有版本",
                                 permission_scope="当前用户的运行和个人偏好，来源为本轮用户消息"),
    "change_profile_state": ToolSpec(label="变更个人记忆状态", group="会话与记忆", memory=True, mutation=True,
                                     parameters=("memory_id", "status", "expected_version", "source_quote"),
                                     returns="变更后的状态和版本", permission_scope="本人且当前消息明确要求变更"),
    "read_chat_file": ToolSpec(
        label="读取上传资料", group="附件处理",
        parameters=("file_id", "part", "sheet", "cell_range", "page", "block", "index", "column_start",
                    "start", "count", "query", "text_offset", "visual_question", "markdown_offset"),
        returns="可回查原件的 Markdown 分段，或指定位置的原始证据",
        permission_scope="当前用户名下且本轮可引用的对话附件",
    ),
    "total_chat_file_rows": ToolSpec(label="计算文件金额", group="附件处理", parameters=("file_id", "sheet", "amount_column", "start_row", "end_row", "conditions"),
                                    returns="实际选定范围的 Decimal 合计及原始区域", permission_scope="当前用户名下的对话附件"),
    "query_invoices": ToolSpec(
        label="查询发票", group="发票", data=True, month_scoped=True, invoice_query=True,
        parameters=("company_id", "month", "page", "page_size", "purpose_status", "remark_status",
                    "field_match", "min_amount", "max_amount", "all_months", "invoice_nos", "gap_check"),
        returns="当前发票分页及总数", permissions=(Permission.INVOICE_READ,),
    ),
    GAP_WORKFLOW_TOOL: ToolSpec(
        label="检查发票必填缺项", group="发票", hybrid_only=True,
        parameters=("company_id", "month", "invoice_nos", "fields", "record_task"),
        returns="字段缺项与适用规则，可在授权后关联待办",
        permissions=(Permission.INVOICE_READ, Permission.RULES_READ),
        permission_scope="登记待办还需绑定相应写入工具并通过业务授权",
    ),
    "list_invoice_periods": ToolSpec(
        label="查询已有企业月份", group="发票", parameters=("company_id",), returns="有发票的企业、月份及记录数",
        permissions=(Permission.INVOICE_READ,),
    ),
    "get_invoice_detail": ToolSpec(
        label="读取发票详情", group="发票", data=True, invoice_query=True, parameters=("company_id", "invoice_no", "gap_check"),
        returns="指定企业的当前发票详情", permissions=(Permission.INVOICE_READ,),
    ),
    "query_bank_transactions": ToolSpec(
        label="查询银行流水", group="银行流水", data=True, month_scoped=True, parameters=("company_id", "month", "page", "page_size", "direction"),
        returns="银行流水分页及总数", permissions=(Permission.BANK_READ,),
    ),
    "get_bank_detail": ToolSpec(
        label="读取银行记录", group="银行流水", data=True, parameters=("company_id", "transaction_no"),
        returns="指定企业的流水详情", permissions=(Permission.BANK_READ,),
    ),
    "query_amount_summary": ToolSpec(
        label="汇总金额", group="金额汇总", data=True, month_scoped=True, parameters=("company_id", "month", "all_months"),
        returns="按各自授权范围汇总的发票总额、银行收入和银行支出",
        permissions=(Permission.INVOICE_READ, Permission.BANK_READ), permission_scope="逐项按对应资料的可读权限计算",
    ),
    "get_tax_rules": ToolSpec(
        label="读取适用规则", group="规则知识库", rule=True, hybrid_only=True, parameters=("company_id", "month"),
        returns="规则正文、来源和版本", permissions=(Permission.RULES_READ,),
    ),
    "search_tax_docs": ToolSpec(
        label="检索规则知识库", group="规则知识库", rule=True, parameters=("query", "company_id", "month"),
        returns="符合适用范围的匹配规则全文及来源", permissions=(Permission.RULES_READ,),
    ),
    "save_invoice": ToolSpec(
        label="保存并核验发票", group="发票", mutation=True, write_confirm=True, parameters=("company_id", "invoice_no", "changes"),
        returns="保存后的发票和对应待办状态", permissions=(Permission.INVOICE_READ, Permission.INVOICE_EDIT),
        permission_scope="需要当前消息确认企业、发票、字段及修改内容",
    ),
    "list_monthly_close_tasks": ToolSpec(
        label="查询发票待办", group="待办事项", parameters=("company_id", "month"),
        returns="指定企业和期间时返回本期发票待办，其他范围显示有未完成发票事项的任务",
        permission_scope="发票读取权限，且有待办查看或发票缺项跟进权限",
    ),
    INVOICE_ISSUES_TOOL: ToolSpec(
        label="登记发票缺项待办", group="待办事项", mutation=True, write_confirm=True,
        parameters=("company_id", "month", "invoices", "reopen_cancelled"),
        returns="回读核验后的统一待办，按发票和字段登记",
        permissions=(Permission.INVOICE_READ,),
        permission_scope="月结执行或发票缺项跟进权限",
    ),
    "cancel_monthly_close_issue": ToolSpec(
        label="取消指定发票待办", group="待办事项", mutation=True, write_confirm=True,
        parameters=("company_id", "month", "task_id", "issue_id", "reason"),
        returns="取消后的任务，其他事项保留",
        permission_scope="本人待办与发票读取权限，且有取消事项或发票缺项跟进权限",
    ),
}


def _names(flag: str) -> frozenset[str]:
    return frozenset(name for name, spec in TOOL_SPECS.items() if not spec.reserved and getattr(spec, flag))


TOOL_LABELS = {name: spec.label for name, spec in TOOL_SPECS.items() if not spec.reserved}
DATA_TOOLS = _names("data")
MEMORY_TOOLS = _names("memory")
MONTH_SCOPED_TOOLS = _names("month_scoped")
MUTATION_TOOLS = _names("mutation")
RULE_TOOLS = _names("rule")
HYBRID_ONLY_TOOLS = _names("hybrid_only")
INVOICE_QUERY_TOOLS = _names("invoice_query")
WRITE_CONFIRM_TOOLS = _names("write_confirm")
READ_RETRY_TOOLS = TOOL_LABELS.keys() - MUTATION_TOOLS - {GAP_WORKFLOW_TOOL, DELEGATE_AGENT_TOOL, *AUTHORING_DRAFT_TOOLS.values()}
