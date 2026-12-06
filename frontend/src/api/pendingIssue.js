import request from '@/utils/request'

const issueUrl = '/api/pending-issues'

export function listUserIssuesApi() {
    return request({ url: issueUrl, method: 'get' })
}

export function cancelIssueApi(taskId, issueId, reason) {
    return request({
        url: `${issueUrl}/${encodeURIComponent(taskId)}/cancel`,
        method: 'post',
        data: { issue_id: issueId, reason }
    })
}
