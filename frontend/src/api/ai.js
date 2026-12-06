import request from '@/utils/request'
import { createEventParser } from '@/utils/sse'
import { getRequestToken, logout, requireCurrentToken } from '@/utils/auth'

export function listPendingIssuesApi() {
    return request({ url: '/api/ai/pending-issues', method: 'get' })
}

export function getSessionApi(sessionId) {
    return request({ url: `/api/ai/session/${encodeURIComponent(sessionId)}`, method: 'get' })
}

export function deleteSessionApi(sessionId) {
    return request({ url: `/api/ai/session/${encodeURIComponent(sessionId)}`, method: 'delete' })
}

export function getSessionListApi(params, silent = false) {
    return request({ url: '/api/ai/session/list', method: 'get', params, silent })
}

export function getRunApi(runId) {
    return request({ url: `/api/ai/run/${encodeURIComponent(runId)}`, method: 'get' })
}

export function listUploadedFilesApi(params) {
    return request({ url: '/api/ai/files', method: 'get', params })
}

export function uploadChatFileApi(file) {
    const data = new FormData()
    data.append('file', file)
    return request({ url: '/api/ai/files', method: 'post', data })
}

export function pauseRunApi(runId) {
    return request({ url: `/api/ai/run/${encodeURIComponent(runId)}/pause`, method: 'post' })
}

export function supplementRunApi(runId, data) {
    return request({ url: `/api/ai/run/${encodeURIComponent(runId)}/supplements`, method: 'post', data })
}

export function chatStreamApi(data, onEvent, signal) {
    return readAgentStream('/api/ai/chat/stream', data, onEvent, signal)
}

export function continueRunApi(runId, onEvent, signal) {
    return readAgentStream(`/api/ai/run/${encodeURIComponent(runId)}/continue`, undefined, onEvent, signal)
}

export function watchRunApi(runId, onEvent, signal) {
    return readAgentStream(`/api/ai/run/${encodeURIComponent(runId)}/events`, undefined, onEvent, signal, 'GET')
}

async function readAgentStream(path, data, onEvent, signal, method = 'POST') {
    const baseUrl = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')
    const token = getRequestToken()
    const response = await fetch(`${baseUrl}${path}`, {
        method,
        headers: {
            'Content-Type': 'application/json',
            Accept: 'text/event-stream',
            ...(token ? { Authorization: `Bearer ${token}` } : {})
        },
        body: JSON.stringify(data),
        signal
    }).catch((error) => {
        requireCurrentToken(token)
        throw error
    })
    requireCurrentToken(token)
    if (!response.ok || !response.headers.get('content-type')?.includes('text/event-stream')) {
        const result = await response.json().catch(() => null)
        requireCurrentToken(token)
        if (response.status === 401 || result?.code === 401) logout()
        throw new Error(result?.message || '流式接口请求失败')
    }
    if (!response.body) throw new Error('浏览器未返回可读取的消息流')
    let terminal = false
    const parser = createEventParser((event) => {
        if (event.type === 'done' || event.type === 'error') terminal = true
        onEvent(event)
    })
    const reader = response.body.getReader()
    const decoder = new TextDecoder('utf-8')
    try {
        while (true) {
            const { done, value } = await reader.read()
            requireCurrentToken(token)
            if (done) break
            parser.feed(decoder.decode(value, { stream: true }))
        }
        parser.feed(decoder.decode())
        parser.finish()
        if (!terminal) throw new Error('连接中断，本轮未确认完成；如涉及保存，请先查询当前发票')
    } finally {
        await reader.cancel().catch(() => {})
        reader.releaseLock()
    }
}
