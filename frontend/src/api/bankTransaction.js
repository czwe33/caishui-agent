import request from '@/utils/request'

export function getBankTransactionPageList(params) {
    return request({ url: '/api/bank-transaction/list', method: 'get', params })
}

export function getBankTransactionApi(companyId, transactionNo) {
    return request({
        url: `/api/bank-transaction/${encodeURIComponent(companyId)}/${encodeURIComponent(transactionNo)}`,
        method: 'get'
    })
}
