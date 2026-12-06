import request from '@/utils/request'

export function getCompanyListApi(permission) {
    return request({ url: '/api/company/list', method: 'get', params: { permission } })
}
