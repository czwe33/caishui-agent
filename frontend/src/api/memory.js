import request from '@/utils/request'

export function getMemoryListApi(params) {
    return request({ url: '/api/memory', method: 'get', params })
}

export function saveMemoryApi(data) {
    return request({ url: '/api/memory', method: 'post', data })
}

export function updateMemoryStateApi(id, data) {
    return request({ url: `/api/memory/${id}/status`, method: 'put', data })
}

export function getMemoryHistoryApi(id) {
    return request({ url: `/api/memory/${id}/history`, method: 'get' })
}
