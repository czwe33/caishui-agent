// 与后端 app/common/constants.py 同源的角色、权限与可编辑字段取值。
export const ROLE_ADMIN = 'admin'
export const KB_SEARCH_STRATEGY_LABELS = { passage: '段落匹配', dense: '整篇匹配' }

export const BUSINESS_PERMISSION = {
    invoiceRead: 'invoice.read',
    invoiceEdit: 'invoice.edit',
    invoiceFollowup: 'invoice.followup',
    bankRead: 'bank.read',
    closeRead: 'close_task.read',
    closeCancel: 'close_task.cancel',
    rulesRead: 'rules.read',
    rulesManage: 'rules.manage'
}

export const EDITABLE_INVOICE_FIELDS = ['purpose', 'remark']

export const CLOSE_ISSUE_STATUS_LABELS = { open: '待处理', completed: '已核验', cancelled: '已取消' }

export const ALL_COMPANIES_LABEL = '全部企业'
export const ALL_PERIODS_LABEL = '全部日期'
export const BRAND_MARK_URL = `${import.meta.env.BASE_URL}yunzhangfang-mark.svg`
