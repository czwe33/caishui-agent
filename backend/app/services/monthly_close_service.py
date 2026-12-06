from contextlib import contextmanager

from sqlalchemy.orm import Session

from app.common.constants import (
    BusinessPermission as Permission, CloseStatus, EDITABLE_INVOICE_FIELDS,
    INVOICE_FIELD_LABELS,
)
from app.common.exceptions import BusinessException
from app.models.company import Company
from app.models.invoice import Invoice
from app.models.monthly_close import MonthlyClose
from app.models.user import User
from app.schemas.monthly_close import (
    CloseIssueReference, CloseIssueSnapshot, CloseTaskListQuery, InvoiceIssuesRequest, MonthlyCloseResponse,
    PendingIssueResponse, ReviewIssue,
)
from app.schemas.query import CompanyMonthQuery
from app.services.business_transaction import business_write
from app.services.permission_service import has_business_permission, require_business_permission, require_company_access
from app.services.user_service import get_current_user
from app.utils.query import get_month_range


def _task_read_permissions(user, company_id):
    if has_business_permission(user, company_id, Permission.CLOSE_TASK_READ):
        return (Permission.CLOSE_TASK_READ,)
    if has_business_permission(user, company_id, Permission.INVOICE_FOLLOWUP):
        return (Permission.INVOICE_FOLLOWUP,)
    return ()


def _require_task_permission(db, user, company_id, permission, *, allow_invoice_followup=False):
    permissions = (permission, Permission.INVOICE_FOLLOWUP) if allow_invoice_followup else (permission,)
    require_company_access(db, user, company_id, *permissions, message="没有该企业的对应业务权限")
    return get_current_user(db, user.id)


def _invoice_issue_field(issue):
    return next((field for field in EDITABLE_INVOICE_FIELDS if issue.id == f"invoice:{field}:{issue.invoice_no}"), None)


def _is_invoice_followup(issue):
    return issue.domain == "invoice" and issue.invoice_no and (
        _invoice_issue_field(issue) is not None or issue.id == f"invoice:review:{issue.invoice_no}"
    )


def _can_cancel_invoice_issue(user, company_id):
    return has_business_permission(user, company_id, Permission.INVOICE_READ) and (
        has_business_permission(user, company_id, Permission.CLOSE_TASK_CANCEL)
        or has_business_permission(user, company_id, Permission.INVOICE_FOLLOWUP)
    )


def _task_response(user, row):
    visible = []
    if has_business_permission(user, row.company_id, Permission.INVOICE_READ):
        issues = [ReviewIssue.model_validate(item) for item in row.issues]
        visible = [issue for issue in issues if _is_invoice_followup(issue)]
    return MonthlyCloseResponse(
        id=row.id, company_id=row.company_id, month=row.month, status=row.status,
        issues=visible,
    )


def _preferred_task_order():
    return (MonthlyClose.status == CloseStatus.OPEN).desc(), MonthlyClose.update_time.desc(), MonthlyClose.id


def get_task_access(user, task):
    """记录回执中实际可见的业务域，用于会话与历史轨迹撤权检查。"""
    permissions = set(_task_read_permissions(user, task.company_id))
    if task.issues:
        permissions.add(Permission.INVOICE_READ)
    return permissions


def get_task(db: Session, user: User, scope: CompanyMonthQuery):
    current_user = _require_task_permission(db, user, scope.company_id, Permission.CLOSE_TASK_READ, allow_invoice_followup=True)
    get_month_range(scope.month)
    query = db.query(MonthlyClose).filter_by(
        user_id=user.id, company_id=scope.company_id, month=scope.month,
    ).order_by(*_preferred_task_order())
    for row in query:
        task = _task_response(current_user, row)
        if task.issues:
            return task
    return None


def list_tasks(db: Session, user: User, scope: CloseTaskListQuery) -> list[MonthlyCloseResponse]:
    if scope.company_id and scope.month:
        task = get_task(db, user, CompanyMonthQuery(company_id=scope.company_id, month=scope.month))
        return [task] if task else []
    current_user = get_current_user(db, user.id)
    if scope.company_id:
        _require_task_permission(db, current_user, scope.company_id, Permission.CLOSE_TASK_READ, allow_invoice_followup=True)
        company_ids = [scope.company_id]
    else:
        company_ids = [company_id for company_id in current_user.permissions if _task_read_permissions(current_user, company_id)]
    query = db.query(MonthlyClose).filter(
        MonthlyClose.user_id == user.id, MonthlyClose.company_id.in_(company_ids), MonthlyClose.status == CloseStatus.OPEN,
    )
    if scope.month:
        get_month_range(scope.month)
        query = query.filter(MonthlyClose.month == scope.month)
    tasks = [_task_response(current_user, row) for row in query.order_by(MonthlyClose.update_time.desc(), MonthlyClose.id).all()]
    return [task for task in tasks if any(issue.status == CloseStatus.OPEN for issue in task.issues)]


def _issue_snapshot(task, issue, company_name):
    return CloseIssueSnapshot(
        task_id=task.id, company_id=task.company_id, company_name=company_name, month=task.month, issue=issue,
    )


def list_pending_issues(db: Session, user: User) -> list[CloseIssueSnapshot]:
    tasks = list_tasks(db, user, CloseTaskListQuery())
    if not tasks:
        return []
    company_ids = {task.company_id for task in tasks}
    names = dict(db.query(Company.id, Company.name).filter(Company.id.in_(company_ids)).all())
    return [_issue_snapshot(task, issue, names[task.company_id])
            for task in tasks for issue in task.issues if issue.status == CloseStatus.OPEN]


def list_user_issues(db: Session, user: User) -> list[PendingIssueResponse]:
    current_user = get_current_user(db, user.id)
    companies = [company_id for company_id in current_user.permissions if _task_read_permissions(current_user, company_id)]
    rows = db.query(MonthlyClose, Company.name).join(Company, Company.id == MonthlyClose.company_id).filter(
        MonthlyClose.user_id == current_user.id, MonthlyClose.company_id.in_(companies),
    ).order_by(*_preferred_task_order()).all()
    result = []
    for row, company_name in rows:
        task = _task_response(current_user, row)
        for issue in task.issues:
            snapshot = _issue_snapshot(task, issue, company_name)
            result.append(PendingIssueResponse(
                **snapshot.model_dump(),
                can_cancel=task.status == CloseStatus.OPEN and issue.status == CloseStatus.OPEN
                and _can_cancel_invoice_issue(current_user, task.company_id),
            ))
    return result


def get_issue_reference(db: Session, user: User, data: CloseIssueReference) -> tuple[CloseIssueSnapshot, set[Permission]]:
    row = db.query(MonthlyClose, Company.name).join(Company, Company.id == MonthlyClose.company_id).filter(
        MonthlyClose.id == data.task_id,
    ).one_or_none()
    if row is None:
        raise BusinessException(message="待办任务不存在", code=404)
    record, company_name = row
    if record.user_id != user.id:
        raise BusinessException(message="没有查看该待办任务的权限", code=403)
    current_user = _require_task_permission(db, user, record.company_id, Permission.CLOSE_TASK_READ, allow_invoice_followup=True)
    require_business_permission(db, current_user, record.company_id, Permission.INVOICE_READ)
    task = _task_response(current_user, record)
    issue = next((item for item in task.issues if item.id == data.issue_id), None)
    if issue is None:
        raise BusinessException(message="发票待办事项不存在", code=404)
    return _issue_snapshot(task, issue, company_name), get_task_access(current_user, task.model_copy(update={"issues": [issue]}))


def _open_task(db, user_id, company_id, month):
    return db.query(MonthlyClose).filter_by(
        user_id=user_id, company_id=company_id, month=month, status=CloseStatus.OPEN,
    ).populate_existing().with_for_update().one_or_none()


def _new_task(db, user_id, scope):
    row = MonthlyClose(user_id=user_id, company_id=scope.company_id, month=scope.month, status=CloseStatus.OPEN, issues=[])
    db.add(row)
    return row


def _task_result(db, user, row):
    expected = row.status, row.issues
    db.flush()
    # 继续读取锁定的当前行，避免并发请求回读到加锁前的事务快照。
    db.refresh(row, attribute_names=["status", "issues"], with_for_update=True)
    if (row.status, row.issues) != expected:
        raise BusinessException(message="任务回读不一致，本次修改未提交", code=500)
    return _task_response(user, row)


def lock_invoice_task(db, user, company_id, month):
    return _open_task(db, user.id, company_id, month)


def sync_invoice_issue(task, invoice, fields):
    """已授权的发票保存按回读值推进对应字段的事项。"""
    if task is None or task.month != str(invoice.invoice_date)[:7]:
        return
    issues = [ReviewIssue.model_validate(item) for item in task.issues]
    for issue in issues:
        field = _invoice_issue_field(issue)
        if issue.invoice_no == invoice.invoice_no and field in fields and issue.status != CloseStatus.CANCELLED:
            issue.status = CloseStatus.COMPLETED if (getattr(invoice, field) or "").strip() else CloseStatus.OPEN
    task.issues = [issue.model_dump(mode="json") for issue in issues]


def invoice_followup_issue(invoice_no, field):
    return ReviewIssue(
        id=f"invoice:{field}:{invoice_no}", domain="invoice", invoice_no=invoice_no,
        message=f"发票 {invoice_no} 待补{INVOICE_FIELD_LABELS[field]}",
    )


@contextmanager
def _write_task(db, user, task_id, permission, *, allow_invoice_followup=False, scope=None):
    row = db.get(MonthlyClose, task_id)
    if row is None:
        raise BusinessException(message="任务不存在", code=404)
    if row.user_id != user.id:
        raise BusinessException(message="没有操作该任务的权限", code=403)
    if scope and (row.company_id, row.month) != (scope.company_id, scope.month):
        raise BusinessException(message="任务与指定企业或期间不一致", code=409)
    _require_task_permission(db, user, row.company_id, permission, allow_invoice_followup=allow_invoice_followup)
    with business_write(db, row.company_id, user.id) as actor:
        _require_task_permission(db, actor, row.company_id, permission, allow_invoice_followup=allow_invoice_followup)
        row = db.get(MonthlyClose, task_id, with_for_update=True, populate_existing=True)
        if row is None:
            raise BusinessException(message="任务不存在", code=404)
        if row.status != CloseStatus.OPEN:
            raise BusinessException(message="任务已关闭", code=409)
        yield actor, row


def _add_invoice_issues(db, actor, row, invoices, reopen_cancelled):
    require_business_permission(db, actor, row.company_id, Permission.INVOICE_READ)
    start, end = get_month_range(row.month)
    issues = {item["id"]: item for item in row.issues}
    for item in invoices:
        invoice = db.get(Invoice, (row.company_id, item.invoice_no), with_for_update=True, populate_existing=True)
        if invoice is None:
            raise BusinessException(message="发票不存在", code=404)
        if not start <= invoice.invoice_date <= end:
            raise BusinessException(message="发票不属于当前月结期间", code=409)
        for field in item.fields:
            issue_id = f"invoice:{field}:{item.invoice_no}"
            previous = issues.get(issue_id)
            if previous and previous["status"] == CloseStatus.CANCELLED and not reopen_cancelled:
                continue
            label = INVOICE_FIELD_LABELS[field]
            if (getattr(invoice, field) or "").strip():
                raise BusinessException(message=f"该发票{label}已填写", code=409)
            if previous and previous["status"] == CloseStatus.OPEN:
                continue
            issue = invoice_followup_issue(item.invoice_no, field)
            issues[issue_id] = issue.model_dump(mode="json")
    row.issues = list(issues.values())


def register_invoice_issues(db: Session, user: User, data: InvoiceIssuesRequest):
    _require_task_permission(db, user, data.company_id, Permission.CLOSE_TASK_RUN, allow_invoice_followup=True)
    get_month_range(data.month)
    with business_write(db, data.company_id, user.id) as actor:
        _require_task_permission(db, actor, data.company_id, Permission.CLOSE_TASK_RUN, allow_invoice_followup=True)
        row = _open_task(db, actor.id, data.company_id, data.month)
        if row is None:
            row = _new_task(db, actor.id, data)
        _add_invoice_issues(db, actor, row, data.invoices, data.reopen_cancelled)
        return _task_result(db, actor, row)


def cancel_issue(db: Session, user: User, task_id: str, issue_id: str, reason: str, scope=None):
    with _write_task(db, user, task_id, Permission.CLOSE_TASK_CANCEL, allow_invoice_followup=True, scope=scope) as (actor, row):
        issues = [ReviewIssue.model_validate(item) for item in row.issues]
        issue = next((item for item in issues if item.id == issue_id), None)
        if issue is None or not _is_invoice_followup(issue):
            raise BusinessException(message="事项不存在", code=404)
        if not _can_cancel_invoice_issue(actor, row.company_id):
            raise BusinessException(message="没有操作该事项的权限", code=403)
        if issue.status != CloseStatus.OPEN:
            raise BusinessException(message="该事项已处理", code=409)
        issue.status, issue.reason = CloseStatus.CANCELLED, reason
        row.issues = [item.model_dump(mode="json") for item in issues]
        return _task_result(db, actor, row)
