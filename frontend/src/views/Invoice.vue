<template>
    <div>
        <el-card>
            <template #header>
                <div class="page-header">
                    <span>发票资料</span>
                </div>
            </template>
            <el-form inline class="business-filters" @submit.prevent="handleSearch">
                <el-form-item label="企业">
                    <el-select
                        v-model="params.company_id"
                        aria-label="查询企业"
                        :placeholder="ALL_COMPANIES_LABEL"
                        :empty-values="[null, undefined]"
                        :disabled="loading || initializing"
                        @change="handleSearch"
                    >
                        <el-option :label="ALL_COMPANIES_LABEL" value="" />
                        <el-option
                            v-for="item in companies"
                            :key="item.id"
                            :label="`${item.name}（${item.id}）`"
                            :value="item.id"
                        />
                    </el-select>
                </el-form-item>
                <el-form-item label="月份">
                    <el-date-picker
                        v-model="params.month"
                        type="month"
                        value-format="YYYY-MM"
                        aria-label="查询月份"
                        :placeholder="ALL_PERIODS_LABEL"
                        :shortcuts="MONTH_FILTER_SHORTCUTS"
                        clearable
                        :disabled="loading || initializing"
                        @change="handleSearch"
                    />
                </el-form-item>
                <el-form-item
                    ><el-button
                        type="primary"
                        :icon="Search"
                        :loading="loading"
                        :disabled="initializing"
                        @click="handleSearch"
                        >查询</el-button
                    ></el-form-item
                >
            </el-form>
            <el-alert
                v-if="errorMessage"
                :title="errorMessage"
                type="error"
                :closable="false"
                show-icon
                class="business-alert"
            />
            <el-empty
                v-if="!initializing && !companies.length && !errorMessage"
                description="当前没有可访问的企业"
            />
            <template v-else>
                <p v-if="filtersChanged" class="business-hint">
                    筛选条件已变化，请点击查询更新结果。
                </p>
                <AmountSummary :data="summary" :loading="loading" />
                <el-table
                    :data="tableData"
                    v-loading="loading || initializing"
                    :empty-text="
                        errorMessage ? '查询未完成，请查看错误信息' : '当前条件下没有发票记录'
                    "
                    max-height="460"
                >
                    <el-table-column prop="company_id" label="企业编号" width="80" />
                    <el-table-column prop="invoice_no" label="发票编号" width="80" />
                    <el-table-column prop="invoice_date" label="开票日期" width="105" />
                    <el-table-column
                        prop="seller_name"
                        label="销售方"
                        min-width="105"
                        show-overflow-tooltip
                    />
                    <el-table-column
                        prop="item_name"
                        label="项目名称"
                        min-width="105"
                        show-overflow-tooltip
                    />
                    <el-table-column label="价税合计（元）" width="130" align="right"
                        ><template #default="{ row }">{{
                            formatAmount(row.total_amount)
                        }}</template></el-table-column
                    >
                    <el-table-column label="用途" min-width="105" show-overflow-tooltip
                        ><template #default="{ row }"
                            ><span :class="{ 'empty-value': !row.purpose?.trim() }">{{
                                displayText(row.purpose)
                            }}</span></template
                        ></el-table-column
                    >
                    <el-table-column label="备注" min-width="105" show-overflow-tooltip
                        ><template #default="{ row }">{{
                            displayText(row.remark)
                        }}</template></el-table-column
                    >
                    <el-table-column label="操作" fixed="right" :width="canWrite ? 160 : 90">
                        <template #default="{ row }">
                            <el-button
                                size="small"
                                plain
                                type="primary"
                                :aria-label="`查看${row.invoice_no}`"
                                :disabled="detailLoading"
                                @click="openInvoice(row, false)"
                                >详情</el-button
                            >
                            <el-button
                                v-if="canEditInvoice(row.company_id)"
                                size="small"
                                type="primary"
                                :aria-label="`编辑${row.invoice_no}用途备注`"
                                :disabled="detailLoading"
                                @click="openInvoice(row, true)"
                                >编辑</el-button
                            >
                        </template>
                    </el-table-column>
                </el-table>
                <div class="business-pagination">
                    <el-pagination
                        v-model:current-page="params.page"
                        v-model:page-size="params.page_size"
                        :total="total"
                        :page-sizes="[10, 20, 50]"
                        :disabled="loading"
                        background
                        layout="total, sizes, prev, pager, next"
                        @current-change="load"
                        @size-change="handleSearch"
                    />
                </div>
            </template>
        </el-card>
        <InvoiceDialog ref="invoiceDialog" v-model:loading="detailLoading" @saved="load" />
    </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { Search } from '@element-plus/icons-vue'
import AmountSummary from '@/components/AmountSummary.vue'
import InvoiceDialog from '@/components/InvoiceDialog.vue'
import { getCurrentUserApi } from '@/api/user'
import { getCompanyListApi } from '@/api/company'
import { ALL_COMPANIES_LABEL, ALL_PERIODS_LABEL, BUSINESS_PERMISSION } from '@/utils/constants'
import { hasCompanyPermission } from '@/utils/permission'
import { getInvoicePageList } from '@/api/invoice'
import { getAmountSummaryApi } from '@/api/summary'
import { displayText, formatAmount, MONTH_FILTER_SHORTCUTS } from '@/utils/business'
import { useUser } from '@/utils/user'

const params = reactive({ company_id: '', month: '', page: 1, page_size: 10 })
const route = useRoute()
const companies = ref([])
const { userInfo, updateUser } = useUser()
const tableData = ref([])
const total = ref(0)
const summary = ref(null)
const resultScope = ref(null)
const initializing = ref(true)
const loading = ref(false)
const errorMessage = ref('')
const invoiceDialog = ref(null)
const detailLoading = ref(false)
let requestId = 0

const filtersChanged = computed(
    () =>
        resultScope.value &&
        (resultScope.value.company_id !== params.company_id ||
            resultScope.value.month !== (params.month || ''))
)
const canEditInvoice = (companyId) => hasCompanyPermission(userInfo.value, companyId, BUSINESS_PERMISSION.invoiceEdit)
const canWrite = computed(() =>
    params.company_id
        ? canEditInvoice(params.company_id)
        : companies.value.some((item) => canEditInvoice(item.id))
)

const load = async () => {
    const id = ++requestId
    tableData.value = []
    // 加载期间保留总数，避免分页组件把第二页自动重置到第一页。
    summary.value = null
    resultScope.value = null
    errorMessage.value = ''
    loading.value = true
    const scope = { company_id: params.company_id, month: params.month || '' }
    const query = {
        ...params,
        company_id: scope.company_id || undefined,
        month: scope.month || undefined
    }
    try {
        const [pageResult, summaryResult] = await Promise.all([
            getInvoicePageList(query),
            getAmountSummaryApi({ company_id: query.company_id, month: query.month })
        ])
        if (id !== requestId) return
        tableData.value = pageResult.data.list
        total.value = pageResult.data.total
        summary.value = summaryResult.data
        resultScope.value = scope
    } catch (error) {
        if (id === requestId) {
            errorMessage.value = error.message
            total.value = 0
        }
    } finally {
        if (id === requestId) loading.value = false
    }
}

const handleSearch = () => {
    params.page = 1
    return load()
}

const openInvoice = (row, edit) => {
    const companyName = companies.value.find((item) => item.id === row.company_id)?.name
    return invoiceDialog.value.openInvoice(row.company_id, row.invoice_no, companyName, edit)
}

onMounted(async () => {
    try {
        const [userResult, companyResult] = await Promise.all([
            getCurrentUserApi(),
            getCompanyListApi(BUSINESS_PERMISSION.invoiceRead)
        ])
        updateUser(userResult.data)
        companies.value = companyResult.data
        const { company_id: companyId, month, invoice_no: invoiceNo } = route.query
        if (typeof companyId === 'string' && companies.value.some((company) => company.id === companyId)) {
            params.company_id = companyId
            if (typeof month === 'string' && /^\d{4}-(0[1-9]|1[0-2])$/.test(month)) params.month = month
            if (typeof invoiceNo === 'string' && invoiceNo) {
                await openInvoice({ company_id: companyId, invoice_no: invoiceNo }, true)
            }
        }
        if (companies.value.length) await load()
    } catch (error) {
        errorMessage.value = error.message
    } finally {
        initializing.value = false
    }
})
</script>
