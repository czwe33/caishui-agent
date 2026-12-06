<template>
    <details class="run-summary" @toggle="handleToggle">
        <summary>
            {{ duration ? `用时 ${duration}` : '执行过程' }}
            <el-icon class="run-chevron" aria-hidden="true"><ArrowRight /></el-icon>
        </summary>
        <div class="run-steps">
            <p v-if="loading" role="status">正在读取执行过程…</p>
            <p v-else-if="error" role="status">
                {{ error }}
                <el-button link type="primary" @click="loadRun">重试</el-button>
            </p>
            <ol v-else-if="steps.length">
                <li v-for="step in steps" :key="step.id">
                    <div class="step-heading">
                        <span>{{ step.label }}</span>
                        <span class="step-meta">{{ traceLabels[step.status] }}<template v-if="step.duration"> · {{ step.duration }}</template></span>
                    </div>
                    <p v-if="step.message">{{ step.message }}</p>
                    <p v-if="step.preview" class="step-preview">{{ step.preview }}</p>
                </li>
            </ol>
            <p v-else-if="record">没有已记录的执行步骤</p>
        </div>
    </details>
</template>

<script setup>
import { computed, shallowRef, ref } from 'vue'
import { ArrowRight } from '@element-plus/icons-vue'
import { getRunApi } from '@/api/ai'
import { buildTraceEntries, formatRunDuration, traceDuration, traceLabels } from '@/utils/trace'

const props = defineProps({
    runId: { type: String, required: true },
    elapsedMs: { type: Number, default: null }
})
const record = shallowRef(null)
const loading = ref(false)
const error = ref('')
const duration = computed(() =>
    formatRunDuration(props.elapsedMs ?? record.value?.memories?._timing?.elapsed_ms)
)

const steps = computed(() => {
    if (!record.value) return []
    const toolLabels = new Map(
        record.value.events.filter((event) => event.name && event.label).map((event) => [event.name, event.label])
    )
    return buildTraceEntries(record.value).filter((entry) => entry.kind !== 'input').map((entry) => {
        const step = { id: entry.id, status: entry.status, duration: traceDuration(entry.duration) }
        if (entry.kind === 'tool') {
            const value = entry.output?.data
            const text = value == null ? '' : JSON.stringify(value)
            return {
                ...step,
                label: toolLabels.get(entry.title) || entry.title,
                message: entry.output?.message,
                preview: text.length > 300 ? `${text.slice(0, 300)}…` : text
            }
        }
        const calls = entry.output?.tool_calls || []
        return {
            ...step,
            label: entry.title === '上下文摘要' ? entry.title : `第 ${entry.modelIndex} 次模型调用`,
            message: calls.length ? `选择工具：${calls.map((call) => toolLabels.get(call.name) || call.name).join('、')}` : ''
        }
    })
})

const loadRun = async () => {
    if (record.value || loading.value) return
    loading.value = true
    error.value = ''
    try {
        const { data } = await getRunApi(props.runId)
        record.value = data
    } catch (reason) {
        error.value = reason.message || '执行过程读取失败'
    } finally {
        loading.value = false
    }
}

const handleToggle = (event) => {
    if (event.currentTarget.open) loadRun()
}
</script>

<style scoped>
.run-summary {
    margin-bottom: 6px;
    color: var(--workspace-muted);
    font-size: 13px;
}

.run-summary summary {
    display: flex;
    align-items: center;
    gap: 5px;
    width: fit-content;
    padding: 2px 0;
    list-style: none;
    cursor: pointer;
}

.run-summary summary::-webkit-details-marker {
    display: none;
}

.run-summary summary:hover,
.run-summary[open] summary {
    color: var(--workspace-ink);
}

.run-summary[open] .run-chevron {
    transform: rotate(90deg);
}

.run-steps {
    margin: 5px 0 10px;
    padding: 2px 0 2px 12px;
    border-left: 1px solid var(--workspace-line);
}

.run-steps ol {
    margin: 0 0 4px;
    padding-left: 18px;
}

.run-steps li + li {
    margin-top: 6px;
}

.step-heading {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 10px;
    color: var(--workspace-ink);
}

.step-meta,
.step-preview {
    color: var(--workspace-muted);
    font-size: 12px;
    overflow-wrap: anywhere;
}
</style>
