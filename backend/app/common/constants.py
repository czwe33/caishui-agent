"""跨层共用的业务常量，避免同一字面量在模型、schema 和服务中各写一遍。"""

from enum import StrEnum

ROLE_USER = "user"
ROLE_ADMIN = "admin"
USER_ROLES = (ROLE_USER, ROLE_ADMIN)

class BusinessPermission(StrEnum):
    INVOICE_READ = "invoice.read"
    INVOICE_EDIT = "invoice.edit"
    INVOICE_FOLLOWUP = "invoice.followup"
    BANK_READ = "bank.read"
    CLOSE_TASK_READ = "close_task.read"
    CLOSE_TASK_RUN = "close_task.run"
    CLOSE_TASK_CANCEL = "close_task.cancel"
    RULES_READ = "rules.read"
    RULES_MANAGE = "rules.manage"


class CloseStatus(StrEnum):
    OPEN = "open"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


PERMISSION_PREREQUISITES = {
    BusinessPermission.INVOICE_EDIT: BusinessPermission.INVOICE_READ,
    BusinessPermission.INVOICE_FOLLOWUP: BusinessPermission.INVOICE_READ,
    BusinessPermission.CLOSE_TASK_RUN: BusinessPermission.CLOSE_TASK_READ,
    BusinessPermission.CLOSE_TASK_CANCEL: BusinessPermission.CLOSE_TASK_READ,
    BusinessPermission.RULES_MANAGE: BusinessPermission.RULES_READ,
}

ADMIN_ONLY_PERMISSIONS = frozenset({BusinessPermission.RULES_MANAGE})

DIRECTION_INCOME = "收入"
DIRECTION_EXPENSE = "支出"
BANK_DIRECTIONS = (DIRECTION_INCOME, DIRECTION_EXPENSE)

INVOICE_FIELD_PURPOSE = "purpose"
INVOICE_FIELD_REMARK = "remark"
INVOICE_FIELD_LABELS = {INVOICE_FIELD_PURPOSE: "用途", INVOICE_FIELD_REMARK: "备注"}
EDITABLE_INVOICE_FIELDS = (INVOICE_FIELD_PURPOSE, INVOICE_FIELD_REMARK)

FILL_STATUS_ALL = "all"
FILL_STATUS_EMPTY = "empty"
FILL_STATUS_FILLED = "filled"

FIELD_MATCH_ALL = "all"
FIELD_MATCH_ANY = "any"

GAP_CHECK_AUTO = "auto"
GAP_CHECK_READ_ONLY = "read_only"
GAP_CHECK_SKIP = "skip"


def sql_in_clause(column: str, values: tuple[str, ...]) -> str:
    """按常量拼出 CheckConstraint 的 IN 条件，约束文本与代码取值保持同源。"""
    return f"{column} IN ({', '.join(map(repr, values))})"
