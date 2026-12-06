import { ALL_PERIODS_LABEL, EDITABLE_INVOICE_FIELDS } from './constants'

export const MONTH_FILTER_SHORTCUTS = [
    { text: ALL_PERIODS_LABEL, onClick: ({ emit }) => emit('pick', '') }
]

// 金额只做字符串显示格式化，不转成浮点数计算。
export function formatAmount(value) {
    if (value === null || value === undefined) return '—'
    const text = String(value)
    if (!/^-?\d+(\.\d{1,2})?$/.test(text)) return text
    const [integer, decimal = ''] = text.split('.')
    return `${integer.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}.${decimal.padEnd(2, '0')}`
}

export function displayText(value) {
    return value === null || value === undefined || !String(value).trim() ? '未填写' : value
}

export function buildInvoiceChanges(original, form) {
    const changes = {}
    // 未编辑的 null 不变成空字符串，始终只发送发生变化的两个允许字段。
    for (const field of EDITABLE_INVOICE_FIELDS) {
        if ((original[field] ?? '') !== form[field]) {
            changes[field] = form[field] === '' ? null : form[field]
        }
    }
    return changes
}
