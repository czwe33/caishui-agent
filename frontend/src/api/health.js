import request from '@/utils/request'

export function getHealthApi() {
    return request({
        url: '/api/health',
        method: 'get'
    })
}
