<template>
    <el-card>
        <template #header>待办事项</template>
        <el-form inline class="issue-filters" @submit.prevent>
            <el-form-item label="企业">
                <el-select v-model="filters.companyId" :empty-values="[null, undefined]" value-on-clear="" clearable>
                    <el-option :label="ALL_COMPANIES_LABEL" value="" />
                    <el-option v-for="[id, name] in companies" :key="id" :label="name" :value="id" />
                </el-select>
            </el-form-item>
            <el-form-item label="日期">
                <el-select v-model="filters.month" :empty-values="[null, undefined]" value-on-clear="" clearable>
                    <el-option :label="ALL_PERIODS_LABEL" value="" />
                    <el-option v-for="month in months" :key="month" :label="month" :value="month" />
                </el-select>
            </el-form-item>
            <el-form-item label="状态">
                <el-select v-model="filters.status" :empty-values="[null, undefined]" value-on-clear="" clearable>
                    <el-option label="全部状态" value="" />
                    <el-option v-for="(label, status) in CLOSE_ISSUE_STATUS_LABELS" :key="status" :label="label" :value="status" />
                </el-select>
            </el-form-item>
        </el-form>
        <el-table v-loading="loading" :data="visibleIssues" empty-text="暂无符合条件的事项">
            <el-table-column prop="company_name" label="企业" min-width="105" />
            <el-table-column prop="month" label="日期" width="105" />
            <el-table-column prop="issue.message" label="事项" min-width="220" />
            <el-table-column label="状态" width="95">
                <template #default="{ row }">{{ CLOSE_ISSUE_STATUS_LABELS[row.issue.status] }}</template>
            </el-table-column>
            <el-table-column prop="issue.reason" label="说明" min-width="130" />
            <el-table-column label="操作" width="140">
                <template #default="{ row }">
                    <el-button v-if="row.issue.invoice_no" link type="primary" :disabled="detailLoading" @click="openInvoice(row)">查看发票</el-button>
                    <el-button v-if="row.can_cancel" link type="danger" :disabled="saving" @click="handleCancel(row)">取消</el-button>
                </template>
            </el-table-column>
        </el-table>
    </el-card>
    <InvoiceDialog ref="invoiceDialog" v-model:loading="detailLoading" allow-edit-from-details @saved="load" />
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { cancelIssueApi, listUserIssuesApi } from '@/api/pendingIssue'
import InvoiceDialog from '@/components/InvoiceDialog.vue'
import { ALL_COMPANIES_LABEL, ALL_PERIODS_LABEL, CLOSE_ISSUE_STATUS_LABELS } from '@/utils/constants'
import { getIssueCompanies, getIssueMonths, matchesIssueScope } from '@/utils/pendingIssue'

const issues = ref([])
const filters = reactive({ companyId: '', month: '', status: '' })
const loading = ref(false)
const saving = ref(false)
const invoiceDialog = ref(null)
const detailLoading = ref(false)
const companies = computed(() => getIssueCompanies(issues.value))
const months = computed(() => getIssueMonths(issues.value))
const visibleIssues = computed(() => issues.value.filter((row) =>
    matchesIssueScope(row, filters) && (!filters.status || row.issue.status === filters.status)
))

const load = async () => {
    loading.value = true
    try {
        issues.value = (await listUserIssuesApi()).data
    } catch {
        // 请求层显示权限或连接错误。
    } finally {
        loading.value = false
    }
}

const openInvoice = (row) => {
    return invoiceDialog.value.openInvoice(row.company_id, row.issue.invoice_no, row.company_name)
}

const handleCancel = async (row) => {
    if (saving.value) return
    saving.value = true
    try {
        const { value } = await ElMessageBox.prompt('请输入取消原因', '取消事项', {
            inputValidator: (reason) => {
                const length = reason?.trim().length ?? 0
                return (length > 0 && length <= 200) || '请输入 1 至 200 个字符'
            }
        })
        await cancelIssueApi(row.task_id, row.issue.id, value.trim())
        ElMessage.success('事项已取消')
        await load()
    } catch {
        // 关闭确认框不提交，接口错误由请求层提示。
    } finally {
        saving.value = false
    }
}

onMounted(load)
</script>

<style scoped>
.issue-filters :deep(.el-select) {
    width: 158px;
}
</style>
