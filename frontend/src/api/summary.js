import request from '@/utils/request'

export function getAmountSummaryApi(params) {
    return request({ url: '/api/summary', method: 'get', params })
}
