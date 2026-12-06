<template>
    <el-card>
        <template #header>
            <div class="page-header">
                <span>Agent 管理</span>
                <div>
                    <el-button v-if="creationAgent" @click="openCreationChat">{{ creationAgent.name }}</el-button>
                    <el-button type="primary" @click="tab === 'agents' ? editAgent() : editCapability()">新增{{ tab === 'agents' ? ' Agent' : '能力' }}</el-button>
                </div>
            </div>
        </template>
        <el-tabs v-model="tab" v-loading="loading">
            <el-tab-pane label="Agent" name="agents">
                <el-table :data="agents">
                    <el-table-column prop="id" label="编号" min-width="110" show-overflow-tooltip />
                    <el-table-column prop="name" label="名称" min-width="125" />
                    <el-table-column prop="description" label="职责" min-width="210" />
                    <el-table-column prop="model_profile" label="模型" min-width="90" />
                    <el-table-column label="状态" width="90">
                        <template #default="{ row }">{{ row.enabled ? '已启用' : '已停用' }}</template>
                    </el-table-column>
                    <el-table-column label="操作" width="230">
                        <template #default="{ row }">
                            <el-button type="primary" link @click="showPreview(row)">详情</el-button>
                            <el-button type="primary" link @click="editAgent(row)">编辑</el-button>
                            <el-button type="primary" link @click="showRevisions(row)">版本</el-button>
                            <el-button type="primary" link :disabled="saving" @click="changeStatus(row)">{{ row.enabled ? '停用' : '启用' }}</el-button>
                        </template>
                    </el-table-column>
                </el-table>
            </el-tab-pane>
            <el-tab-pane label="能力" name="capabilities">
                <el-table :data="capabilities">
                    <el-table-column prop="name" label="名称" min-width="160" />
                    <el-table-column label="类别" min-width="135">
                        <template #default="{ row }">{{ row.tool_group ? `工具 · ${row.tool_group}` : kinds[row.kind] }}</template>
                    </el-table-column>
                    <el-table-column prop="id" label="编号" min-width="160" show-overflow-tooltip />
                    <el-table-column label="使用数" width="85">
                        <template #default="{ row }">{{ usage(row.id) }}</template>
                    </el-table-column>
                    <el-table-column label="状态" width="90">
                        <template #default="{ row }">{{ row.enabled ? '已启用' : '已停用' }}</template>
                    </el-table-column>
                    <el-table-column label="操作" width="230">
                        <template #default="{ row }">
                            <el-button v-if="row.kind !== 'tool' && !row.config.all_applicable" type="primary" link @click="editCapability(row)">编辑</el-button>
                            <el-button type="primary" link :disabled="saving" @click="changeStatus(row)">{{ row.enabled ? '停用' : '启用' }}</el-button>
                            <el-button type="primary" link @click="showRevisions(row)">版本</el-button>
                            <el-button type="primary" link @click="showImpact(row)">影响范围</el-button>
                        </template>
                    </el-table-column>
                </el-table>
            </el-tab-pane>
        </el-tabs>
    </el-card>

    <el-dialog v-model="agentEditor" :title="editingId ? '编辑 Agent' : '新增 Agent'" width="min(600px, 94vw)">
        <el-form label-width="102px">
            <el-form-item v-if="draftNotes.length" label="草稿说明"><ul class="draft-notes"><li v-for="(note, index) in draftNotes" :key="index">{{ note }}</li></ul></el-form-item>
            <el-form-item label="名称" required><el-input v-model.trim="agent.name" maxlength="80" /></el-form-item>
            <el-form-item label="职责描述" required>
                <el-input v-model.trim="agent.description" type="textarea" maxlength="500" placeholder="说明何时应调用这个 Agent" />
            </el-form-item>
            <el-form-item label="系统提示词"><el-input v-model.trim="agent.system_prompt" type="textarea" :rows="4" maxlength="6000" /></el-form-item>
            <el-form-item label="模型档位">
                <el-select v-model="agent.model_profile"><el-option v-for="item in models" :key="item" :value="item" /></el-select>
            </el-form-item>
            <el-form-item label="模型温度">
                <el-input-number v-model="agent.temperature" :min="0" :max="2" :step="0.1" :precision="2" :controls="false" placeholder="继承默认值" />
            </el-form-item>
            <el-form-item label="工具调用预算">
                <el-input-number v-model="agent.max_tool_calls" :min="0" :max="100" :precision="0" :controls="false" placeholder="继承默认值" />
            </el-form-item>
            <el-form-item label="图执行步数上限">
                <el-input-number v-model="agent.recursion_limit" :min="12" :max="500" :precision="0" :controls="false" placeholder="继承默认值" />
            </el-form-item>
            <el-form-item label="只读重试次数">
                <el-input-number v-model="agent.read_max_retries" :min="0" :max="5" :precision="0" :controls="false" placeholder="继承默认值" />
            </el-form-item>
            <el-form-item label="知识库检索">
                <el-select v-model="agent.kb_search_strategy" placeholder="继承系统默认">
                    <el-option label="继承系统默认" value="" />
                    <el-option v-for="(label, value) in KB_SEARCH_STRATEGY_LABELS" :key="value" :label="label" :value="value" />
                </el-select>
            </el-form-item>
            <el-form-item v-if="!editingAuthor" label="绑定能力">
                <el-select v-model="agent.capability_ids" filterable multiple placeholder="选择工具、Skill 或知识">
                    <el-option-group v-for="group in capabilityGroups" :key="group.label" :label="group.label">
                        <el-option v-for="item in group.items" :key="item.id"
                            :value="item.id" :label="item.name + (item.enabled ? '' : '（已停用）')" />
                    </el-option-group>
                </el-select>
            </el-form-item>
            <el-form-item v-if="!editingAuthor" label="可分派成员">
                <el-select v-model="agent.delegate_ids" filterable multiple placeholder="选择可调用的专业 Agent">
                    <el-option v-for="item in agents.filter((entry) => entry.id !== editingId)" :key="item.id"
                        :value="item.id" :label="item.name + ' · ' + item.id" />
                </el-select>
            </el-form-item>
            <el-form-item label="运行设置">
                <el-space wrap>
                    <el-checkbox v-model="agent.enabled">启用</el-checkbox>
                    <el-checkbox v-model="agent.read_only" :disabled="editingAuthor">只读</el-checkbox>
                    <el-checkbox v-model="agent.admin_only">仅管理员使用</el-checkbox>
                </el-space>
            </el-form-item>
            <el-form-item v-if="!editingId" label="聊天调用">
                <el-checkbox v-model="attachToDefault">加入财税助手，启用后可在聊天中 @</el-checkbox>
            </el-form-item>
        </el-form>
        <template #footer>
            <el-button @click="agentEditor = false">取消</el-button>
            <el-button :disabled="!agent.name || !agent.description" @click="showPreview()">预览配置</el-button>
            <el-button type="primary" :loading="saving" :disabled="!agent.name || !agent.description" @click="saveAgent">保存</el-button>
        </template>
    </el-dialog>

    <el-dialog v-model="capabilityEditor" :title="editingId ? '编辑能力' : '新增能力'" width="min(600px, 94vw)">
        <el-form label-width="102px">
            <el-form-item v-if="draftNotes.length" label="草稿说明"><ul class="draft-notes"><li v-for="(note, index) in draftNotes" :key="index">{{ note }}</li></ul></el-form-item>
            <el-form-item label="类别">
                <el-select v-model="capability.kind" :disabled="Boolean(editingId)">
                    <el-option label="Skill" value="skill" />
                    <el-option label="知识" value="knowledge" />
                </el-select>
            </el-form-item>
            <el-form-item label="名称" required><el-input v-model.trim="capability.name" maxlength="80" /></el-form-item>
            <template v-if="capability.kind === 'skill'">
                <el-form-item label="办理指引" required>
                    <el-input v-model.trim="capability.instructions" type="textarea" :rows="4" maxlength="4000" />
                </el-form-item>
                <el-form-item label="引用工具">
                    <el-select v-model="capability.tool_ids" multiple filterable placeholder="按业务分类选择工具">
                        <el-option-group v-for="group in toolGroups" :key="group.label" :label="group.label">
                            <el-option v-for="item in group.items" :key="item.id" :value="item.id"
                                :label="item.name + (item.enabled ? '' : '（已停用）')" />
                        </el-option-group>
                    </el-select>
                </el-form-item>
            </template>
            <el-form-item v-else label="规则编号" required>
                <el-input v-model.trim="capability.ruleText" placeholder="例如 R002、R003，用逗号或换行分隔" />
            </el-form-item>
            <el-form-item label="状态"><el-checkbox v-model="capability.enabled">启用</el-checkbox></el-form-item>
            <el-form-item v-if="!editingId && capability.kind === 'skill'" label="聊天调用">
                <el-checkbox v-model="attachToDefault">加入财税助手，启用后可在聊天中 @</el-checkbox>
            </el-form-item>
        </el-form>
        <template #footer>
            <el-button @click="capabilityEditor = false">取消</el-button>
            <el-button type="primary" :loading="saving" :disabled="!capability.name || !(capability.kind === 'skill' ? capability.instructions : capability.ruleText)" @click="saveCapability">保存</el-button>
        </template>
    </el-dialog>
    <el-dialog v-model="revisionEditor" :title="revisionTitle" width="min(650px, 94vw)">
        <el-table :data="revisions" v-loading="revisionLoading">
            <el-table-column prop="name" label="名称" width="135" />
            <el-table-column label="状态" width="80">
                <template #default="{ row }">{{ row.enabled ? '启用' : '停用' }}</template>
            </el-table-column>
            <el-table-column label="配置">
                <template #default="{ row }"><pre class="revision-config">{{ JSON.stringify(row.config, null, 2) }}</pre></template>
            </el-table-column>
        </el-table>
    </el-dialog>

    <el-dialog v-model="previewVisible" :title="previewTitle" width="min(850px, 94vw)">
        <div v-loading="previewLoading" class="inspection-content">
            <el-radio-group v-model="previewDelegated" size="small" @change="loadPreview">
                <el-radio-button :value="false">直接聊天</el-radio-button>
                <el-radio-button :value="true">作为子 Agent</el-radio-button>
            </el-radio-group>
            <template v-if="preview">
                <el-descriptions :column="2" class="preview-config">
                    <el-descriptions-item label="模型">
                        {{ preview.configuration.model_profile }} · {{ preview.model_name || '尚未配置' }}
                    </el-descriptions-item>
                    <el-descriptions-item label="状态">{{ preview.configuration.enabled ? '已启用' : '已停用' }}</el-descriptions-item>
                    <el-descriptions-item label="可使用账号">{{ preview.configuration.admin_only ? '仅管理员' : '登录用户' }}</el-descriptions-item>
                    <el-descriptions-item label="可分派成员">{{ preview.members.map((item) => item.name).join('、') || '无' }}</el-descriptions-item>
                    <el-descriptions-item label="规则范围">{{ preview.rule_ids?.join('、') || (preview.rule_ids === null ? '适用财税规则' : '无') }}</el-descriptions-item>
                    <el-descriptions-item label="生效的 Skill">{{ preview.skills.map((item) => item.name).join('、') || '无' }}</el-descriptions-item>
                </el-descriptions>
                <p class="inspection-note">模型温度 {{ preview.temperature }} · 工具预算 {{ preview.max_tool_calls }} 次 · 图执行上限 {{ preview.recursion_limit }} 步 · 只读重试 {{ preview.read_max_retries }} 次 · 知识库 {{ KB_SEARCH_STRATEGY_LABELS[preview.kb_search_strategy] }}</p>
                <h4>系统提示词</h4>
                <pre class="revision-config prompt-preview">{{ preview.system_prompt }}</pre>
                <h4>可装配的工具</h4>
                <el-table :data="preview.tools" :max-height="240" empty-text="当前配置没有可装配的工具">
                    <el-table-column prop="name" label="工具" min-width="150" />
                    <el-table-column prop="group" label="分类" min-width="100" />
                    <el-table-column label="使用条件" min-width="250">
                        <template #default="{ row }">
                            {{ [row.requires_attachment ? '会话内有可用附件' : '', row.permissions.join('、'), row.permission_scope].filter(Boolean).join(' · ') || '使用当前会话授权' }}
                        </template>
                    </el-table-column>
                </el-table>
                <ul v-if="Object.keys(preview.unavailable_capabilities).length || Object.keys(preview.unavailable_tools).length" class="inspection-list">
                    <li v-for="(reason, id) in { ...preview.unavailable_capabilities, ...preview.unavailable_tools }" :key="id">
                        {{ capabilityName(id) }} · {{ reason }}
                    </li>
                </ul>
                <p class="inspection-note">预览显示此配置可装配的内容。会话原文、附件和企业权限会在运行时加入。</p>
            </template>
        </div>
        <template #footer>
            <el-button v-if="previewSource?.id" @click="showImpact(previewSource)">查看影响范围</el-button>
            <el-button @click="previewVisible = false">关闭</el-button>
        </template>
    </el-dialog>

    <el-dialog v-model="impactVisible" :title="impactTitle" width="min(720px, 94vw)">
        <div v-loading="impactLoading" class="inspection-content">
            <template v-if="impact">
                <el-descriptions :column="3" border>
                    <el-descriptions-item label="运行中会话">{{ impact.running_sessions }}</el-descriptions-item>
                    <el-descriptions-item label="已暂停会话">{{ impact.paused_sessions }}</el-descriptions-item>
                    <el-descriptions-item label="关联未完成待办">{{ impact.pending_tasks }}</el-descriptions-item>
                </el-descriptions>
                <el-table :data="impact.agents" :max-height="255" empty-text="当前没有绑定该能力的 Agent">
                    <el-table-column prop="name" label="关联 Agent" min-width="135" />
                    <el-table-column label="状态" width="90">
                        <template #default="{ row }">{{ row.enabled ? '已启用' : '已停用' }}</template>
                    </el-table-column>
                    <el-table-column label="关联方式" min-width="210">
                        <template #default="{ row }">{{ row.reasons.join('、') }}</template>
                    </el-table-column>
                </el-table>
                <ul v-if="impact.own_sessions.length || impact.own_tasks.length" class="inspection-list">
                    <li v-for="session in impact.own_sessions" :key="session.id">
                        {{ session.status === 'paused' ? '已暂停' : '运行中' }} ·
                        <router-link :to="{ name: 'AIChat', query: { session: session.id } }">查看我的会话 {{ session.id.slice(0, 8) }}</router-link>
                    </li>
                    <li v-for="task in impact.own_tasks" :key="task.id">我的待办 · {{ task.company_id }} · {{ task.month }} · {{ task.id.slice(0, 8) }}</li>
                </ul>
                <p class="inspection-note">其他用户的会话和待办仅计入总数。</p>
            </template>
        </div>
    </el-dialog>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
    changeAgentStatusApi, changeCapabilityStatusApi, getAgentImpactApi, getAgentModelsApi, getAgentPreviewApi,
    getAgentRevisionsApi, getAgentsApi, getCapabilitiesApi, getCapabilityRevisionsApi, getConfigDraftApi, previewAgentDraftApi,
    saveAgentApi, saveCapabilityApi
} from '@/api/agent'
import { KB_SEARCH_STRATEGY_LABELS, ROLE_ADMIN } from '@/utils/constants'
import { useUser } from '@/utils/user'

const route = useRoute()
const router = useRouter()
const { userInfo } = useUser()
const kinds = { tool: '工具', skill: 'Skill', knowledge: '知识' }
const creationAgents = { agents: 'A091', capabilities: 'A090' }
const tab = ref('agents')
const agents = ref([])
const capabilities = ref([])
const toolGroups = computed(() => {
    const groups = new Map()
    for (const item of capabilities.value) {
        if (item.kind !== 'tool') continue
        const label = item.tool_group || '通用工具'
        if (!groups.has(label)) groups.set(label, [])
        groups.get(label).push(item)
    }
    return Array.from(groups, ([label, items]) => ({ label, items }))
})
const capabilityGroups = computed(() => [
    ...toolGroups.value,
    { label: kinds.skill, items: capabilities.value.filter((item) => item.kind === 'skill') },
    { label: kinds.knowledge, items: capabilities.value.filter((item) => item.kind === 'knowledge') }
].filter((group) => group.items.length))
const models = ref([])
const loading = ref(false)
const saving = ref(false)
const agentEditor = ref(false)
const capabilityEditor = ref(false)
const editingId = ref(null)
const attachToDefault = ref(true)
const draftNotes = ref([])
const editingAuthor = computed(() => Object.values(creationAgents).includes(editingId.value))
const creationAgent = computed(() => agents.value.find((item) => item.id === creationAgents[tab.value] && item.enabled &&
    (!item.admin_only || userInfo.value?.role === ROLE_ADMIN)))
const agent = reactive({})
const capability = reactive({})
const revisionEditor = ref(false)
const revisionTitle = ref('')
const revisionLoading = ref(false)
const revisions = ref([])
const previewVisible = ref(false)
const previewTitle = ref('')
const previewLoading = ref(false)
const previewSource = ref(null)
const previewDelegated = ref(false)
const preview = ref(null)
const impactVisible = ref(false)
const impactTitle = ref('')
const impactLoading = ref(false)
const impact = ref(null)
let revisionRequest = 0
let previewRequest = 0
let impactRequest = 0

const load = async () => {
    loading.value = true
    try {
        const [agentResult, capabilityResult, modelResult] = await Promise.all([getAgentsApi(), getCapabilitiesApi(), getAgentModelsApi()])
        agents.value = agentResult.data
        capabilities.value = capabilityResult.data
        models.value = modelResult.data
    } catch {
        // 请求拦截器已显示失败原因。
    } finally {
        loading.value = false
    }
}
const usage = (id) => agents.value.filter((item) => item.capability_ids.includes(id) ||
    capabilities.value.some((entry) => item.capability_ids.includes(entry.id) && entry.config.tool_ids?.includes(id))).length
const capabilityName = (id) => capabilities.value.find((item) => item.id === id)?.name || id
const openCreationChat = () => router.push({ name: 'AIChat', query: { agent: creationAgent.value.id } })
const editAgent = (row, notes = []) => {
    draftNotes.value = notes
    editingId.value = row?.id || null
    attachToDefault.value = true
    Object.assign(agent, {
        name: row?.name || '', description: row?.description || '', system_prompt: row?.system_prompt || '',
        model_profile: row?.model_profile || 'default', enabled: row?.enabled ?? true,
        temperature: row?.temperature ?? null, max_tool_calls: row?.max_tool_calls ?? null,
        recursion_limit: row?.recursion_limit ?? null,
        read_max_retries: row?.read_max_retries ?? null,
        kb_search_strategy: row?.kb_search_strategy || '',
        read_only: row?.read_only ?? true, admin_only: row?.admin_only ?? false, revision: row?.revision,
        capability_ids: row?.capability_ids?.slice() || [], delegate_ids: row?.delegate_ids?.slice() || []
    })
    agentEditor.value = true
}
const editCapability = (row, notes = []) => {
    draftNotes.value = notes
    editingId.value = row?.id || null
    attachToDefault.value = true
    Object.assign(capability, {
        name: row?.name || '', kind: row?.kind || 'skill', enabled: row?.enabled ?? true, revision: row?.revision,
        instructions: row?.config.instructions || '', tool_ids: row?.config.tool_ids?.slice() || [],
        ruleText: row?.config.rule_ids?.join('，') || ''
    })
    capabilityEditor.value = true
}
const saveAgent = async () => {
    saving.value = true
    try {
        await saveAgentApi(editingId.value, { ...agent, temperature: agent.temperature ?? null,
            max_tool_calls: agent.max_tool_calls ?? null, recursion_limit: agent.recursion_limit ?? null,
            read_max_retries: agent.read_max_retries ?? null, kb_search_strategy: agent.kb_search_strategy || null },
        attachToDefault.value)
        agentEditor.value = false
        ElMessage.success('Agent 已保存')
        await load()
    } catch {
        // 保存失败时保留表单。
    } finally {
        saving.value = false
    }
}
const saveCapability = async () => {
    saving.value = true
    const { ruleText, ...data } = capability
    try {
        await saveCapabilityApi(editingId.value, {
            ...data, instructions: data.kind === 'skill' ? data.instructions : '',
            tool_ids: data.kind === 'skill' ? data.tool_ids : [],
            rule_ids: data.kind === 'knowledge' ? ruleText.split(/[，,\s]+/).filter(Boolean) : []
        }, data.kind === 'skill' && attachToDefault.value)
        capabilityEditor.value = false
        ElMessage.success('能力已保存')
        await load()
    } catch {
        // 保存失败时保留表单。
    } finally {
        saving.value = false
    }
}
const changeStatus = async (row) => {
    saving.value = true
    try {
        const change = row.kind ? changeCapabilityStatusApi : changeAgentStatusApi
        await change(row.id, { enabled: !row.enabled, revision: row.revision })
        await load()
    } catch {
        // 请求拦截器已显示失败原因。
    } finally {
        saving.value = false
    }
}
const showRevisions = async (row) => {
    const request = ++revisionRequest
    revisionTitle.value = row.name + ' · 版本历史'
    revisions.value = []
    revisionEditor.value = true
    revisionLoading.value = true
    try {
        const fetchRevisions = row.kind ? getCapabilityRevisionsApi : getAgentRevisionsApi
        const { data } = await fetchRevisions(row.id)
        if (request === revisionRequest) {
            revisions.value = row.kind ? data : data.map((item) => ({
                ...item, name: item.config.name, enabled: item.config.enabled
            }))
        }
    } catch {
        // 请求拦截器已显示失败原因。
    } finally {
        if (request === revisionRequest) revisionLoading.value = false
    }
}

const loadPreview = async () => {
    const request = ++previewRequest
    previewLoading.value = true
    try {
        const source = previewSource.value
        const result = source.id
            ? await getAgentPreviewApi(source.id, previewDelegated.value)
            : await previewAgentDraftApi({ ...source.draft, delegated: previewDelegated.value })
        if (request === previewRequest) preview.value = result.data
    } catch {
        if (request === previewRequest) preview.value = null
    } finally {
        if (request === previewRequest) previewLoading.value = false
    }
}

const showPreview = (row) => {
    if (row) {
        previewSource.value = row
        previewTitle.value = row.name + ' · 配置详情'
    } else {
        const { revision, ...configuration } = agent
        previewSource.value = { draft: { ...configuration, agent_id: editingId.value } }
        previewTitle.value = agent.name + ' · 草稿预览'
    }
    preview.value = null
    previewDelegated.value = false
    previewVisible.value = true
    loadPreview()
}

const showImpact = async (row) => {
    const request = ++impactRequest
    impact.value = null
    impactTitle.value = row.name + ' · 影响范围'
    impactVisible.value = true
    impactLoading.value = true
    try {
        const { data } = await getAgentImpactApi(row.id, row.kind || 'agent')
        if (request === impactRequest) impact.value = data
    } catch {
        // 请求拦截器已显示失败原因。
    } finally {
        if (request === impactRequest) impactLoading.value = false
    }
}
onMounted(load)
watch(() => route.query.draft, async (runId, _, onCleanup) => {
    if (route.name !== 'AgentManagement' || typeof runId !== 'string') return
    let current = true
    onCleanup(() => { current = false })
    try {
        const { data } = await getConfigDraftApi(runId)
        if (!current) return
        tab.value = data.kind === 'agent' ? 'agents' : 'capabilities'
        if (data.kind === 'agent') editAgent(data.configuration, data.notes)
        else editCapability({ ...data.configuration, config: data.configuration }, data.notes)
    } catch {
        // 请求拦截器已显示失败原因。
    }
}, { immediate: true })
</script>

<style scoped>
.revision-config {
    margin: 0;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
}

.inspection-content {
    min-height: 72px;
}

.preview-config,
.inspection-list {
    margin-top: 12px;
}

.prompt-preview {
    padding: 12px;
    max-height: 240px;
    overflow: auto;
    border: 1px solid var(--el-border-color-light);
    border-radius: 6px;
    line-height: 1.55;
}

.inspection-note {
    color: var(--el-text-color-secondary);
    font-size: 13px;
}

.draft-notes {
    margin: 0;
    padding-inline-start: 18px;
    line-height: 1.5;
}
</style>
