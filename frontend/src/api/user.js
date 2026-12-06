import request from '@/utils/request'

export function getCurrentUserApi() {
    return request({ url: '/api/user/me', method: 'get' })
}

export function getUserPermissionsApi() {
    return request({ url: '/api/user/permissions', method: 'get' })
}

export function updateUserPermissionsApi(userId, data) {
    return request({
        url: `/api/user/${encodeURIComponent(userId)}/permissions`,
        method: 'patch',
        data
    })
}
