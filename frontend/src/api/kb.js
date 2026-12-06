import request from '@/utils/request'

const rulesUrl = '/api/kb/rules'

export function getRuleListApi() {
    return request({ url: rulesUrl, method: 'get' })
}

export function getRuleApi(id) {
    return request({ url: `${rulesUrl}/${encodeURIComponent(id)}`, method: 'get' })
}

export function previewRuleMarkdownApi(markdown) {
    return request({ url: `${rulesUrl}/markdown-preview`, method: 'post', data: { markdown } })
}

export function saveRuleApi(data, id) {
    return request({
        url: id ? `${rulesUrl}/${encodeURIComponent(id)}` : rulesUrl,
        method: id ? 'put' : 'post',
        data,
        timeout: 180000
    })
}

export function updateRuleStatusApi(id, data) {
    return request({
        url: `${rulesUrl}/${encodeURIComponent(id)}/status`,
        method: 'patch',
        data,
        timeout: 180000
    })
}

export function syncRulesApi() {
    return request({ url: `${rulesUrl}/sync`, method: 'post', timeout: 180000 })
}
