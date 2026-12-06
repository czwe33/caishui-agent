<template>
    <el-dialog
        v-model="dialogVisible"
        :title="editing ? '编辑发票用途和备注' : '发票详情'"
        width="min(680px, 94vw)"
        :close-on-click-modal="false"
        :close-on-press-escape="!saving"
        :show-close="!saving"
    >
        <template v-if="detail">
            <el-descriptions :column="2" border class="business-details">
                <el-descriptions-item label="企业">
                    {{ companyName ? `${companyName}（${detail.company_id}）` : detail.company_id }}
                </el-descriptions-item>
                <el-descriptions-item label="发票编号">{{ detail.invoice_no }}</el-descriptions-item>
                <el-descriptions-item label="开票日期">{{ detail.invoice_date }}</el-descriptions-item>
                <el-descriptions-item label="价税合计">{{ formatAmount(detail.total_amount) }} 元</el-descriptions-item>
                <el-descriptions-item label="销售方" :span="2">{{ detail.seller_name }}</el-descriptions-item>
                <el-descriptions-item label="项目名称" :span="2">{{ detail.item_name }}</el-descriptions-item>
            </el-descriptions>
            <el-form v-if="editing" :model="form" label-width="65px" class="invoice-edit-form">
                <el-form-item label="用途">
                    <el-input
                        v-model="form.purpose"
                        type="textarea"
                        :rows="3"
                        :maxlength="500"
                        show-word-limit
                        :disabled="saving"
                        aria-label="发票用途"
                        placeholder="填写实际用途，留空可清空原内容"
                    />
                </el-form-item>
                <el-form-item label="备注">
                    <el-input
                        v-model="form.remark"
                        type="textarea"
                        :rows="3"
                        :maxlength="500"
                        show-word-limit
                        :disabled="saving"
                        aria-label="发票备注"
                        placeholder="填写备注，留空可清空原内容"
                    />
                </el-form-item>
                <el-alert v-if="saveError" :title="saveError" type="error" :closable="false" show-icon />
            </el-form>
            <el-descriptions v-else :column="1" border>
                <el-descriptions-item label="用途">{{ displayText(detail.purpose) }}</el-descriptions-item>
                <el-descriptions-item label="备注">{{ displayText(detail.remark) }}</el-descriptions-item>
            </el-descriptions>
        </template>
        <template #footer>
            <el-button :disabled="saving" @click="dialogVisible = false">
                {{ editing ? '取消' : '关闭' }}
            </el-button>
            <el-button
                v-if="editing"
                type="primary"
                :loading="saving"
                :disabled="!hasChanges || !canEdit"
                @click="handleSave"
            >保存</el-button>
            <el-button v-else-if="allowEditFromDetails && canEdit" type="primary" @click="editing = true">
                编辑用途和备注
            </el-button>
        </template>
    </el-dialog>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getInvoiceApi, updateInvoiceApi } from '@/api/invoice'
import { getCurrentUserApi } from '@/api/user'
import { buildInvoiceChanges, displayText, formatAmount } from '@/utils/business'
import { BUSINESS_PERMISSION } from '@/utils/constants'
import { hasCompanyPermission } from '@/utils/permission'
import { useUser } from '@/utils/user'

defineProps({ allowEditFromDetails: Boolean })
const emit = defineEmits(['saved'])
const loading = defineModel('loading', { type: Boolean, required: true })
const { userInfo, updateUser } = useUser()
const detail = ref(null)
const companyName = ref('')
const dialogVisible = ref(false)
const editing = ref(false)
const saving = ref(false)
const saveError = ref('')
const form = reactive({ purpose: '', remark: '' })
const canEdit = computed(() =>
    hasCompanyPermission(userInfo.value, detail.value?.company_id, BUSINESS_PERMISSION.invoiceEdit)
)
const hasChanges = computed(() =>
    detail.value && Object.keys(buildInvoiceChanges(detail.value, form)).length > 0
)

const openInvoice = async (companyId, invoiceNo, name, edit = false) => {
    if (loading.value || saving.value) return
    loading.value = true
    saveError.value = ''
    try {
        const { data } = await getInvoiceApi(companyId, invoiceNo)
        detail.value = data
        companyName.value = name
        form.purpose = data.purpose ?? ''
        form.remark = data.remark ?? ''
        editing.value = edit && canEdit.value
        dialogVisible.value = true
    } catch {
        // 请求层显示权限或连接错误。
    } finally {
        loading.value = false
    }
}

const handleSave = async () => {
    if (saving.value || !canEdit.value || !hasChanges.value) return
    saving.value = true
    saveError.value = ''
    const target = detail.value
    try {
        await updateInvoiceApi(target.company_id, target.invoice_no, buildInvoiceChanges(target, form))
        dialogVisible.value = false
        ElMessage.success('已保存并核验')
        emit('saved')
    } catch (error) {
        saveError.value = error.message
        if (error.code === 403) {
            try {
                updateUser((await getCurrentUserApi()).data)
            } catch {}
        }
    } finally {
        saving.value = false
    }
}

defineExpose({ openInvoice })
</script>

<style scoped>
.invoice-edit-form {
    margin-top: 20px;
}
</style>
