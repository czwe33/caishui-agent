<template>
    <el-card v-loading="loading">
        <template #header>用户权限</template>
        <el-table :data="users" row-key="id">
            <el-table-column prop="id" label="账号" min-width="120" />
            <el-table-column prop="name" label="用户名" min-width="120" />
            <el-table-column label="角色" min-width="105">
                <template #default="{ row }">
                    {{ row.role === ROLE_ADMIN ? '管理员' : '普通用户' }}
                </template>
            </el-table-column>
            <el-table-column label="Agent 管理" min-width="110">
                <template #default="{ row }">
                    {{ row.role === ROLE_ADMIN ? '默认开启' : canManageAgents(row) ? '已授权' : '未授权' }}
                </template>
            </el-table-column>
            <el-table-column label="已授权企业" min-width="105">
                <template #default="{ row }">{{ Object.keys(row.permissions).length }}</template>
            </el-table-column>
            <el-table-column label="操作" width="130">
                <template #default="{ row }">
                    <el-button size="small" type="primary" plain @click="openEdit(row)">
                        分配权限
                    </el-button>
                </template>
            </el-table-column>
        </el-table>
    </el-card>

    <el-dialog
        v-model="dialogVisible"
        :title="`分配权限 · ${selectedUser?.name ?? ''}（${selectedUser?.id ?? ''}）`"
        width="min(690px, 94vw)"
        :close-on-click-modal="false"
        :close-on-press-escape="!saving"
        :show-close="!saving"
    >
        <el-form v-if="selectedUser" label-position="top" :disabled="saving">
            <el-form-item label="系统权限">
                <el-checkbox v-model="agentManagement" :disabled="selectedUser.role === ROLE_ADMIN">
                    管理 Agent 和能力
                </el-checkbox>
            </el-form-item>
            <template v-if="companies.length">
                <div class="permission-toolbar">
                    <el-select v-model="companyId" aria-label="企业" placeholder="请选择企业">
                        <el-option v-for="item in companies" :key="item.id" :label="item.name" :value="item.id" />
                    </el-select>
                    <el-select :model-value="undefined" aria-label="权限模板" placeholder="套用权限模板" @change="applyTemplate">
                        <el-option v-for="item in templates" :key="item.label" :label="item.label" :value="item.label" />
                    </el-select>
                </div>
                <template v-if="companyId">
                    <el-form-item v-for="group in groups" :key="group.label" :label="group.label">
                        <el-checkbox-group :model-value="permissions[companyId]" @change="updateSelection">
                            <el-checkbox v-for="item in group.options" v-show="canAssign(item[0])" :key="item[0]" :value="item[0]">{{ item[1] }}</el-checkbox>
                        </el-checkbox-group>
                    </el-form-item>
                </template>
            </template>
            <el-empty v-else description="暂无企业" />
        </el-form>
        <template #footer>
            <el-button :disabled="saving" @click="dialogVisible = false">取消</el-button>
            <el-button type="primary" :loading="saving" :disabled="!hasChanges" @click="save">
                保存
            </el-button>
        </template>
    </el-dialog>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getUserPermissionsApi, updateUserPermissionsApi } from '@/api/user'
import { BUSINESS_PERMISSION as permission, ROLE_ADMIN } from '@/utils/constants'
import { canManageAgents, getCompanyPermissions } from '@/utils/permission'

const users = ref([])
const companies = ref([])
const loading = ref(false)
const saving = ref(false)
const dialogVisible = ref(false)
const selectedUser = ref(null)
const agentManagement = ref(false)
const permissions = ref({})
const companyId = ref('')
const prerequisites = ref({})
const adminOnlyPermissions = ref([])
const canAssign = (code) => selectedUser.value?.role === ROLE_ADMIN || !adminOnlyPermissions.value.includes(code)
const groups = [
    { label: '发票', options: [[permission.invoiceRead, '查看发票'], [permission.invoiceEdit, '修改用途和备注'], [permission.invoiceFollowup, '跟进发票缺项']] },
    { label: '银行流水', options: [[permission.bankRead, '查看流水']] },
    { label: '发票待办', options: [[permission.closeRead, '查看本人待办'], [permission.closeCancel, '取消事项']] },
    { label: '规则知识库', options: [[permission.rulesRead, '查看规则'], [permission.rulesManage, '维护规则']] }
]
const activePermissions = new Set(groups.flatMap(({ options }) => options.map(([code]) => code)))
const templates = [
    { label: '票据会计', values: [permission.invoiceRead, permission.invoiceEdit, permission.invoiceFollowup, permission.bankRead, permission.rulesRead] },
    { label: '只读查询', values: [permission.invoiceRead, permission.bankRead, permission.closeRead, permission.rulesRead] },
    { label: '清空当前业务权限', values: [] }
]

const permissionChanges = computed(() => {
    if (!selectedUser.value) return {}
    return Object.fromEntries(
        Object.entries(permissions.value)
            .filter(([id, value]) => [...value].sort().join() !== [...getCompanyPermissions(selectedUser.value, id)].sort().join())
            .map(([id, value]) => [id, value.length ? value : null])
    )
})
const agentManagementChanged = computed(() => selectedUser.value && selectedUser.value.role !== ROLE_ADMIN &&
    agentManagement.value !== canManageAgents(selectedUser.value))
const hasChanges = computed(() => agentManagementChanged.value || Object.keys(permissionChanges.value).length > 0)

const openEdit = (user) => {
    selectedUser.value = user
    agentManagement.value = canManageAgents(user)
    permissions.value = Object.fromEntries(
        companies.value.map(({ id }) => [id, [...getCompanyPermissions(user, id)]])
    )
    companyId.value = companies.value[0]?.id ?? ''
    dialogVisible.value = true
}

const updateSelection = (value) => {
    const before = new Set(permissions.value[companyId.value])
    const selected = new Set(value)
    for (const code of value) {
        if (!before.has(code)) {
            for (let parent = prerequisites.value[code]; parent; parent = prerequisites.value[parent]) {
                selected.add(parent)
            }
        }
    }
    for (const code of selected) {
        for (let parent = prerequisites.value[code]; parent; parent = prerequisites.value[parent]) {
            if (!selected.has(parent)) {
                selected.delete(code)
                break
            }
        }
    }
    permissions.value[companyId.value] = [...selected]
}

const applyTemplate = (label) => {
    const template = templates.find((item) => item.label === label)
    if (template && companyId.value) {
        const existing = permissions.value[companyId.value].filter((code) => !activePermissions.has(code))
        updateSelection([...existing, ...template.values])
    }
}

const save = async () => {
    if (saving.value || !hasChanges.value) return
    saving.value = true
    try {
        const { data } = await updateUserPermissionsApi(selectedUser.value.id, {
            permissions: permissionChanges.value,
            can_manage_agents: agentManagementChanged.value ? agentManagement.value : undefined
        })
        users.value = users.value.map((user) => (user.id === data.id ? data : user))
        dialogVisible.value = false
        ElMessage.success('权限已保存')
    } catch {
    } finally {
        saving.value = false
    }
}

onMounted(async () => {
    loading.value = true
    try {
        const { data } = await getUserPermissionsApi()
        users.value = data.users
        companies.value = data.companies
        prerequisites.value = data.permission_prerequisites
        adminOnlyPermissions.value = data.admin_only_permissions
    } catch {
    } finally {
        loading.value = false
    }
})
</script>

<style scoped>
.permission-toolbar {
    display: flex;
    gap: 12px;
    margin-bottom: 16px;
}
</style>
