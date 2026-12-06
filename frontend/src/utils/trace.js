// 由实际模型输出中的调用编号关联工具，不从结果预览推测执行顺序。
export const traceLabels = {
    input: '输入',
    model: '模型',
    tool: '工具',
    completed: '已完成',
    running: '执行中',
    paused: '已暂停',
    error: '失败',
    cancelled: '已中断',
    blocked: '已拦截',
    skipped: '未执行'
}

export function formatTraceValue(value) {
    if (value === undefined || value === null) return '未记录'
    return typeof value === 'string' ? value : JSON.stringify(value, null, 4)
}

export function traceText(value) {
    if (typeof value === 'string') return value
    if (Array.isArray(value))
        return value.map((part) => (typeof part === 'string' ? part : part?.text || '')).join('')
    return ''
}

export function traceDuration(value) {
    if (!hasTraceDuration(value)) return ''
    return value < 1000 ? `${Math.round(value)} 毫秒` : `${(value / 1000).toFixed(2)} 秒`
}

export function formatRunDuration(value) {
    if (!hasTraceDuration(value)) return ''
    if (value < 1000) return '不到1秒'
    const seconds = Math.floor(value / 1000)
    const hours = Math.floor(seconds / 3600)
    const minutes = Math.floor((seconds % 3600) / 60)
    return `${hours ? `${hours}小时` : ''}${minutes ? `${minutes}分钟` : ''}${seconds % 60}秒`
}

export function hasTraceDuration(value) {
    return typeof value === 'number' && Number.isFinite(value) && value >= 0
}

export function traceColumns(entries, proportional) {
    if (!proportional) return `repeat(${entries.length || 1}, minmax(0, 1fr))`
    // 输入点及未计时旧记录只留标记，不用假定时长参与比例。
    return (
        entries
            .map((entry) => {
                if (!hasTraceDuration(entry.duration)) return '8px'
                if (entry.duration === 0) return '2px'
                return `minmax(2px, ${entry.duration}fr)`
            })
            .join(' ') || '1fr'
    )
}

export function buildTraceEntries(run) {
    if (!run) return []
    const entries = []
    const tools = run.tools || []
    const consumed = new Set()
    const appendTool = (tool, index, modelIndex = null) => {
        consumed.add(index)
        const failed = tool.result?.ok === false
        const status = ['blocked', 'skipped'].includes(tool.status)
            ? tool.status
            : failed
              ? 'error'
              : tool.status === 'completed'
                ? 'completed'
                : ['running', 'paused'].includes(run.status)
                  ? run.status
                  : 'cancelled'
        entries.push({
            id: `tool-${tool.id || index}`,
            kind: 'tool',
            title: tool.name || '工具调用',
            summary: `${JSON.stringify(tool.args || {})} → ${tool.result ? JSON.stringify(tool.result) : '等待返回'}`,
            status,
            modelIndex,
            unlinked: modelIndex === null,
            input: tool.args,
            output: tool.result,
            raw: tool,
            duration: tool.elapsed_ms,
            executed: tool.executed,
            permission: tool.permission_check
        })
    }
    entries.push({
        id: 'input',
        kind: 'input',
        title: '用户输入',
        summary: run.request?.message || '',
        input: run.request,
        output: run.request?.message,
        raw: run.request,
        status: 'completed'
    })
    const modelCalls = run.model_calls || []
    modelCalls.forEach((call, index) => {
        const output = call.output || {}
        const calls = output.tool_calls || []
        const text = traceText(output.content)
        entries.push({
            id: `model-${index}`,
            kind: 'model',
            title: ['history_summary', 'context_summary'].includes(call.kind) ? '上下文摘要' : '助手',
            summary:
                text ||
                (calls.length
                    ? `调用 ${calls.map((item) => item.name).join('、')}`
                    : call.error_type || '等待模型返回'),
            status: call.error_type
                ? 'error'
                : call.output
                  ? 'completed'
                  : call.paused ? 'paused'
                    : run.status === 'running' ? 'running' : 'cancelled',
            modelIndex: index + 1,
            input: call.messages,
            output: call.output,
            raw: call,
            duration: call.elapsed_ms,
            usage: call.usage,
            context: call.context,
            model: call.model
        })
        calls.forEach((call) => {
            let target = tools.findIndex(
                (tool, i) => !consumed.has(i) && call.id && tool.id === call.id
            )
            if (target < 0)
                target = tools.findIndex(
                    (tool, i) =>
                        !consumed.has(i) &&
                        !tool.id &&
                        tool.name === call.name &&
                        JSON.stringify(tool.args || {}) === JSON.stringify(call.args || {})
                )
            if (target >= 0) appendTool(tools[target], target, index + 1)
        })
    })
    // 兼容早期没有完整调用关联的记录，明确只展示已保存条目。
    tools.forEach((tool, index) => {
        if (!consumed.has(index)) appendTool(tool, index)
    })
    return entries.map((entry, index) => ({ ...entry, step: index + 1 }))
}
