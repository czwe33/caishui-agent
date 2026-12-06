"""沿用 build_tools(user_id) 的闭包工具写法，身份不暴露给模型参数。"""

from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID
from langchain_core.tools import InjectedToolCallId, tool
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, TimeoutError as SQLAlchemyTimeout

from app.common.constants import (
    BusinessPermission as Permission,
    FIELD_MATCH_ALL,
    FIELD_MATCH_ANY,
    FILL_STATUS_ALL,
    FILL_STATUS_EMPTY,
    FILL_STATUS_FILLED,
    GAP_CHECK_AUTO,
)
from app.common.exceptions import BusinessException
from app.database import SessionLocal
from app.schemas.agent_definition import AgentDraftRequest, SkillDraftRequest
from app.schemas.agent_memory import (
    AgentMemorySave, AgentMemoryStateChange, HistoryRecallQuery, LearnPreference, MemoryActivity, MemoryItem, MemoryKind,
    MemoryQuery, MemoryStatus,
)
from app.schemas.ai import (
    AgentInvoiceDetailRequest,
    AgentInvoiceQuery,
    AgentMonthScope,
    BankKeyRequest,
    ContextSourceQuery,
    GapCheckMode,
    InvoiceSaveRequest,
    RuleSearchRequest,
    NoArgsRequest,
    ToolResponse,
)
from app.schemas.bank_transaction import BankTransactionQuery
from app.schemas.chat_file import FileColumnFilter, FileReadRequest, FileTotalRequest
from app.schemas.monthly_close import CloseTaskIssueCancelRequest, CloseTaskListQuery, InvoiceIssueItem, InvoiceIssuesRequest
from app.schemas.invoice import InvoiceScopeQuery, InvoiceUpdateRequest
from app.schemas.query import CompanyMonthQuery
from app.services import (
    agent_authoring_service,
    agent_memory_service,
    agent_store_service,
    bank_transaction_service,
    chat_file_service,
    company_service,
    invoice_service,
    kb_service,
    monthly_close_service,
    summary_service,
    user_service,
)
from app.services.agent_tool_meta import AUTHORING_DRAFT_TOOLS
from app.services.permission_service import (
    company_permissions,
    get_business_company_ids,
    has_business_permission,
    require_business_permission,
    require_company_access,
)
from app.utils.query import get_month_range


def _transient_database_failure(exc):
    if isinstance(exc, (TimeoutError, SQLAlchemyTimeout)):
        return True
    return isinstance(exc, DBAPIError) and (
        exc.connection_invalidated or getattr(exc.orig, "args", (None,))[:1] in (
            (1205,), (1213,), (2002,), (2003,), (2006,), (2013,),
        )
    )


def build_tools(user_id: str, context: dict | None = None, session_factory=None):
    context = context if context is not None else {}
    factory = session_factory or SessionLocal
    write_attempts = set()

    def record_access(company_id, permissions):
        agent_store_service.merge_access(context.setdefault("access", {}), {company_id: permissions})
        used = context.setdefault("company_ids", [])
        if company_id not in used:
            used.append(company_id)

    def record_source_access(access):
        for company_id, permissions in access.items():
            record_access(company_id, permissions)

    def execute(
        operation,
        company_id=None,
        read_permissions=(),
        task_result=False,
    ):
        try:
            with factory() as db:
                current_user = user_service.get_current_user(db, user_id)
                if context.get("run_id"):
                    agent_store_service.require_active_run(db, user_id, context["run_id"])
                if company_id is not None:
                    selected = context.get("company_id")
                    if selected and selected != company_id:
                        # 范围冲突不是权限问题，避免被当成 403 拒绝写进最终答复的权限说明。
                        raise BusinessException(
                            message="工具企业与当前选定企业不一致，请先明确或切换企业",
                            code=409,
                        )
                    if not read_permissions and not task_result:
                        require_company_access(db, current_user, company_id)
                        record_access(company_id, ())
                scopes = {}
                if read_permissions:
                    for permission in read_permissions:
                        ids = [company_id] if company_id else get_business_company_ids(db, current_user, permission)
                        for scoped_id in ids:
                            if has_business_permission(current_user, scoped_id, permission):
                                scopes.setdefault(scoped_id, []).append(permission)
                for scoped_id, permissions in scopes.items():
                    record_access(scoped_id, permissions)
                task_actor = user_service.get_user_info(current_user) if task_result else None
                result = operation(db, current_user)
                scope_month = context.get("scope_month") if context.get("delegated") else None
                if scope_month:
                    date_value = getattr(result, "invoice_date", None) or getattr(result, "transaction_date", None)
                    if date_value and str(date_value)[:7] != scope_month:
                        raise BusinessException(message="记录日期超出子任务范围", code=403)
                if task_result:
                    for task in result if isinstance(result, list) else [result]:
                        record_access(task.company_id, monthly_close_service.get_task_access(task_actor, task))
                return ToolResponse(
                    ok=True, code=200, message="执行成功", data=result
                ).model_dump_json()
        except BusinessException as exc:
            return ToolResponse(
                ok=False, code=exc.code, message=exc.message
            ).model_dump_json()
        except ValidationError:
            return ToolResponse(
                ok=False, code=422, message="工具参数不符合数据契约"
            ).model_dump_json()
        except Exception as exc:
            # 不向模型泄漏数据库连接、SQL 参数、密钥或内部异常文本。
            if _transient_database_failure(exc):
                return ToolResponse(ok=False, code=504, message="工具连接超时或暂时中断，请核实实际结果").model_dump_json()
            return ToolResponse(
                ok=False,
                code=500,
                message="工具执行失败，未能确认结果；请查询核实，不要自动重试写入",
            ).model_dump_json()

    @tool(args_schema=NoArgsRequest)
    def list_companies() -> str:
        """查询可访问企业的编号与名称。"""
        def operation(db, user):
            companies = company_service.get_agent_companies(db, user)
            if context.get("delegated") and context.get("company_id"):
                companies = [item for item in companies if item.id == context["company_id"]]
            permissions = context.setdefault("input_context", {}).setdefault("permissions", {})
            for company in companies:
                record_access(company.id, ())
                permissions[company.id] = sorted(company_permissions(user, company.id))
            return companies

        return execute(operation)

    @tool(args_schema=ContextSourceQuery)
    def read_context_source(message_id: UUID | None = None, query: str | None = None,
                            run_id: UUID | None = None, tool_call_id: str | None = None,
                            offset: int = 0, limit: int = 1200, session_id: UUID | None = None,
                            historical: bool = False) -> str:
        """回查原消息或工具结果。用 query 按关键词查用户原话，用 message_id 读取用户消息、补充或助手答复。回查其他会话时另传 session_id。解释当时的判断时才传 historical=true。"""
        data = ContextSourceQuery(message_id=message_id, query=query, run_id=run_id, tool_call_id=tool_call_id,
                                  offset=offset, limit=limit, session_id=session_id, historical=historical)
        source_session = str(session_id) if session_id else context.get("session_id")

        def operation(db, user):
            result = agent_store_service.read_context_source(db, user, source_session, data, context.get("kb_revision"))
            if session_id and str(session_id) != context.get("session_id"):
                record_source_access(agent_store_service.conversation_access(db, user, source_session))
            return result

        return execute(operation)

    @tool(args_schema=HistoryRecallQuery)
    def search_history(query: str | None = None, company_id: str | None = None,
                       month: str | None = None, page: int = 1) -> str:
        """查本人其他会话的简短线索。按关键词、企业或月份定位，返回用户原话和工具证据的引用。"""
        data = HistoryRecallQuery(query=query, company_id=company_id, month=month, page=page)

        def operation(db, user):
            entries, has_more = agent_store_service.search_history(db, user, data, exclude_session=context.get("session_id"))
            for _, access in entries:
                record_source_access(access)
            return {"list": [item for item, _ in entries], "has_more": has_more}

        return execute(operation)

    @tool(args_schema=MemoryQuery)
    def find_profile(name: str | None = None, kind: MemoryKind | None = None, company_id: str | None = None,
                     activity: MemoryActivity | None = None, include_disabled: bool = False, page: int = 1,
                     page_size: int = 10) -> str:
        """精确读取个人档案。按名字查找约定或收藏。管理停用档案时可传 include_disabled=true。"""
        data = MemoryQuery(name=name, kind=kind, company_id=company_id, activity=activity,
                           include_disabled=include_disabled, page=page, page_size=page_size)

        def operation(db, user):
            rows, total = agent_memory_service.list_memories(db, user, data, for_agent=True)
            result = []
            for row, access, target in rows:
                record_source_access(access)
                if data.name and row.status == "active" and row.item.value.kind == "bookmark" and row.item.value.file_id:
                    allowed = context.setdefault("memory_file_ids", [])
                    file_id = str(row.item.value.file_id)
                    if file_id not in allowed:
                        allowed.append(file_id)
                result.append({**row.model_dump(mode="json", exclude={"source"}), "target": target})
            return {"list": result, "total": total}

        return execute(operation)

    @tool(args_schema=AgentMemorySave)
    def remember_profile(item: MemoryItem, source_quote: str, memory_id: UUID | None = None,
                         expected_version: int | None = None, *, tool_call_id: Annotated[str, InjectedToolCallId]) -> str:
        """根据本轮用户明确的长期约定保存个人记忆。更正时先读取现有档案的编号和版本。"""
        data = AgentMemorySave(item=item, source_quote=source_quote, memory_id=memory_id,
                               expected_version=expected_version, tool_call_id=tool_call_id)

        def operation(db, user):
            run = agent_store_service.require_active_run(db, user.id, context.get("run_id"))
            source = agent_memory_service.conversation_memory_source(run, data.source_quote)
            access, _ = agent_memory_service.memory_target(db, user, item)
            result = agent_memory_service.save_memory(db, user, data, source, f"{run.id}:{tool_call_id}")
            record_source_access(access)
            return result.model_dump(mode="json", include={"id", "status", "version"})

        return execute(operation)

    @tool(args_schema=AgentMemoryStateChange)
    def change_profile_state(memory_id: UUID, status: MemoryStatus, expected_version: int, source_quote: str,
                             *, tool_call_id: Annotated[str, InjectedToolCallId]) -> str:
        """按本轮用户明确要求启用、停用或删除指定个人记忆，提交前读取当前版本。"""
        data = AgentMemoryStateChange(memory_id=memory_id, status=status, expected_version=expected_version,
                                      source_quote=source_quote, tool_call_id=tool_call_id)

        def operation(db, user):
            run = agent_store_service.require_active_run(db, user.id, context.get("run_id"))
            source = agent_memory_service.conversation_memory_source(run, data.source_quote)
            result = agent_memory_service.change_memory_state(db, user, memory_id, data, source, f"{run.id}:{tool_call_id}")
            return result.model_dump(mode="json", include={"id", "status", "version"})

        return execute(operation)

    @tool(args_schema=LearnPreference)
    def learn_preference(source_quote: str, *, tool_call_id: Annotated[str, InjectedToolCallId]) -> str:
        """根据对话语义判断用户表达了可跨会话沿用的通用沟通偏好时，主动提交本轮用户原句。"""
        data = LearnPreference(source_quote=source_quote, tool_call_id=tool_call_id)

        def operation(db, user):
            run = agent_store_service.require_active_run(db, user.id, context.get("run_id"))
            if any(call["name"] == "learn_preference" and call["id"] != tool_call_id and "result" in call for call in run.tools):
                return {"stored": False, "reason": "本轮已提交过主动学习"}
            return agent_memory_service.learn_preference(db, user, run, data.source_quote, f"{run.id}:{tool_call_id}")

        return execute(operation)

    @tool(args_schema=FileReadRequest)
    def read_chat_file(file_id: UUID, sheet: str | None = None, cell_range: str | None = None,
                       start: int = 1, count: int = 3, query: str | None = None, text_offset: int = 0,
                       part: Literal["markdown", "content", "table", "image"] = "markdown", page: int | None = None,
                       block: int | None = None, index: int | None = None, column_start: int = 1,
                       visual_question: str | None = None, markdown_offset: int = 0) -> str:
        """默认按位置读取统一的 Markdown，正文、表格与图片文字由文件解析程序整理，并附源位置。
        Excel 首次省略 sheet 看目录，再按工作表和 cell_range 读取；PDF 指定 page，Word 指定起始块 block 或按 next_start 继续。
        有 next_markdown_offset 时传 markdown_offset 继续同一段；有 next_text_offset 时用 text_offset 读取下一段原件。
        query 只在当前 Markdown 段定位。只有核对具体证据时才用 content、table 或 image 看原始片段。精确金额用原始单元格工具。"""
        data = FileReadRequest(file_id=file_id, sheet=sheet, cell_range=cell_range, start=start, count=count,
                               query=query, text_offset=text_offset, part=part, page=page, block=block,
                               index=index, column_start=column_start, visual_question=visual_question, markdown_offset=markdown_offset)
        allowed = [*context.get("file_ids", []), *context.get("memory_file_ids", [])]
        return execute(lambda db, user: chat_file_service.read_file(db, user, data, allowed))

    @tool(args_schema=FileTotalRequest)
    def total_chat_file_rows(file_id: UUID, sheet: str, amount_column: str, start_row: int, end_row: int,
                             conditions: list[FileColumnFilter] | None = None) -> str:
        """对 Excel 实际工作表、金额列及连续源行作精确汇总，可按列值相等筛选。先读取文件确定列与单位，行号包含两个边界。"""
        data = FileTotalRequest(file_id=file_id, sheet=sheet, amount_column=amount_column, start_row=start_row,
                                end_row=end_row, conditions=conditions or [])
        allowed = [*context.get("file_ids", []), *context.get("memory_file_ids", [])]
        return execute(lambda db, user: chat_file_service.total_file_rows(db, user, data, allowed))

    @tool(args_schema=AgentInvoiceQuery)
    def query_invoices(
        company_id: str | None = None,
        month: str | None = None,
        page: int = 1,
        page_size: int = 20,
        purpose_status: Literal[FILL_STATUS_ALL, FILL_STATUS_EMPTY, FILL_STATUS_FILLED] = FILL_STATUS_ALL,
        remark_status: Literal[FILL_STATUS_ALL, FILL_STATUS_EMPTY, FILL_STATUS_FILLED] = FILL_STATUS_ALL,
        field_match: Literal[FIELD_MATCH_ALL, FIELD_MATCH_ANY] = FIELD_MATCH_ALL,
        min_amount: Decimal | None = None,
        max_amount: Decimal | None = None,
        all_months: bool = False,
        invoice_nos: list[str] | None = None,
        gap_check: GapCheckMode = GAP_CHECK_AUTO,
    ) -> str:
        """查询当前发票；企业省略为可读企业，月份须明确，用户明确全部月份时用all_months=true。支持空白字段、Decimal金额区间和分页。field_match决定两个字段条件同时或任一满足。"""
        company_id = company_id or context.get("company_id")
        return execute(
            lambda db, user: invoice_service.get_invoice_page_list(
                db,
                user,
                company_id,
                month,
                page,
                page_size,
                purpose_status,
                remark_status,
                field_match,
                min_amount,
                max_amount,
                invoice_nos=invoice_nos,
            ),
            company_id,
            read_permissions=(Permission.INVOICE_READ,),
        )

    @tool(args_schema=InvoiceScopeQuery)
    def list_invoice_periods(company_id: str | None = None) -> str:
        """查询真实存在发票的企业、月份及记录数，供用户了解资料范围；省略企业查询全部可访问企业。"""
        company_id = company_id or context.get("company_id")
        def operation(db, user):
            rows = invoice_service.get_invoice_periods(db, user, company_id)
            month = context.get("scope_month") if context.get("delegated") else None
            return [row for row in rows if row.month == month] if month else rows

        return execute(
            operation,
            company_id,
            read_permissions=(Permission.INVOICE_READ,),
        )

    @tool(args_schema=AgentInvoiceDetailRequest)
    def get_invoice_detail(
        company_id: str, invoice_no: str, gap_check: GapCheckMode = GAP_CHECK_AUTO,
    ) -> str:
        """按企业编号和发票编号读取当前发票详情。"""
        return execute(
            lambda db, user: invoice_service.get_invoice(
                db, user, company_id, invoice_no
            ),
            company_id,
            read_permissions=(Permission.INVOICE_READ,),
        )

    @tool(args_schema=BankTransactionQuery)
    def query_bank_transactions(
        company_id: str,
        month: str | None = None,
        page: int = 1,
        page_size: int = 20,
        direction: str | None = None,
    ) -> str:
        """按企业、月份和可选收支方向分页查询银行流水。"""
        return execute(
            lambda db, user: bank_transaction_service.get_bank_transaction_page_list(
                db, user, company_id, month, direction, page, page_size
            ),
            company_id,
            read_permissions=(Permission.BANK_READ,),
        )

    @tool(args_schema=BankKeyRequest)
    def get_bank_detail(company_id: str, transaction_no: str) -> str:
        """按企业编号和流水编号读取银行记录详情。"""
        return execute(
            lambda db, user: bank_transaction_service.get_bank_transaction(
                db, user, company_id, transaction_no
            ),
            company_id,
            read_permissions=(Permission.BANK_READ,),
        )

    @tool(args_schema=AgentMonthScope)
    def query_amount_summary(company_id: str | None = None, month: str | None = None, all_months: bool = False) -> str:
        """返回三项精确合计。月份须明确，用户明确全部月份时用all_months=true；月份不明时先追问。企业省略为可读企业。"""
        company_id = company_id or context.get("company_id")
        return execute(
            lambda db, user: summary_service.get_amount_summary(
                db, user, company_id, month
            ),
            company_id,
            read_permissions=(Permission.INVOICE_READ, Permission.BANK_READ),
        )

    @tool(args_schema=CompanyMonthQuery)
    def get_tax_rules(company_id: str, month: str) -> str:
        """完整读取指定企业、月份的适用规则。检查发票缺项时，先查询当前发票，再调用本工具，最后把规则筛选条件交给 query_invoices。只问规则时可直接调用。"""

        def operation(db, user):
            get_month_range(month)
            allowed = context.get("agent", {}).get("rule_ids")
            if allowed is None:
                return kb_service.get_applicable_rules(db, user, company_id, month)
            return kb_service.get_applicable_rules(db, user, company_id, month, allowed_rule_ids=allowed)

        return execute(operation, company_id, read_permissions=(Permission.RULES_READ,))

    @tool(args_schema=RuleSearchRequest)
    def search_tax_docs(query: str, company_id: str, month: str) -> str:
        """按问题匹配适用规则并返回全文。要读全适用规则时使用 get_tax_rules。"""

        def operation(db, user):
            get_month_range(month)
            agent = context.get("agent", {})
            return kb_service.search_applicable_rules(
                db, user, query, company_id, month, strategy=agent.get("kb_search_strategy"),
                allowed_rule_ids=agent.get("rule_ids"),
            )

        return execute(operation, company_id, read_permissions=(Permission.RULES_READ,))

    @tool(args_schema=InvoiceSaveRequest)
    def save_invoice(
        company_id: str,
        invoice_no: str,
        changes: InvoiceUpdateRequest,
    ) -> str:
        """按用户原文保存并读取核验发票，已登记事项由程序按保存字段推进。changes 仅传本次要求修改的字段，null 表示清空。"""

        def operation(db, user):
            require_business_permission(db, user, company_id, Permission.INVOICE_EDIT)
            key = (company_id, invoice_no)
            if key in write_attempts:
                raise BusinessException(
                    message="本轮已尝试保存此发票，请重新查询核实，不要自动重复写入",
                    code=409,
                )
            write_attempts.add(key)
            run_id = context.get("run_id")
            operation_id = invoice_service.agent_invoice_operation_id(run_id, company_id, invoice_no) if run_id else None
            return invoice_service.update_invoice(db, user, company_id, invoice_no, changes, operation_id=operation_id, run_id=run_id)

        return execute(operation, company_id, read_permissions=(Permission.INVOICE_READ,))

    @tool(args_schema=CloseTaskListQuery)
    def list_monthly_close_tasks(company_id: str | None = None, month: str | None = None) -> str:
        """查询和待办事项页面共用的发票待办。指定企业和期间时返回本期任务及状态，其他范围列出可见的未结事项。"""
        company_id = company_id or context.get("company_id")
        scope = CloseTaskListQuery(company_id=company_id, month=month)
        return execute(lambda db, user: monthly_close_service.list_tasks(db, user, scope), company_id, task_result=True)

    @tool(args_schema=InvoiceIssuesRequest)
    def register_monthly_invoice_issues(
        company_id: str, month: str, invoices: list[InvoiceIssueItem], reopen_cancelled: bool = False,
    ) -> str:
        """按发票号和字段将已核对的缺项登记到本期统一待办。只有用户明确要求重新登记已取消事项时，才传 reopen_cancelled=true。"""
        data = InvoiceIssuesRequest(company_id=company_id, month=month, invoices=invoices, reopen_cancelled=reopen_cancelled)
        return execute(lambda db, user: monthly_close_service.register_invoice_issues(db, user, data),
                       company_id, task_result=True)

    @tool(args_schema=CloseTaskIssueCancelRequest)
    def cancel_monthly_close_issue(company_id: str, month: str, task_id: str, issue_id: str, reason: str) -> str:
        """用户明确要求取消时，按当前任务号和事项编号取消指定未处理事项，并保留原因。"""
        scope = CompanyMonthQuery(company_id=company_id, month=month)
        return execute(lambda db, user: monthly_close_service.cancel_issue(db, user, task_id, issue_id, reason, scope),
                       company_id, task_result=True)

    @tool(args_schema=NoArgsRequest)
    def read_authoring_catalog() -> str:
        """读取真实可引用的工具、能力和模型档位。生成配置前先查询。"""
        return execute(lambda db, user: agent_authoring_service.get_catalog(db, user, author_id))

    @tool
    def prepare_skill_draft(draft: SkillDraftRequest, revise: bool = False) -> str:
        """新建时提供名称、办理指引及所需工具。修订上一份草稿时令 revise=true，只传要改的字段。"""
        return execute(lambda db, user: agent_authoring_service.prepare_skill(db, user, author_id, draft, previous_draft(revise)))

    @tool
    def prepare_agent_draft(draft: AgentDraftRequest, revise: bool = False) -> str:
        """新建时提供名称、职责、系统提示词及适用能力。修订上一份草稿时令 revise=true，只传要改的字段。"""
        return execute(lambda db, user: agent_authoring_service.prepare_agent(db, user, author_id, draft, previous_draft(revise)))

    def previous_draft(revise):
        previous = context.get("prior_draft")
        if revise and not previous:
            raise BusinessException(message="当前会话没有上一份可修订的草稿，请提供完整的新建要求", code=422)
        return previous if revise else None

    author_id = (context.get("agent") or {}).get("id")
    draft_tools = {item.name: item for item in (prepare_skill_draft, prepare_agent_draft)}
    draft_tool = draft_tools.get(AUTHORING_DRAFT_TOOLS.get(author_id))
    author_tools = [read_authoring_catalog, draft_tool] if draft_tool else []
    return [
        list_companies,
        find_profile,
        remember_profile,
        learn_preference,
        change_profile_state,
        search_history,
        read_context_source,
        read_chat_file,
        total_chat_file_rows,
        query_invoices,
        list_invoice_periods,
        get_invoice_detail,
        query_bank_transactions,
        get_bank_detail,
        query_amount_summary,
        get_tax_rules,
        search_tax_docs,
        save_invoice,
        list_monthly_close_tasks,
        register_monthly_invoice_issues,
        cancel_monthly_close_issue,
        *author_tools,
    ]
