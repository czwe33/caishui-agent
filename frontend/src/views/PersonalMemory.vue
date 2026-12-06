<template>
    <el-card>
        <template #header>
            <div class="page-header">
                <span>我的偏好</span>
                <el-button type="primary" @click="openEditor()">新增偏好</el-button>
            </div>
        </template>

        <el-form inline class="business-filters">
            <el-form-item label="类型">
                <el-select v-model="params.kind" clearable placeholder="全部类型" @change="changeFilter">
                    <el-option v-for="(kind, key) in kinds" :key="key" :label="kind.label" :value="key" />
                </el-select>
            </el-form-item>
        </el-form>
        <el-table :data="rows" v-loading="loading" empty-text="暂无偏好">
            <el-table-column label="类型" width="150">
                <template #default="{ row }">{{ kindLabel(row.item) }}</template>
            </el-table-column>
            <el-table-column label="内容" min-width="250">
                <template #default="{ row }">
                    <div v-if="row.item && row.item.value.kind !== 'preference'">{{ row.item.name }}</div>
                    <div class="preference-content">{{ row.item ? valueLabel(row.item.value) : '关联资料已不可访问' }}</div>
                </template>
            </el-table-column>
            <el-table-column label="适用范围" min-width="130">
                <template #default="{ row }">{{ scopeLabel(row.item) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="85">
                <template #default="{ row }">
                    <el-tag :type="row.status === 'active' ? 'success' : 'info'">{{ statuses[row.status] }}</el-tag>
                </template>
            </el-table-column>
            <el-table-column label="来源" width="100">
                <template #default="{ row }">{{ sourceLabel(row.source) }}</template>
            </el-table-column>
            <el-table-column label="操作" min-width="210">
                <template #default="{ row }">
                    <el-button type="primary" link :disabled="!row.item" @click="openEditor(row)">更正</el-button>
                    <el-button type="primary" link :disabled="!row.item && row.status !== 'active'" @click="changeState(row, row.status === 'active' ? 'disabled' : 'active')">
                        {{ row.status === 'active' ? '停用' : '启用' }}
                    </el-button>
                    <el-button type="primary" link :disabled="!row.item" @click="showHistory(row)">历史</el-button>
                    <el-button type="danger" link @click="deleteMemory(row)">删除</el-button>
                </template>
            </el-table-column>
        </el-table>
        <div class="business-pagination">
            <el-pagination v-model:current-page="params.page" :page-size="params.page_size" :total="total"
                layout="total, prev, pager, next" background @current-change="load" />
        </div>
    </el-card>

    <el-dialog v-model="editorVisible" :title="editorTitle" width="min(550px, 94vw)">
        <el-form label-width="92px" @submit.prevent="save">
            <el-form-item v-if="!editing" label="偏好类型">
                <el-select v-model="form.kind" aria-label="偏好类型" @change="changeKind">
                    <el-option v-for="(kind, key) in kinds" :key="key" :label="kind.label" :value="key" />
                </el-select>
            </el-form-item>
            <p v-if="kinds[form.kind]" class="preference-hint">{{ kinds[form.kind].hint }}</p>
            <el-form-item v-if="form.kind === 'preference'" label="偏好内容" required>
                <el-input v-model.trim="form.content" type="textarea" :rows="5" maxlength="1000" show-word-limit
                    aria-label="偏好内容" :placeholder="kinds.preference.example" />
            </el-form-item>
            <el-form-item v-else label="名称" required>
                <el-input v-model.trim="form.name" maxlength="100" :placeholder="kinds[form.kind]?.example" />
            </el-form-item>
            <el-form-item v-if="form.kind === 'report'" label="报告指标" required>
                <el-select v-model="form.metrics" multiple filterable allow-create default-first-option
                    :reserve-keyword="false" :multiple-limit="maxMetrics" placeholder="选用建议，或输入指标后按回车">
                    <el-option v-for="(label, key) in metrics" :key="key" :label="label" :value="key" />
                </el-select>
                <div v-if="invalidMetric" class="preference-field-error">每项指标须填写 1–{{ maxPreferenceLength }} 字</div>
            </el-form-item>
            <el-form-item v-for="field in visiblePresentationFields" :key="field.key" :label="field.label">
                <el-input v-model.trim="form[field.key]" clearable :maxlength="maxPreferenceLength"
                    placeholder="自由输入，或选用建议" :aria-label="field.label" />
                <div class="preference-suggestions">
                    <span>建议</span>
                    <el-button v-for="label in field.options" :key="label" type="primary" size="small" link
                        @click="form[field.key] = label">{{ label }}</el-button>
                </div>
            </el-form-item>
            <template v-if="form.kind === 'bookmark'">
                <el-form-item label="收藏对象">
                    <el-radio-group v-model="form.bookmarkType">
                        <el-radio value="issue">待办事项</el-radio>
                        <el-radio value="file">对话附件</el-radio>
                    </el-radio-group>
                </el-form-item>
                <template v-if="form.bookmarkType === 'issue'">
                    <el-form-item label="待办编号" required><el-input v-model.trim="form.task_id" /></el-form-item>
                    <el-form-item label="事项编号" required><el-input v-model.trim="form.issue_id" /></el-form-item>
                </template>
                <el-form-item v-else label="附件编号" required><el-input v-model.trim="form.file_id" /></el-form-item>
            </template>
            <el-collapse v-model="scopeVisible" accordion>
                <el-collapse-item :title="form.kind === 'preference' && !editing ? '适用范围（至少选一项）' : '适用范围（可选，默认通用）'" name="scope">
                    <el-form-item label="适用企业">
                        <el-select v-model="form.company_id" clearable placeholder="通用">
                            <el-option v-for="company in companies" :key="company.id" :label="company.name" :value="company.id" />
                        </el-select>
                    </el-form-item>
                    <el-form-item label="适用业务">
                        <el-select v-model="form.activity" clearable placeholder="通用">
                            <el-option v-for="(label, key) in activities" :key="key" :label="label" :value="key" />
                        </el-select>
                    </el-form-item>
                </el-collapse-item>
            </el-collapse>
        </el-form>
        <template #footer>
            <el-button @click="editorVisible = false">取消</el-button>
            <el-button type="primary" :loading="saving" :disabled="!canSave" @click="save">保存</el-button>
        </template>
    </el-dialog>
    <el-dialog v-model="historyVisible" title="变更记录" width="min(650px, 94vw)">
        <el-table :data="revisions" v-loading="historyLoading" empty-text="暂无变更记录">
            <el-table-column label="操作" width="80">
                <template #default="{ row }">{{ row.operation === 'save' ? '保存' : statuses[row.operation] }}</template>
            </el-table-column>
            <el-table-column label="当时内容" min-width="150">
                <template #default="{ row }">{{ valueLabel(row.item?.value) }}</template>
            </el-table-column>
            <el-table-column label="来源" min-width="120">
                <template #default="{ row }">
                    <router-link v-if="row.source?.session_id" class="memory-source"
                        :to="{ name: 'AIChat', query: { session: row.source.session_id } }" :title="row.source.quote">{{ sourceLabel(row.source) }}</router-link>
                    <span v-else>{{ sourceLabel(row.source) }}</span>
                </template>
            </el-table-column>
            <el-table-column label="时间" min-width="170">
                <template #default="{ row }">{{ formatTime(row.recorded_at) }}</template>
            </el-table-column>
        </el-table>
    </el-dialog>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { getCompanyListApi } from '@/api/company'
import { getMemoryHistoryApi, getMemoryListApi, saveMemoryApi, updateMemoryStateApi } from '@/api/memory'

const kinds = {
    preference: { label: '文字偏好', hint: '用自己的话填写偏好，可以关联企业或业务。', example: '例如：查看银行流水时，把退款单独列出。' },
    presentation: { label: '展示偏好', hint: '设置助手回答的格式、详略和顺序，例如先给结论，再用表格列明细。', example: '例如：结论和明细的展示方式' },
    report: { label: '报告口径', hint: '为常用报告保存指标和格式。例如把银行收入、支出分开列，之后在对话里说「做一份月度资金简报」，助手会按这次指定的范围查询。', example: '例如：月度资金简报' },
    bookmark: { label: '收藏', hint: '给一条待办或一份已上传的对话附件起个名字。以后在对话里按名字找回，助手可以查询待办的当前状态或重读附件原件。', example: '例如：9 月发票待补事项' }
}
const activities = { invoice: '发票', bank: '银行流水', summary: '金额汇总', pending_issue: '待办', rules: '规则' }
const metrics = { invoice_total: '发票总额', bank_income_total: '银行收入', bank_expense_total: '银行支出' }
const presentationFields = [
    { key: 'format', label: '回答格式', options: { table: '表格', list: '列表', paragraph: '段落' } },
    { key: 'detail', label: '回答详略', options: { brief: '简洁', normal: '标准', detailed: '详细' } },
    { key: 'order', label: '回答顺序', options: { conclusion_first: '结论在前', details_first: '明细在前' } }
]
const maxPreferenceLength = 200
const maxMetrics = 10
const statuses = { active: '已启用', disabled: '已停用', deleted: '已删除' }
const params = reactive({ page: 1, page_size: 15, kind: '' })
const companies = ref([])
const rows = ref([])
const total = ref(0)
const loading = ref(false)
const editorVisible = ref(false)
const scopeVisible = ref('')
const editing = ref(null)
const saving = ref(false)
const form = reactive({})
const revisions = ref([])
const historyVisible = ref(false)
const historyLoading = ref(false)
let listVersion = 0
let historyVersion = 0

const companyName = (id) => companies.value.find((item) => item.id === id)?.name ?? id
const sourceLabel = (source) => ({ settings: '手动设置', chat: '聊天保存', learned: '自动学习' })[source?.kind] || '—'
const formatTime = (value) => value ? new Date(`${value}Z`).toLocaleString('zh-CN') : '—'
const scopeLabel = (item) => item
    ? [item.company_id && companyName(item.company_id), activities[item.activity]].filter(Boolean).join(' · ') || '通用'
    : '—'
const kindLabel = (item) => kinds[item?.value.kind]?.label || '—'
const editorTitle = computed(() => editing.value ? `更正${kindLabel(editing.value.item)}` : '新增偏好')
const visiblePresentationFields = computed(() => {
    if (form.kind === 'presentation') return presentationFields
    return form.kind === 'report' ? presentationFields.slice(0, 1) : []
})
const invalidMetric = computed(() => form.metrics?.some((value) => {
    const length = [...value.trim()].length
    return length === 0 || length > maxPreferenceLength
}))

const optionLabel = (options, value) => Object.hasOwn(options, value) ? options[value] : value
const optionValue = (options, value) => {
    const text = value?.trim()
    return Object.keys(options).find((key) => options[key] === text) || text || null
}
const valueLabel = (value) => {
    if (!value) return '—'
    if (value.kind === 'preference') return value.content
    if (value.kind === 'bookmark') return value.issue ? value.issue.issue_id : value.file_id
    const display = presentationFields.map((field) => optionLabel(field.options, value[field.key]))
    if (value.kind === 'report') return [...value.metrics.map((key) => optionLabel(metrics, key)), display[0]].filter(Boolean).join('、')
    return display.filter(Boolean).join('、')
}

const load = async () => {
    const version = ++listVersion
    loading.value = true
    try {
        const { data } = await getMemoryListApi({ ...params, kind: params.kind || undefined })
        if (version !== listVersion) return
        rows.value = data.list
        total.value = data.total
    } catch {
        // 请求失败由统一拦截器显示。
    } finally {
        if (version === listVersion) loading.value = false
    }
}

const changeFilter = () => {
    params.page = 1
    load()
}

const openEditor = (row = null) => {
    editing.value = row
    const item = row?.item
    const value = item?.value
    scopeVisible.value = !item || item.company_id || item.activity ? 'scope' : ''
    Object.assign(form, {
        name: item?.name || '', kind: value?.kind || 'preference', content: value?.content || '',
        company_id: item?.company_id || '', activity: item?.activity || '',
        metrics: value?.metrics?.slice() || [],
        bookmarkType: value?.file_id ? 'file' : 'issue', file_id: value?.file_id || '',
        task_id: value?.issue?.task_id || '', issue_id: value?.issue?.issue_id || ''
    })
    for (const field of presentationFields) form[field.key] = optionLabel(field.options, value?.[field.key]) || ''
    editorVisible.value = true
}

const changeKind = (kind) => {
    scopeVisible.value = kind === 'preference' || form.company_id || form.activity ? 'scope' : ''
}

const canSave = computed(() => {
    if (form.kind === 'preference') {
        return Boolean(form.content?.trim() && (editing.value || form.company_id || form.activity))
    }
    if (!form.name) return false
    if (form.kind === 'report') return Boolean(form.metrics.length && !invalidMetric.value)
    if (form.kind === 'bookmark') return Boolean(form.bookmarkType === 'file' ? form.file_id : form.task_id && form.issue_id)
    return visiblePresentationFields.value.some((field) => form[field.key]?.trim())
})

const save = async () => {
    if (!canSave.value || saving.value) return
    const display = Object.fromEntries(visiblePresentationFields.value.map((field) => [field.key, optionValue(field.options, form[field.key])]))
    const values = {
        preference: { content: form.content },
        presentation: display,
        report: { metrics: [...new Set(form.metrics.map((value) => optionValue(metrics, value)))], ...display },
        bookmark: form.bookmarkType === 'file' ? { file_id: form.file_id } : { issue: { task_id: form.task_id, issue_id: form.issue_id } }
    }
    saving.value = true
    try {
        await saveMemoryApi({
            item: {
                name: form.kind === 'preference' ? undefined : form.name,
                company_id: form.company_id || null, activity: form.activity || null,
                value: { kind: form.kind, ...values[form.kind] }
            },
            memory_id: editing.value?.id, expected_version: editing.value?.version, operation_id: crypto.randomUUID?.()
        })
        if (!editing.value) {
            params.page = 1
            if (params.kind && params.kind !== form.kind) params.kind = form.kind
        }
        editorVisible.value = false
        ElMessage.success('已保存偏好')
        await load()
    } catch {
        // 保留表单，便于修正后重新提交。
    } finally {
        saving.value = false
    }
}

const changeState = async (row, status) => {
    try {
        await updateMemoryStateApi(row.id, { status, expected_version: row.version, operation_id: crypto.randomUUID?.() })
        if (status === 'deleted' && rows.value.length === 1 && params.page > 1) params.page -= 1
        await load()
    } catch {
        // 请求失败由统一拦截器显示。
    }
}

const deleteMemory = async (row) => {
    try {
        await ElMessageBox.confirm('删除后将清除这条偏好的内容及版本记录。', '删除偏好', {
            type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消'
        })
        await changeState(row, 'deleted')
    } catch {
        // 用户取消时保留档案。
    }
}

const showHistory = async (row) => {
    const version = ++historyVersion
    revisions.value = []
    historyVisible.value = true
    historyLoading.value = true
    try {
        const { data } = await getMemoryHistoryApi(row.id)
        if (version === historyVersion) revisions.value = data
    } catch {
        // 请求失败由统一拦截器显示。
    } finally {
        if (version === historyVersion) historyLoading.value = false
    }
}

onMounted(async () => {
    load()
    try {
        const { data } = await getCompanyListApi()
        companies.value = data
    } catch {
        // 企业列表请求失败时仍可管理通用记忆。
    }
})
</script>

<style scoped>
.page-header {
    flex-wrap: wrap;
    gap: 8px;
}

.preference-hint {
    margin: 0 0 16px;
    color: var(--workspace-muted);
    font-size: 13px;
    line-height: 1.55;
}

.preference-field-error {
    color: var(--el-color-danger);
    font-size: 12px;
}

.preference-suggestions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-top: 4px;
    color: var(--workspace-muted);
    font-size: 12px;
    line-height: 1.4;
}

.preference-suggestions :deep(.el-button + .el-button) {
    margin-left: 0;
}

.preference-content {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
}

.memory-source {
    color: var(--el-color-primary);
}
</style>
