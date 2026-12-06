<template>
    <el-card>
        <template #header>
            <div class="page-header">
                <span>知识库</span>
                <div>
                    <el-button v-if="canSync" :loading="syncing" :disabled="busy" @click="sync">
                        同步索引
                    </el-button>
                    <el-button
                        v-if="writableCompanyIds.length"
                        type="primary"
                        :disabled="busy || syncing"
                        @click="openCreate()"
                    >
                        新增规则
                    </el-button>
                </div>
            </div>
        </template>

        <div class="rule-filters">
            <el-input
                v-model.trim="keyword"
                clearable
                placeholder="搜索规则名称或编号"
                aria-label="搜索规则"
            />
            <el-select v-model="companyFilter" aria-label="适用企业">
                <el-option label="全部企业" value="" />
                <el-option
                    v-for="company in companies"
                    :key="company.id"
                    :label="company.name"
                    :value="company.id"
                />
            </el-select>
            <el-select v-model="statusFilter" aria-label="规则状态">
                <el-option label="全部状态" value="" />
                <el-option label="已启用" value="enabled" />
                <el-option label="已停用" value="disabled" />
            </el-select>
        </div>

        <el-alert
            v-if="errorMessage"
            :title="errorMessage"
            type="error"
            :closable="false"
            show-icon
        />
        <el-table :data="filteredRules" v-loading="loading" empty-text="没有符合条件的规则">
            <el-table-column prop="rule_id" label="编号" width="95" />
            <el-table-column
                prop="rule_name"
                label="规则名称"
                min-width="170"
                show-overflow-tooltip
            />
            <el-table-column label="适用企业" min-width="130" show-overflow-tooltip>
                <template #default="{ row }">{{ companyNames(row.company_ids) }}</template>
            </el-table-column>
            <el-table-column prop="effective_from" label="生效日期" width="118" />
            <el-table-column label="状态" width="95">
                <template #default="{ row }">
                    <el-tag :type="row.enabled ? 'success' : 'info'">{{
                        row.enabled ? '已启用' : '已停用'
                    }}</el-tag>
                </template>
            </el-table-column>
            <el-table-column label="操作" :width="writableCompanyIds.length ? 220 : 80">
                <template #default="{ row }">
                    <el-button
                        link
                        type="primary"
                        :disabled="busy || syncing"
                        @click="openRule(row, 'view')"
                        >详情</el-button
                    >
                    <template v-if="row.can_edit">
                        <el-button
                            link
                            type="primary"
                            :disabled="busy || syncing"
                            @click="openRule(row, 'edit')"
                            >编辑</el-button
                        >
                        <el-button
                            link
                            type="primary"
                            :disabled="busy || syncing"
                            @click="openRule(row, 'version')"
                            >新版本</el-button
                        >
                        <el-button
                            link
                            :type="row.enabled ? 'danger' : 'success'"
                            :disabled="busy || syncing"
                            @click="changeStatus(row)"
                            >{{ row.enabled ? '停用' : '启用' }}</el-button
                        >
                    </template>
                </template>
            </el-table-column>
        </el-table>

        <el-dialog
            v-model="dialogVisible"
            :title="dialogTitle"
            width="min(740px, 94vw)"
            :close-on-click-modal="false"
            :close-on-press-escape="!saving && !importingMarkdown"
            :show-close="!saving && !importingMarkdown"
        >
            <template v-if="mode === 'view' && detail">
                <el-descriptions :column="2" border>
                    <el-descriptions-item label="规则名称">{{
                        detail.rule_name
                    }}</el-descriptions-item>
                    <el-descriptions-item label="编号"
                        >{{ detail.rule_id }}</el-descriptions-item
                    >
                    <el-descriptions-item label="适用企业">{{
                        companyNames(detail.company_ids)
                    }}</el-descriptions-item>
                    <el-descriptions-item label="生效日期">{{
                        detail.effective_from
                    }}</el-descriptions-item>
                    <el-descriptions-item label="来源">{{ detail.source }}</el-descriptions-item>
                    <el-descriptions-item label="状态">{{
                        detail.enabled ? '已启用' : '已停用'
                    }}</el-descriptions-item>
                </el-descriptions>
                <pre class="rule-content">{{ detail.content }}</pre>
            </template>
            <el-form v-else label-position="top" :disabled="saving || importingMarkdown" @submit.prevent="save">
                <el-form-item v-if="mode !== 'edit'" label="Markdown 文件">
                    <el-upload
                        accept=".md"
                        :auto-upload="false"
                        :show-file-list="false"
                        :on-change="importMarkdown"
                    >
                        <el-button :loading="importingMarkdown">上传 Markdown</el-button>
                    </el-upload>
                    <span v-if="markdownName" class="markdown-name">{{ markdownName }}</span>
                </el-form-item>
                <el-form-item label="规则编号" required>
                    <el-input
                        v-model.trim="form.rule_id"
                        maxlength="32"
                        :disabled="mode !== 'create'"
                    />
                </el-form-item>
                <el-form-item label="规则名称" required>
                    <el-input v-model.trim="form.rule_name" maxlength="120" />
                </el-form-item>
                <div class="rule-form-grid">
                    <el-form-item label="适用企业" required>
                        <el-select v-model="form.company_ids" multiple placeholder="选择企业">
                            <el-option
                                v-for="company in writableCompanies"
                                :key="company.id"
                                :label="company.name"
                                :value="company.id"
                            />
                        </el-select>
                    </el-form-item>
                    <el-form-item label="生效日期" required>
                        <el-date-picker
                            v-model="form.effective_from"
                            type="date"
                            value-format="YYYY-MM-DD"
                            placeholder="选择日期"
                        />
                    </el-form-item>
                </div>
                <el-form-item v-if="mode !== 'edit'" label="保存后启用">
                    <el-switch v-model="form.enabled" />
                </el-form-item>
                <el-form-item label="规则正文" required>
                    <el-input
                        v-model="form.content"
                        type="textarea"
                        :rows="9"
                        :maxlength="30000"
                        show-word-limit
                        placeholder="填写适用条件、办理要求和例外情况，支持 Markdown"
                    />
                </el-form-item>
                <el-alert
                    v-if="formError"
                    :title="formError"
                    type="error"
                    :closable="false"
                    show-icon
                />
            </el-form>
            <template #footer>
                <el-button :disabled="saving || importingMarkdown" @click="dialogVisible = false">{{
                    mode === 'view' ? '关闭' : '取消'
                }}</el-button>
                <el-button v-if="mode !== 'view'" type="primary" :loading="saving" :disabled="importingMarkdown" @click="save"
                    >保存并同步</el-button
                >
            </template>
        </el-dialog>
    </el-card>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { getCompanyListApi } from '@/api/company'
import { BUSINESS_PERMISSION } from '@/utils/constants'
import {
    getRuleApi,
    getRuleListApi,
    previewRuleMarkdownApi,
    saveRuleApi,
    syncRulesApi,
    updateRuleStatusApi
} from '@/api/kb'

const maxMarkdownBytes = 256 * 1024
const companies = ref([])
const rules = ref([])
const writableCompanyIds = ref([])
const canSync = ref(false)
const keyword = ref('')
const companyFilter = ref('')
const statusFilter = ref('')
const loading = ref(false)
const busy = ref(false)
const syncing = ref(false)
const saving = ref(false)
const importingMarkdown = ref(false)
const markdownName = ref('')
const errorMessage = ref('')
const formError = ref('')
const dialogVisible = ref(false)
const mode = ref('view')
const detail = ref(null)
const form = ref({})

const writableCompanies = computed(() =>
    companies.value.filter((company) => writableCompanyIds.value.includes(company.id))
)
const filteredRules = computed(() => {
    const term = keyword.value.toLowerCase()
    return rules.value.filter(
        (rule) =>
            (!term ||
                [rule.rule_id, rule.rule_name].some((value) =>
                    value.toLowerCase().includes(term)
                )) &&
            (!companyFilter.value || rule.company_ids.includes(companyFilter.value)) &&
            (!statusFilter.value || rule.enabled === (statusFilter.value === 'enabled'))
    )
})
const dialogTitle = computed(
    () =>
        ({
            view: '规则详情',
            edit: '编辑规则',
            create: '新增规则',
            version: '新增规则版本'
        })[mode.value]
)

const companyNames = (ids) =>
    ids.map((id) => companies.value.find((company) => company.id === id)?.name || id).join('、')

const load = async () => {
    loading.value = true
    errorMessage.value = ''
    try {
        const result = (await getRuleListApi()).data
        rules.value = result.rules
        writableCompanyIds.value = result.writable_company_ids
        canSync.value = result.can_sync
    } catch (error) {
        errorMessage.value = error.message
    } finally {
        loading.value = false
    }
}

const openCreate = () => {
    mode.value = 'create'
    formError.value = ''
    markdownName.value = ''
    form.value = {
        rule_id: '',
        rule_name: '',
        company_ids: [],
        effective_from: '',
        enabled: true,
        content: ''
    }
    dialogVisible.value = true
}

const openRule = async (row, targetMode) => {
    busy.value = true
    try {
        detail.value = (await getRuleApi(row.id)).data
        mode.value = targetMode
        formError.value = ''
        markdownName.value = ''
        form.value = { ...detail.value, company_ids: [...detail.value.company_ids] }
        if (targetMode === 'version') {
            form.value.effective_from = ''
            form.value.enabled = true
        }
        dialogVisible.value = true
    } catch {
        // 请求拦截器已展示错误。
    } finally {
        busy.value = false
    }
}

const importMarkdown = async ({ raw: file }) => {
    if (!file || importingMarkdown.value || saving.value) return
    if (!file.name.toLowerCase().endsWith('.md') || !file.size || file.size > maxMarkdownBytes) {
        formError.value = '请选择非空且不超过 256 KB 的 .md 文件'
        return
    }
    importingMarkdown.value = true
    formError.value = ''
    try {
        let markdown
        try {
            markdown = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
        } catch {
            formError.value = '读取失败，请上传 UTF-8 编码的 Markdown 文件'
            return
        }
        const { data } = await previewRuleMarkdownApi(markdown)
        if (mode.value === 'version' && data.rule_id && data.rule_id !== form.value.rule_id) {
            formError.value = '文件中的规则编号与当前规则不一致'
            return
        }
        Object.assign(form.value, data)
        markdownName.value = file.name
    } catch (error) {
        formError.value = error.message
    } finally {
        importingMarkdown.value = false
    }
}

const save = async () => {
    if (saving.value || importingMarkdown.value) return
    const { rule_id, rule_name, company_ids, effective_from, enabled, content, revision } =
        form.value
    if (
        !rule_id ||
        !rule_name ||
        !company_ids.length ||
        !effective_from ||
        !content.trim()
    ) {
        formError.value = '请填写规则编号、名称、适用企业、生效日期和正文'
        return
    }
    if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/.test(rule_id)) {
        formError.value = '规则编号须以英文字母或数字开头，可使用下划线和连字符'
        return
    }
    const editing = mode.value === 'edit'
    const payload = { rule_name, company_ids, effective_from, content }
    if (editing) Object.assign(payload, { revision })
    else Object.assign(payload, { rule_id, enabled })
    saving.value = true
    formError.value = ''
    try {
        await saveRuleApi(payload, editing ? detail.value.id : undefined)
        dialogVisible.value = false
        ElMessage.success('规则已保存并同步')
        await load()
    } catch (error) {
        formError.value = error.message
    } finally {
        saving.value = false
    }
}

const changeStatus = async (row) => {
    busy.value = true
    const action = row.enabled ? '停用' : '启用'
    try {
        const current = (await getRuleApi(row.id)).data
        if (current.enabled !== row.enabled) {
            await load()
            return
        }
        await ElMessageBox.confirm(
            `确认${action}《${row.rule_name}》（生效日期 ${row.effective_from}）？`,
            `${action}规则`,
            {
                type: 'warning',
                confirmButtonText: action,
                cancelButtonText: '取消'
            }
        )
        await updateRuleStatusApi(row.id, { enabled: !current.enabled, revision: current.revision })
        ElMessage.success(`规则已${action}`)
        await load()
    } catch {
        // 取消无需处理，接口错误由请求拦截器展示。
    } finally {
        busy.value = false
    }
}

const sync = async () => {
    syncing.value = true
    try {
        await syncRulesApi()
        ElMessage.success('知识库索引已同步')
        await load()
    } catch {
        // 请求拦截器已展示错误。
    } finally {
        syncing.value = false
    }
}

onMounted(async () => {
    await Promise.all([
        load(),
        getCompanyListApi(BUSINESS_PERMISSION.rulesRead)
            .then((result) => {
                companies.value = result.data
            })
            .catch(() => {})
    ])
})
</script>

<style scoped>
.page-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    font-weight: 600;
}

.rule-filters {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    margin-bottom: 16px;
}

.rule-filters .el-input {
    width: 250px;
}

.rule-filters .el-select {
    width: 145px;
}

.rule-form-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 16px;
}

.rule-form-grid :deep(.el-date-editor) {
    width: 100%;
}

.markdown-name {
    margin-left: 12px;
    overflow-wrap: anywhere;
}

.rule-content {
    margin: 16px 0 0;
    max-height: 50vh;
    overflow: auto;
    padding: 14px;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    background: var(--workspace-raised);
    border-radius: 6px;
    font: inherit;
    line-height: 1.6;
}
</style>
