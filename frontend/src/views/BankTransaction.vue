<template>
    <div>
        <el-card>
            <template #header>
                <div class="page-header">
                    <span>银行流水</span>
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
                <el-form-item label="月份"
                    ><el-date-picker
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
                <el-form-item label="收支方向">
                    <el-select
                        v-model="params.direction"
                        aria-label="收支方向"
                        :disabled="loading || initializing"
                        @change="handleSearch"
                    >
                        <el-option label="全部" value="" /><el-option
                            label="收入"
                            value="收入"
                        /><el-option label="支出" value="支出" />
                    </el-select>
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
                <p class="business-hint">
                    以上汇总按当前企业和月份范围统计，不受下方流水收支方向筛选影响。
                </p>
                <el-table
                    :data="tableData"
                    v-loading="loading || initializing"
                    :empty-text="
                        errorMessage ? '查询未完成，请查看错误信息' : '当前条件下没有银行流水'
                    "
                    max-height="460"
                >
                    <el-table-column prop="company_id" label="企业编号" width="95" />
                    <el-table-column prop="transaction_no" label="流水编号" width="95" />
                    <el-table-column prop="transaction_date" label="交易日期" width="115" />
                    <el-table-column label="收支方向" width="100"
                        ><template #default="{ row }"
                            ><el-tag :type="row.direction === '收入' ? 'success' : 'warning'">{{
                                row.direction
                            }}</el-tag></template
                        ></el-table-column
                    >
                    <el-table-column label="金额（元）" width="150" align="right"
                        ><template #default="{ row }">{{
                            formatAmount(row.amount)
                        }}</template></el-table-column
                    >
                    <el-table-column
                        prop="counterparty_name"
                        label="对方名称"
                        min-width="150"
                        show-overflow-tooltip
                    />
                    <el-table-column label="备注" min-width="190" show-overflow-tooltip
                        ><template #default="{ row }">{{
                            displayText(row.remark)
                        }}</template></el-table-column
                    >
                    <el-table-column label="操作" fixed="right" width="90"
                        ><template #default="{ row }"
                            ><el-button
                                size="small"
                                plain
                                type="primary"
                                :aria-label="`查看流水${row.transaction_no}`"
                                :disabled="detailLoading"
                                @click="openDetail(row)"
                                >详情</el-button
                            ></template
                        ></el-table-column
                    >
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
        <el-dialog v-model="dialogVisible" title="银行流水详情" width="min(650px, 94vw)">
            <el-descriptions v-if="detail" :column="2" border>
                <el-descriptions-item label="企业"
                    >{{ findCompanyName(detail.company_id) }}（{{
                        detail.company_id
                    }}）</el-descriptions-item
                >
                <el-descriptions-item label="流水编号">{{
                    detail.transaction_no
                }}</el-descriptions-item>
                <el-descriptions-item label="交易日期">{{
                    detail.transaction_date
                }}</el-descriptions-item>
                <el-descriptions-item label="收支方向">{{ detail.direction }}</el-descriptions-item>
                <el-descriptions-item label="金额"
                    >{{ formatAmount(detail.amount) }} 元</el-descriptions-item
                >
                <el-descriptions-item label="对方名称">{{
                    detail.counterparty_name
                }}</el-descriptions-item>
                <el-descriptions-item label="备注" :span="2">{{
                    displayText(detail.remark)
                }}</el-descriptions-item>
            </el-descriptions>
            <template #footer><el-button @click="dialogVisible = false">关闭</el-button></template>
        </el-dialog>
    </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { Search } from '@element-plus/icons-vue'
import AmountSummary from '@/components/AmountSummary.vue'
import { getCurrentUserApi } from '@/api/user'
import { getCompanyListApi } from '@/api/company'
import { ALL_COMPANIES_LABEL, ALL_PERIODS_LABEL, BUSINESS_PERMISSION } from '@/utils/constants'
import { getBankTransactionApi, getBankTransactionPageList } from '@/api/bankTransaction'
import { getAmountSummaryApi } from '@/api/summary'
import { displayText, formatAmount, MONTH_FILTER_SHORTCUTS } from '@/utils/business'

const params = reactive({ company_id: '', month: '', direction: '', page: 1, page_size: 10 })
const companies = ref([])
const currentUser = ref(null)
const tableData = ref([])
const total = ref(0)
const summary = ref(null)
const resultScope = ref(null)
const initializing = ref(true)
const loading = ref(false)
const errorMessage = ref('')
const detail = ref(null)
const detailLoading = ref(false)
const dialogVisible = ref(false)
let requestId = 0
const findCompanyName = (id) =>
    id ? companies.value.find((item) => item.id === id)?.name || id : ALL_COMPANIES_LABEL
const filtersChanged = computed(
    () =>
        resultScope.value &&
        (resultScope.value.company_id !== params.company_id ||
            resultScope.value.month !== (params.month || '') ||
            (resultScope.value.direction || '') !== params.direction)
)

const load = async () => {
    const id = ++requestId
    tableData.value = []
    // 加载期间保留总数，避免分页组件把第二页自动重置到第一页。
    summary.value = null
    resultScope.value = null
    errorMessage.value = ''
    loading.value = true
    const scope = {
        company_id: params.company_id,
        month: params.month || '',
        direction: params.direction
    }
    const query = {
        ...params,
        company_id: scope.company_id || undefined,
        month: scope.month || undefined,
        direction: scope.direction || undefined
    }
    try {
        const [pageResult, summaryResult] = await Promise.all([
            getBankTransactionPageList(query),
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
const openDetail = async (row) => {
    if (detailLoading.value) return
    detailLoading.value = true
    try {
        detail.value = (await getBankTransactionApi(row.company_id, row.transaction_no)).data
        dialogVisible.value = true
    } catch {
    } finally {
        detailLoading.value = false
    }
}
onMounted(async () => {
    try {
        const [userResult, companyResult] = await Promise.all([
            getCurrentUserApi(),
            getCompanyListApi(BUSINESS_PERMISSION.bankRead)
        ])
        currentUser.value = userResult.data
        companies.value = companyResult.data
        if (companies.value.length) await load()
    } catch (error) {
        errorMessage.value = error.message
    } finally {
        initializing.value = false
    }
})
</script>
