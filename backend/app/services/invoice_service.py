import json
from hashlib import sha256
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import extract, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.common.constants import BusinessPermission, FIELD_MATCH_ALL, FIELD_MATCH_ANY, FILL_STATUS_ALL, FILL_STATUS_EMPTY
from app.common.exceptions import BusinessException
from app.common.response import PageResponse
from app.models.invoice import Invoice
from app.models.operation_receipt import OperationReceipt
from app.models.user import User
from app.schemas.invoice import InvoicePeriodResponse, InvoiceQuery, InvoiceResponse, InvoiceUpdateRequest
from app.models.company import Company
from app.services.business_transaction import business_write
from app.services.permission_service import get_business_company_ids, require_business_permission
from app.utils.query import get_month_range, validate_page


def get_invoice_page_list(
    db: Session,
    current_user: User,
    company_id: str | None = None,
    month: str | None = None,
    page: int = 1,
    page_size: int = 20,
    purpose_status: str = FILL_STATUS_ALL,
    remark_status: str = FILL_STATUS_ALL,
    field_match: str = FIELD_MATCH_ALL,
    min_amount=None,
    max_amount=None,
    *,
    invoice_nos: list[str] | None = None,
) -> PageResponse[InvoiceResponse]:
    """按通用条件分页查询；金额条件使用数据库 Decimal 比较，不内置填写规则。"""
    validate_page(page, page_size)
    filters = InvoiceQuery(company_id=company_id, month=month, page=page, page_size=page_size,
                           purpose_status=purpose_status, remark_status=remark_status,
                           field_match=field_match, min_amount=min_amount, max_amount=max_amount)
    company_ids = get_business_company_ids(db, current_user, BusinessPermission.INVOICE_READ, filters.company_id)
    query = db.query(Invoice).filter(
        Invoice.company_id.in_(company_ids)
    )
    if invoice_nos is not None:
        query = query.filter(Invoice.invoice_no.in_(invoice_nos))
    if filters.month is not None:
        start, end = get_month_range(filters.month)
        query = query.filter(Invoice.invoice_date.between(start, end))
    field_conditions = []
    for column, status in ((Invoice.purpose, filters.purpose_status), (Invoice.remark, filters.remark_status)):
        if status == FILL_STATUS_ALL:
            continue
        normalized = func.coalesce(column, "")
        for character in ("\t", "\r", "\n", "\u3000", "\u00a0"):
            normalized = func.replace(normalized, character, "")
        empty = func.trim(normalized) == ""
        field_conditions.append(empty if status == FILL_STATUS_EMPTY else ~empty)
    if field_conditions:
        query = query.filter(or_(*field_conditions)) if filters.field_match == FIELD_MATCH_ANY else query.filter(*field_conditions)
    if filters.min_amount is not None:
        query = query.filter(Invoice.total_amount >= filters.min_amount)
    if filters.max_amount is not None:
        query = query.filter(Invoice.total_amount <= filters.max_amount)
    total = query.count()
    items = (
        query.order_by(Invoice.invoice_date, Invoice.company_id, Invoice.invoice_no)
        .offset((filters.page - 1) * filters.page_size)
        .limit(filters.page_size)
        .populate_existing()
        .all()
    )
    return PageResponse[InvoiceResponse](
        list=[InvoiceResponse.model_validate(item) for item in items], total=total
    )


def get_invoice_periods(db: Session, current_user: User, company_id: str | None = None) -> list[InvoicePeriodResponse]:
    """直接从当前记录分组取得已有企业和月份，不猜测日期范围。"""
    company_ids = get_business_company_ids(db, current_user, BusinessPermission.INVOICE_READ, company_id)
    year, month = extract("year", Invoice.invoice_date), extract("month", Invoice.invoice_date)
    rows = db.query(Invoice.company_id, Company.name, year, month, func.count()).join(
        Company, Company.id == Invoice.company_id
    ).filter(Invoice.company_id.in_(company_ids)).group_by(
        Invoice.company_id, Company.name, year, month
    ).order_by(Invoice.company_id, year, month).all()
    return [InvoicePeriodResponse(company_id=company, company_name=name, month=f"{int(y):04d}-{int(m):02d}", invoice_count=count)
            for company, name, y, m, count in rows]


def get_invoice(
    db: Session, current_user: User, company_id: str, invoice_no: str
) -> InvoiceResponse:
    require_business_permission(db, current_user, company_id, BusinessPermission.INVOICE_READ)
    item = db.get(Invoice, (company_id, invoice_no), populate_existing=True)
    if item is None:
        raise BusinessException(message="发票不存在", code=404)
    return InvoiceResponse.model_validate(item)


def agent_invoice_operation_id(run_id, company_id, invoice_no):
    target = json.dumps(["save_invoice", str(run_id), company_id, invoice_no], ensure_ascii=False)
    return str(uuid5(NAMESPACE_URL, target))


def update_invoice(
    db: Session,
    current_user: User,
    company_id: str,
    invoice_no: str,
    data: InvoiceUpdateRequest,
    *,
    operation_id: str | None = None,
    run_id: str | None = None,
) -> InvoiceResponse:
    """仅更新明确提供的用途、备注。"""
    require_business_permission(db, current_user, company_id, BusinessPermission.INVOICE_EDIT)
    from app.services import monthly_close_service

    user_id = current_user.id
    operation_id = str(operation_id or uuid4())
    # 服务重新校验，并将明确提交的字段与编号绑定。
    requested = InvoiceUpdateRequest.model_validate(data.model_dump(exclude_unset=True)).model_dump(exclude_unset=True)
    change_hash = sha256(json.dumps(requested, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    failure_message = "保存未能确认成功，请查询当前发票核实，勿自动重复提交"
    with business_write(db, company_id, user_id, failure_message) as actor:
        require_business_permission(db, actor, company_id, BusinessPermission.INVOICE_EDIT)
        receipt = db.get(OperationReceipt, operation_id, with_for_update=True)
        if receipt is not None:
            if (receipt.user_id, receipt.company_id, receipt.invoice_no, receipt.change_hash) != (user_id, company_id, invoice_no, change_hash):
                raise BusinessException(message="该操作编号已用于另一项修改", code=409)
            saved = db.get(Invoice, (company_id, invoice_no), with_for_update=True, populate_existing=True)
            if saved is None or any(getattr(saved, field) != value for field, value in requested.items()):
                raise BusinessException(message="原操作已提交，发票现值已变化，请查询核实", code=409)
            return InvoiceResponse.model_validate(saved)
        # 发票日期不可修改，先读日期定位本期任务，再锁发票行。
        invoice_date = db.query(Invoice.invoice_date).filter_by(company_id=company_id, invoice_no=invoice_no).scalar()
        close_task = monthly_close_service.lock_invoice_task(db, actor, company_id, invoice_date.strftime("%Y-%m")) if invoice_date else None
        item = db.scalar(
            select(Invoice)
            .where(Invoice.company_id == company_id, Invoice.invoice_no == invoice_no)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if item is None:
            raise BusinessException(message="发票不存在", code=404)
        # 不对未变化的字段发出UPDATE，减少携带原值造成的无谓写入。
        changes = {field: value for field, value in requested.items() if getattr(item, field) != value}
        for field, value in changes.items():
            setattr(item, field, value)
        if changes:
            db.flush()
            db.refresh(item, attribute_names=list(changes))
            if any(getattr(item, field) != value for field, value in changes.items()):
                raise BusinessException(message="发票回读不一致，本次修改未提交", code=500)
        if close_task is not None and changes:
            monthly_close_service.sync_invoice_issue(close_task, item, changes.keys())
            expected_issues = close_task.issues
            db.flush()
            db.refresh(close_task, attribute_names=["issues"], with_for_update=True)
            if close_task.issues != expected_issues:
                raise BusinessException(message="月结事项回读不一致，本次修改未提交", code=500)
        db.add(OperationReceipt(operation_id=operation_id, user_id=user_id, run_id=run_id,
                                company_id=company_id, invoice_no=invoice_no, change_hash=change_hash,
                                fields=sorted(requested), result=InvoiceResponse.model_validate(item).model_dump(mode="json")))

    try:
        saved = db.get(Invoice, (company_id, invoice_no), populate_existing=True)
        if saved is None or any(
            getattr(saved, field) != value for field, value in requested.items()
        ):
            raise BusinessException(
                message="写入已提交，但保存结果核验不一致，请查询当前发票确认", code=500
            )
        return InvoiceResponse.model_validate(saved)
    except SQLAlchemyError as exc:
        db.rollback()
        raise BusinessException(
            message="写入已提交，但重新查询失败，请查询确认，勿重复提交", code=500
        ) from exc
