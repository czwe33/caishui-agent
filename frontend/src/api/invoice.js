import request from '@/utils/request'

export function getInvoicePageList(params) {
    return request({ url: '/api/invoice/list', method: 'get', params })
}

export function getInvoiceApi(companyId, invoiceNo) {
    return request({
        url: `/api/invoice/${encodeURIComponent(companyId)}/${encodeURIComponent(invoiceNo)}`,
        method: 'get'
    })
}

export function updateInvoiceApi(companyId, invoiceNo, data) {
    return request({
        url: `/api/invoice/${encodeURIComponent(companyId)}/${encodeURIComponent(invoiceNo)}`,
        method: 'patch',
        data
    })
}
