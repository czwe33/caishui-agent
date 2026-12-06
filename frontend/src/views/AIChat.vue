<template>
    <section class="chat-page">
        <header class="chat-topbar">
            <h1 id="chat-title" :title="sessionTitle">{{ sessionTitle || creationChat?.name || 'AI 智能助手' }}</h1>
            <div class="chat-tools">
                <div v-if="hasConversation" class="chat-tabs" role="tablist" aria-label="对话视图">
                    <button
                        id="chat-tab"
                        type="button"
                        role="tab"
                        :aria-selected="activeTab === 'chat'"
                        aria-controls="chat-panel"
                        :class="{ active: activeTab === 'chat' }"
                        @click="activeTab = 'chat'"
                    >对话</button>
                    <button
                        id="trace-tab"
                        type="button"
                        role="tab"
                        :aria-selected="activeTab === 'trace'"
                        aria-controls="trace-panel"
                        :class="{ active: activeTab === 'trace' }"
                        @click="activeTab = 'trace'"
                    >轨迹</button>
                </div>
                <el-button class="pending-button" :disabled="!ready || loading" @click="openPendingIssues">待办事项</el-button>
            </div>
        </header>
        <el-alert
            v-if="pageError"
            class="chat-error"
            :title="pageError"
            type="error"
            :closable="false"
            show-icon
        />
        <div
            v-show="activeTab === 'chat'"
            id="chat-panel"
            ref="listRef"
            class="chat-list"
            role="tabpanel"
            :aria-labelledby="hasConversation ? 'chat-tab' : 'chat-title'"
            aria-live="polite"
        >
            <div v-if="ready && !hasConversation && !pageError" class="chat-welcome chat-frame">
                <img :src="BRAND_MARK_URL" width="52" height="52" alt="" />
                <h2>{{ creationChat?.name || '您好，我是财税智能助手' }}</h2>
                <p v-if="creationChat">{{ creationChat.description }}</p>
                <p v-else-if="landingAgents.length">在下方输入问题或上传资料。</p>
                <p v-else>当前没有可用的 Agent。</p>
                <ul v-if="!creationChat && landingAgents.length" class="welcome-agents" aria-label="系统 Agent">
                    <li v-for="agent in landingAgents" :key="agent.id" class="welcome-agent-card">
                        <span class="welcome-agent-title">{{ agent.name }}</span>
                        <span class="welcome-agent-description">{{ agent.description }}</span>
                    </li>
                </ul>
                <ul v-if="!creationChat" class="welcome-features" aria-label="系统功能">
                    <li>查询发票总额</li>
                    <li>查询银行收支</li>
                    <li>复核发票缺项</li>
                    <li>核对上传资料</li>
                </ul>
            </div>
            <div v-else class="chat-thread chat-frame">
                <template v-for="(item, index) in messages" :key="index">
                    <div v-for="supplement in item.supplements" :key="supplement.id" class="chat-row chat-row-user">
                        <div class="chat-bubble chat-bubble-user">
                            <div v-if="supplement.file_names.length" class="sent-reference">{{ supplement.file_names.join('、') }}</div>
                            <div v-if="supplement.message" class="chat-content" v-html="parseMarkdown(supplement.message)"></div>
                        </div>
                    </div>
                    <div
                    class="chat-row"
                    :class="{ 'chat-row-user': item.role === 'user' }"
                >
                    <div class="chat-bubble" :class="{ 'chat-bubble-user': item.role === 'user' }">
                        <div v-if="item.status" class="chat-status">{{ item.status }}</div>
                        <ChatRunSummary
                            v-if="item.runId && !item.pending"
                            :key="item.runId"
                            :run-id="item.runId"
                            :elapsed-ms="item.elapsed_ms"
                        />
                        <div v-if="item.task_reference" class="sent-reference">
                            <small>{{ taskReferenceLabel(item.task_reference) }}</small>
                            <div>{{ item.task_reference.issue.message }}</div>
                        </div>
                        <div v-if="item.mentions?.length" class="sent-mentions">
                            <span v-for="(mention, mentionIndex) in item.mentions" :key="mentionIndex">@{{ mention.name }}</span>
                        </div>
                        <div v-if="item.file_names?.length" class="sent-reference">
                            {{ item.file_names.join('、') }}
                        </div>
                        <div class="chat-content" v-html="parseMarkdown(item.content)"></div>
                        <template v-if="!item.pending && canManageAgents(userInfo)">
                            <el-button v-for="draft in item.config_drafts" :key="draft.run_id"
                                class="trace-link" link type="primary"
                                @click="router.push({ name: 'AgentManagement', query: { draft: draft.run_id } })"
                            >打开草稿 · {{ draft.name }}</el-button>
                        </template>
                        <el-button
                            v-if="item.runId"
                            class="trace-link"
                            link
                            type="primary"
                            @click="showTrace(item.runId)"
                        >查看轨迹</el-button>
                    </div>
                    </div>
                </template>
            </div>
        </div>
        <RunTrace
            v-if="activeTab === 'trace'"
            id="trace-panel"
            class="chat-frame"
            role="tabpanel"
            aria-labelledby="trace-tab"
            :run-id="currentTraceRunId"
            :runs="traceRuns"
            :pending="traceRuns.find((item) => item.id === currentTraceRunId)?.pending || false"
            @select="selectedTraceRunId = $event"
        />
        <div v-show="activeTab === 'chat'" class="composer-wrap">
            <div class="chat-composer chat-frame">
                <div v-if="taskReference" class="draft-reference">
                    <div>
                        <small>{{ taskReferenceLabel(taskReference) }}</small>
                        <div>{{ taskReference.issue.message }}</div>
                    </div>
                    <el-button link @click="taskReference = null">移除引用</el-button>
                </div>
                <div v-if="attachedFiles.length" class="draft-files">
                    <el-tag v-for="file in attachedFiles" :key="file.id" closable @close="removeFile(file.id)">
                        {{ file.original_name }}
                    </el-tag>
                </div>
                <div v-if="draftMentions.length" class="draft-files">
                    <el-tag v-for="mention in draftMentions" :key="mention.id" closable @close="removeMention(mention)">
                        @{{ mention.name }}
                    </el-tag>
                </div>
                <div v-if="mentionRange" id="chat-mention-list" class="mention-menu" role="listbox" aria-label="选择 Skill 或子 Agent">
                    <template v-for="group in mentionGroups" :key="group.label">
                        <div v-if="group.items.length" class="mention-heading">{{ group.label }}</div>
                        <button v-for="item in group.items" :id="'chat-mention-' + item.id" :key="item.id" type="button"
                            class="mention-option" role="option" :aria-selected="activeMention?.id === item.id"
                            tabindex="-1" @mousedown.prevent @mousemove="highlightedMention = mentionItems.indexOf(item)"
                            @click="chooseMention(item)">
                            <span>{{ item.name }}</span>
                            <small v-if="item.description">{{ item.description }}</small>
                        </button>
                    </template>
                    <div v-if="!mentionItems.length" class="mention-heading">没有匹配的 Skill 或子 Agent</div>
                </div>
                <el-input
                    ref="inputRef"
                    v-model="input"
                    type="textarea"
                    :autosize="{ minRows: 2, maxRows: 5 }"
                    :maxlength="4000"
                    :placeholder="composerPlaceholder"
                    :disabled="!canCompose || supplementPending || Boolean(pausedTask)"
                    aria-label="对话内容"
                    :aria-controls="mentionRange ? 'chat-mention-list' : undefined"
                    :aria-activedescendant="activeMention ? 'chat-mention-' + activeMention.id : undefined"
                    @input="updateMention"
                    @click="updateMention"
                    @keyup.left.right.home.end="updateMention"
                    @blur="mentionRange = null"
                    @keydown="handleInputKeydown"
                />
                <div class="composer-tools">
                    <el-upload
                        v-if="!pausedTask"
                        accept=".xlsx,.docx,.pdf"
                        :auto-upload="false"
                        :show-file-list="false"
                        :disabled="!canCompose || uploading || supplementPending"
                        :on-change="handleFileSelected"
                    >
                        <el-button text :icon="Paperclip" :loading="uploading"
                            :disabled="!canCompose || supplementPending">
                            添加附件
                        </el-button>
                    </el-upload>
                    <el-button
                        class="composer-action"
                        :class="{ 'is-running': composerAction === 'pause' }"
                        type="primary"
                        circle
                        :aria-label="composerLabel"
                        :title="composerLabel"
                        :disabled="composerDisabled"
                        @click="handleComposerAction"
                    >
                        <el-icon v-if="composerAction === 'send'" aria-hidden="true"><Top /></el-icon>
                        <span v-else-if="composerAction === 'pause'" class="pause-icon" aria-hidden="true"></span>
                        <span v-else class="resume-icon" aria-hidden="true"></span>
                    </el-button>
                </div>
            </div>
        </div>
        <el-dialog
            v-model="pendingIssuesVisible"
            title="待办事项"
            width="min(760px, 94vw)"
            @closed="focusReferencedInput"
        >
            <el-alert v-if="pendingIssuesError" :title="pendingIssuesError" type="error" :closable="false" show-icon />
            <template v-else>
                <el-form inline class="pending-issue-filters">
                    <el-form-item label="企业">
                        <el-select
                            v-model="pendingIssueFilters.companyId"
                            :placeholder="ALL_COMPANIES_LABEL"
                            :empty-values="[null, undefined]"
                            value-on-clear=""
                            clearable
                            :disabled="pendingIssuesLoading"
                        >
                            <el-option :label="ALL_COMPANIES_LABEL" value="" />
                            <el-option v-for="[id, name] in pendingIssueCompanies" :key="id" :label="name" :value="id" />
                        </el-select>
                    </el-form-item>
                    <el-form-item label="日期">
                        <el-select
                            v-model="pendingIssueFilters.month"
                            :placeholder="ALL_PERIODS_LABEL"
                            :empty-values="[null, undefined]"
                            value-on-clear=""
                            clearable
                            :disabled="pendingIssuesLoading"
                        >
                            <el-option :label="ALL_PERIODS_LABEL" value="" />
                            <el-option v-for="month in pendingIssueMonths" :key="month" :label="month" :value="month" />
                        </el-select>
                    </el-form-item>
                </el-form>
                <el-table
                    v-loading="pendingIssuesLoading"
                    :data="filteredPendingIssues"
                    :empty-text="pendingIssues.length ? '没有符合筛选条件的待办事项' : '暂无待办事项'"
                    max-height="380"
                >
                    <el-table-column prop="company_name" label="企业" min-width="104" />
                    <el-table-column prop="month" label="日期" width="96" />
                    <el-table-column prop="issue.message" label="待办事项" min-width="170" />
                    <el-table-column label="操作" width="70">
                        <template #default="{ row }">
                            <el-button type="primary" link @click="referenceIssue(row)">引用</el-button>
                        </template>
                    </el-table-column>
                </el-table>
            </template>
        </el-dialog>
    </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Paperclip, Top } from '@element-plus/icons-vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import ChatRunSummary from '@/components/ChatRunSummary.vue'
import RunTrace from '@/components/RunTrace.vue'
import { getAgentMentionsApi, getAvailableAgentsApi } from '@/api/agent'
import { ALL_COMPANIES_LABEL, ALL_PERIODS_LABEL, BRAND_MARK_URL, CLOSE_ISSUE_STATUS_LABELS } from '@/utils/constants'
import { getIssueCompanies, getIssueMonths, matchesIssueScope } from '@/utils/pendingIssue'
import { canManageAgents } from '@/utils/permission'
import { useUser } from '@/utils/user'
import {
    chatStreamApi,
    continueRunApi,
    getSessionApi,
    listPendingIssuesApi,
    pauseRunApi,
    supplementRunApi,
    uploadChatFileApi,
    watchRunApi
} from '@/api/ai'

const route = useRoute()
const router = useRouter()
const { userInfo } = useUser()

const messages = ref([])
const input = ref('')
const loading = ref(false)
const pausedTask = ref(null)
const pausePending = ref(false)
const attachedFiles = ref([])
const uploading = ref(false)
const supplementPending = ref(false)
const activeRunId = ref(null)
const ready = ref(false)
const pageError = ref('')
const sessionId = ref(null)
const sessionTitle = ref('')
const agentChoices = ref([])
const defaultAgentId = 'A000'
const landingAgentIds = [defaultAgentId, 'A005', 'A002']
const agentId = ref(defaultAgentId)
const creationChat = computed(() => !route.query.session && agentChoices.value.find((item) => item.id === route.query.agent))
const agentMembers = ref([])
const landingAgents = computed(() => landingAgentIds
    .map((id) => agentChoices.value.find((item) => item.id === id))
    .filter(Boolean))
const hasConversation = computed(() => Boolean(route.query.session || sessionId.value || messages.value.length))
const canCompose = computed(() => ready.value && (hasConversation.value || Boolean(agentChoices.value.length)))
const targetAgentId = ref('')
const agentSkills = ref([])
const selectedSkills = ref([])
const mentionRange = ref(null)
const highlightedMention = ref(0)
let mentionRequest = 0
const selectedMember = computed(() => agentMembers.value.find((item) => item.id === targetAgentId.value))
const availableSkills = computed(() => selectedMember.value?.skills || agentSkills.value)
const draftMentions = computed(() => [
    ...(selectedMember.value ? [{ ...selectedMember.value, kind: 'agent' }] : []),
    ...selectedSkills.value.map((item) => ({ ...item, kind: 'skill' }))
])
const mentionGroups = computed(() => {
    const query = mentionRange.value?.query || ''
    const matches = (item) => [item.name, item.id, item.description].some((value) => value?.toLowerCase().includes(query))
    const chosen = new Set(selectedSkills.value.map((item) => item.id))
    return [
        { label: 'Skill', items: availableSkills.value.filter((item) => chosen.size < 8 && !chosen.has(item.id) && matches(item))
            .map((item) => ({ ...item, kind: 'skill' })) },
        { label: '子 Agent', items: agentMembers.value.filter((item) => item.id !== targetAgentId.value && matches(item))
            .map((item) => ({ ...item, kind: 'agent' })) }
    ]
})
const mentionItems = computed(() => mentionGroups.value.flatMap((group) => group.items))
const activeMention = computed(() => mentionRange.value
    ? (mentionItems.value[highlightedMention.value] || mentionItems.value[0]) : null)
const continueQueued = ref(false)
const hasSupplementDraft = computed(() => Boolean(input.value.trim() || attachedFiles.value.length))
const composerAction = computed(() => {
    if (pausePending.value || pausedTask.value) return 'resume'
    return loading.value && !hasSupplementDraft.value ? 'pause' : 'send'
})
const composerActionLabels = { send: '发送', pause: '暂停', resume: '继续' }
const composerLabel = computed(() => composerActionLabels[composerAction.value])
const canSupplement = computed(() => loading.value && activeRunId.value && !pausePending.value && !uploading.value &&
    !supplementPending.value && hasSupplementDraft.value)
const composerPlaceholder = computed(() => loading.value
    ? '可以在回复时补充信息或附件'
    : creationChat.value ? '描述你希望实现的业务和交付结果'
    : taskReference.value ? '输入你希望 AI 如何处理这条待办' : '输入财税问题，或键入 @ 选择 Skill 和子 Agent')
const composerDisabled = computed(() => {
    if (!canCompose.value || continueQueued.value) return true
    if (composerAction.value !== 'send') return false
    if (loading.value) return !canSupplement.value
    return uploading.value || supplementPending.value || !input.value.trim()
})
const listRef = ref()
const activeTab = ref('chat')
const selectedTraceRunId = ref(null)
const traceRuns = computed(() => {
    let question = ''
    let round = 0
    const runs = []
    for (const item of messages.value) {
        if (item.role === 'user') {
            question = item.content
            round += 1
        }
        if (item.role === 'assistant' && item.runId && !runs.some((run) => run.id === item.runId)) {
            runs.push({
                id: item.runId,
                label: `第 ${round} 轮 · ${question || '历史对话'}`,
                pending: Boolean(item.pending)
            })
        }
    }
    return runs
})
const currentTraceRunId = computed(
    () => selectedTraceRunId.value || traceRuns.value.at(-1)?.id || null
)
const pendingIssuesVisible = ref(false)
const pendingIssuesLoading = ref(false)
const pendingIssuesError = ref('')
const pendingIssues = ref([])
const pendingIssueFilters = reactive({ companyId: '', month: '' })
const pendingIssueCompanies = computed(() => getIssueCompanies(pendingIssues.value))
const pendingIssueMonths = computed(() => getIssueMonths(pendingIssues.value))
const filteredPendingIssues = computed(() => pendingIssues.value.filter((item) => matchesIssueScope(item, pendingIssueFilters)))
const taskReference = ref(null)
const inputRef = ref(null)
let disconnect
let pauseCurrent
let navigation = 0
let catalogLoaded = false

const refreshHistory = () => window.dispatchEvent(new Event('chat-sessions-changed'))
const scrollToBottom = () =>
    nextTick(() => {
        if (listRef.value) listRef.value.scrollTop = listRef.value.scrollHeight
    })
const parseMarkdown = (text) => DOMPurify.sanitize(marked.parse(text || '', { breaks: true }))
const taskReferenceLabel = (item) =>
    `引用待办 · ${item.company_name} · ${item.month} · ${CLOSE_ISSUE_STATUS_LABELS[item.issue.status]}`
const focusSession = (id) => {
    sessionId.value = id
    if (route.query.session !== id) router.replace({ name: 'AIChat', query: { session: id } })
}

const loadSession = async (id) => {
    const scope = ++navigation
    disconnect?.()
    disconnect = undefined
    pauseCurrent = undefined
    sessionId.value = null
    sessionTitle.value = ''
    targetAgentId.value = ''
    selectedSkills.value = []
    mentionRange.value = null
    messages.value = []
    input.value = ''
    attachedFiles.value = []
    uploading.value = false
    supplementPending.value = false
    activeRunId.value = null
    taskReference.value = null
    activeTab.value = 'chat'
    selectedTraceRunId.value = null
    pageError.value = ''
    loading.value = false
    pausedTask.value = null
    pausePending.value = false
    continueQueued.value = false
    ready.value = !id
    if (!id) {
        agentId.value = creationChat.value?.id || agentChoices.value.find((item) => item.id === defaultAgentId)?.id || agentChoices.value[0]?.id || ''
        return
    }

    let activeTask, assistant, userMessage
    try {
        const { data } = await getSessionApi(id)
        if (scope !== navigation) return
        sessionTitle.value = data.title
        agentId.value = data.agent_id || defaultAgentId
        focusSession(data.session_id)
        messages.value = data.messages.map((item) => ({
            ...item,
            runId: item.role === 'assistant' ? item.run_id : null,
            pending: false,
            status: item.role !== 'assistant' ? ''
                : item.status === 'error' ? '本轮未完成'
                : item.status === 'cancelled' ? '本轮已中断' : ''
        }))
        activeTask = data.active_task
        pausedTask.value = activeTask ? null : data.paused_task
        const task = activeTask || pausedTask.value
        if (task) {
            userMessage = reactive({
                role: 'user', content: task.message, file_names: task.file_names, task_reference: task.task_reference,
                mentions: task.mentions
            })
            assistant = reactive({
                role: 'assistant', content: task.content, status: task.stage,
                pending: Boolean(activeTask), runId: task.run_id, elapsed_ms: task.elapsed_ms,
                supplements: task.supplements
            })
            messages.value.push(userMessage, assistant)
        }
        scrollToBottom()
    } catch (error) {
        if (scope !== navigation) return
        pageError.value = error.message
    } finally {
        if (scope === navigation) ready.value = true
    }
    if (activeTask && scope === navigation) {
        streamTurn((onEvent, signal) => watchRunApi(activeTask.run_id, onEvent, signal), assistant, userMessage, {
            watching: true
        })
    }
}

const chooseSession = () => {
    if (!catalogLoaded || route.name !== 'AIChat') return
    const id = typeof route.query.session === 'string' ? route.query.session : null
    if (id && id === sessionId.value) return
    loadSession(id)
}

const showTrace = (runId) => {
    selectedTraceRunId.value = runId
    activeTab.value = 'trace'
}

const openPendingIssues = async () => {
    pendingIssueFilters.companyId = ''
    pendingIssueFilters.month = ''
    pendingIssuesVisible.value = true
    if (pendingIssuesLoading.value) return
    pendingIssuesLoading.value = true
    pendingIssuesError.value = ''
    pendingIssues.value = []
    try {
        pendingIssues.value = (await listPendingIssuesApi()).data
    } catch (error) {
        pendingIssuesError.value = error.message
    } finally {
        pendingIssuesLoading.value = false
    }
}

const focusReferencedInput = () => {
    if (taskReference.value) inputRef.value?.focus()
}

const referenceIssue = (item) => {
    taskReference.value = item
    activeTab.value = 'chat'
    pendingIssuesVisible.value = false
}

const requestPause = async (runId, scope) => {
    try {
        await pauseRunApi(runId)
    } catch {
        if (scope === navigation) {
            pausePending.value = false
            continueQueued.value = false
        }
    }
}

const handleComposerAction = () => {
    if (pausePending.value) {
        continueQueued.value = true
    } else if (pausedTask.value) {
        handleContinue()
    } else if (composerAction.value === 'pause') {
        pauseCurrent?.()
    } else {
        handleInputSubmit()
    }
}

const handleFileSelected = async ({ raw }) => {
    if (!raw || uploading.value || supplementPending.value || pausedTask.value) return
    if (!/\.(xlsx|docx|pdf)$/i.test(raw.name) || raw.size > 8 * 1024 * 1024 || !raw.size) {
        ElMessage.warning('请选择不超过 8 MB 的 Excel、Word 或 PDF')
        return
    }
    if (attachedFiles.value.length >= 8) {
        ElMessage.warning('单次最多添加 8 个附件')
        return
    }
    const selectedSession = navigation
    uploading.value = true
    try {
        const { data } = await uploadChatFileApi(raw)
        if (selectedSession === navigation && !attachedFiles.value.some((file) => file.id === data.id)) {
            attachedFiles.value.push(data)
        }
    } catch {
        // 接口错误由统一响应拦截器提示。
    } finally {
        if (selectedSession === navigation) uploading.value = false
    }
}

const removeFile = (id) => {
    if (supplementPending.value) return
    attachedFiles.value = attachedFiles.value.filter((file) => file.id !== id)
}

const handleSupplement = async () => {
    if (!canSupplement.value) return
    const scope = navigation
    const runId = activeRunId.value
    supplementPending.value = true
    try {
        await supplementRunApi(runId, {
            message: input.value.trim(),
            file_ids: attachedFiles.value.map((file) => file.id)
        })
        if (scope === navigation) {
            input.value = ''
            attachedFiles.value = []
        }
    } catch {
        // 请求失败时保留补充内容和附件，便于重发。
    } finally {
        if (scope === navigation) supplementPending.value = false
    }
}

const updateMention = () => {
    const field = inputRef.value?.textarea
    if (!field || loading.value || field.selectionStart !== field.selectionEnd) {
        mentionRange.value = null
        return
    }
    const end = field.selectionStart
    const match = /[@＠]([^@＠\s，。！？；：、]*)$/u.exec(field.value.slice(0, end))
    // 邮箱等已有英文标识中的 @ 按普通文字处理。
    if (!match || /[a-z0-9._%+-]/i.test(field.value.charAt(match.index - 1))) {
        mentionRange.value = null
        return
    }
    if (!mentionRange.value) refreshAgentMentions(agentId.value)
    mentionRange.value = { start: match.index, end, query: match[1].toLowerCase() }
    highlightedMention.value = 0
}

const removeMention = (item) => {
    if (item.kind === 'agent') targetAgentId.value = ''
    else selectedSkills.value = selectedSkills.value.filter((skill) => skill.id !== item.id)
}

const chooseMention = (item) => {
    const range = mentionRange.value
    if (!range || !item) return
    if (item.kind === 'agent') targetAgentId.value = item.id
    else selectedSkills.value = [...selectedSkills.value, item]
    input.value = input.value.slice(0, range.start) + input.value.slice(range.end)
    mentionRange.value = null
    nextTick(() => {
        inputRef.value?.focus()
        inputRef.value?.textarea?.setSelectionRange(range.start, range.start)
    })
}

const handleInputSubmit = () => {
    if (loading.value) handleSupplement()
    else if (!supplementPending.value) handleSend()
}

const handleInputKeydown = (event) => {
    if (event.isComposing || event.keyCode === 229) return
    const submit = event.key === 'Enter' && !event.shiftKey && !event.altKey && !event.ctrlKey && !event.metaKey
    if (mentionRange.value) {
        if (event.key === 'Escape') {
            event.preventDefault()
            event.stopPropagation()
            mentionRange.value = null
            return
        }
        if (mentionItems.value.length && ['ArrowDown', 'ArrowUp'].includes(event.key)) {
            event.preventDefault()
            const step = event.key === 'ArrowDown' ? 1 : -1
            const count = mentionItems.value.length
            const current = mentionItems.value.indexOf(activeMention.value)
            highlightedMention.value = (current + step + count) % count
            nextTick(() => document.getElementById('chat-mention-' + activeMention.value?.id)?.scrollIntoView({ block: 'nearest' }))
            return
        }
        if (submit || (event.key === 'Tab' && activeMention.value)) {
            event.preventDefault()
            chooseMention(activeMention.value)
            return
        }
    }
    if (!submit) return
    event.preventDefault()
    handleInputSubmit()
}

const handleContinue = async () => {
    if (!pausedTask.value || loading.value || !ready.value) return
    const task = pausedTask.value
    const assistant = messages.value.at(-1)
    pausedTask.value = null
    assistant.pending = true
    await streamTurn((onEvent, signal) => continueRunApi(task.run_id, onEvent, signal), assistant, messages.value.at(-2), { continuing: true })
}

const handleSend = async () => {
    const text = input.value.trim()
    if (!text || loading.value || uploading.value || supplementPending.value || pausedTask.value || !ready.value) return
    const reference = taskReference.value
    const files = attachedFiles.value
    const mentions = draftMentions.value.map(({ kind, name }) => ({ kind, name }))
    const userMessage = reactive({
        role: 'user', content: text, task_reference: reference, file_names: files.map((file) => file.original_name), mentions
    })
    const assistant = reactive({ role: 'assistant', content: '', status: '正在思考…', pending: true, runId: null })
    messages.value.push(userMessage, assistant)
    input.value = ''
    taskReference.value = null
    attachedFiles.value = []
    const data = {
        message: text,
        session_id: sessionId.value || undefined,
        agent_id: sessionId.value ? undefined : agentId.value,
        target_agent_id: targetAgentId.value || undefined,
        skill_ids: selectedSkills.value.map((item) => item.id),
        file_ids: files.map((file) => file.id),
        task_reference: reference ? { task_id: reference.task_id, issue_id: reference.issue.id } : undefined
    }
    targetAgentId.value = ''
    selectedSkills.value = []
    mentionRange.value = null
    await streamTurn((onEvent, signal) => chatStreamApi(data, onEvent, signal), assistant, userMessage)
}

const streamTurn = async (openStream, assistant, userMessage, { continuing = false, watching = false } = {}) => {
    loading.value = true
    selectedTraceRunId.value = null
    const scope = navigation
    const activeController = new AbortController()
    // 首次收到运行状态后即可断开订阅，让发送请求能先完成登记。
    let registered = watching
    let runId = null
    let shouldPause = false
    pauseCurrent = () => {
        pausePending.value = true
        shouldPause = true
        if (runId) requestPause(runId, scope)
    }
    disconnect = () => {
        if (registered) activeController.abort()
    }
    scrollToBottom()
    let firstToken = true
    let reload = false
    try {
        await openStream((event) => {
            if (event.type === 'status' && !runId) {
                registered = true
                runId = event.run_id
                if (shouldPause) requestPause(runId, scope)
                refreshHistory()
            }
            if (scope !== navigation) {
                if (registered) activeController.abort()
                return
            }
            if (event.session_id && event.session_id !== sessionId.value) {
                sessionTitle.value = userMessage.content.slice(0, 100)
                focusSession(event.session_id)
            }
            if (event.run_id) assistant.runId = event.run_id
            if (event.type === 'status') {
                activeRunId.value = event.run_id
                firstToken = true
                if (event.supplements) assistant.supplements = event.supplements
                if (!continuing && !assistant.content && !(watching && assistant.status)) {
                    assistant.status = event.message || '正在思考…'
                }
                if (event.task_reference) userMessage.task_reference = event.task_reference
                if (event.mentions) userMessage.mentions = event.mentions
                if (event.file_names) userMessage.file_names = event.file_names
            } else if (event.type === 'tool_start') {
                assistant.status = `正在${event.label || event.name || '工具'}…`
            } else if (event.type === 'tool_end') {
                assistant.status = `${event.label || event.name || '工具'}完成`
            } else if (event.type === 'token') {
                assistant.content = firstToken ? event.content || '' : assistant.content + (event.content || '')
                assistant.status = ''
                firstToken = false
            } else if (event.type === 'done') {
                assistant.elapsed_ms = event.elapsed_ms
                assistant.config_drafts = event.config_drafts
                if (event.status === 'paused') {
                    pausedTask.value = { run_id: event.run_id }
                    if (event.message) assistant.status = event.message
                } else {
                    assistant.content = event.content
                    assistant.status = event.status === 'error' ? '保存结果待核实' : ''
                }
                assistant.pending = false
            } else if (event.type === 'error') {
                assistant.elapsed_ms = event.elapsed_ms
                assistant.content = event.message || '本轮未完成'
                assistant.status = ''
                assistant.pending = false
                reload = continuing && !event.run_id
                ElMessage.error(assistant.content)
                if (!continuing && !watching && userMessage.task_reference && !event.run_id && !input.value) {
                    messages.value.splice(-2)
                    input.value = userMessage.content
                    taskReference.value = userMessage.task_reference
                }
            }
            scrollToBottom()
        }, activeController.signal)
    } catch (error) {
        if (scope === navigation && !activeController.signal.aborted && error.name !== 'AbortError') {
            ElMessage.error(error.message || '连接失败')
            reload = !watching && Boolean(sessionId.value)
            if (!reload && !assistant.content) {
                assistant.content = error.message || '连接失败'
                assistant.status = ''
            }
        }
    } finally {
        if (registered && !activeController.signal.aborted) refreshHistory()
        if (scope === navigation) {
            disconnect = undefined
            pauseCurrent = undefined
            loading.value = false
            activeRunId.value = null
            pausePending.value = false
            assistant.pending = false
            const resume = continueQueued.value && pausedTask.value
            continueQueued.value = false
            scrollToBottom()
            if (reload && sessionId.value) await loadSession(sessionId.value)
            else if (resume) handleContinue()
        }
    }
}

watch(() => [route.query.session, route.query.new, route.query.agent], chooseSession)
watch(availableSkills, (items) => {
    const allowed = new Set(items.map((item) => item.id))
    const retained = selectedSkills.value.filter((item) => allowed.has(item.id))
    if (retained.length !== selectedSkills.value.length) {
        selectedSkills.value = retained
        ElMessage.warning('已移除当前执行 Agent 未绑定的 Skill')
    }
})
const refreshAgentMentions = async (id) => {
    const request = ++mentionRequest
    if (!id) return
    try {
        const { data } = await getAgentMentionsApi(id)
        if (request === mentionRequest && id === agentId.value) {
            agentMembers.value = data.members
            agentSkills.value = data.skills
            if (targetAgentId.value && !data.members.some((member) => member.id === targetAgentId.value)) {
                targetAgentId.value = ''
                selectedSkills.value = []
                ElMessage.warning('已移除当前无法分派的子 Agent')
            }
        }
    } catch {
        // 已停用的会话仍可打开历史记录。
    }
}

watch(agentId, (id) => {
    agentMembers.value = []
    agentSkills.value = []
    selectedSkills.value = []
    mentionRange.value = null
    targetAgentId.value = ''
    refreshAgentMentions(id)
}, { immediate: true })

onMounted(async () => {
    const scope = navigation
    try {
        const { data } = await getAvailableAgentsApi()
        if (scope !== navigation) return
        agentChoices.value = data
        catalogLoaded = true
        chooseSession()
    } catch (error) {
        if (scope === navigation) pageError.value = error.message
    }
})
onBeforeUnmount(() => {
    navigation += 1
    mentionRequest += 1
    disconnect?.()
})
</script>

<style scoped>
.chat-page {
    --content-gutter: clamp(20px, 3cqw, 40px);
    container-type: inline-size;
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
    background: var(--workspace-paper);
}

.chat-frame {
    width: min(1080px, calc(100cqw - 2 * var(--content-gutter)));
    max-width: 100%;
    margin-inline: auto;
}

.chat-topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-shrink: 0;
    min-height: 65px;
    padding: 10px 24px;
    gap: 12px;
    border-bottom: 1px solid var(--workspace-line);
}

.chat-topbar h1 {
    min-width: 0;
    overflow: hidden;
    color: var(--workspace-ink);
    font-size: 17px;
    font-weight: 650;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.chat-tools {
    display: flex;
    flex-shrink: 0;
    align-items: center;
    gap: 12px;
}

.chat-tabs {
    display: flex;
    gap: 2px;
    padding: 3px;
    border-radius: 8px;
    background: var(--workspace-accent-soft);
}

.chat-tabs button {
    padding: 5px 10px;
    border: 0;
    border-radius: 6px;
    color: var(--workspace-muted);
    background: transparent;
    cursor: pointer;
    font: inherit;
    white-space: nowrap;
}

.chat-tabs button.active {
    color: var(--el-color-primary);
    background: var(--workspace-paper);
    box-shadow: 0 1px 3px #24272912;
    font-weight: 650;
}

.pending-button {
    border-radius: 8px;
}

.chat-error {
    flex-shrink: 0;
    border-radius: 0;
}

.chat-list {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
    scrollbar-gutter: stable both-edges;
}

.chat-welcome {
    display: flex;
    min-height: 100%;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    text-align: center;
    padding: 32px 0 20px;
}

.chat-welcome img {
    margin-bottom: 18px;
}

.chat-welcome h2 {
    margin: 0;
    color: var(--workspace-ink);
    font-size: clamp(22px, 3cqw, 32px);
    font-weight: 650;
}

.chat-welcome p {
    margin: 10px 0 0;
    color: var(--workspace-muted);
    line-height: 1.6;
}

.welcome-agents {
    width: min(100%, 760px);
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 200px), 1fr));
    gap: 10px;
    margin: 26px 0 0;
    padding: 0;
    list-style: none;
}

.welcome-agent-card {
    display: flex;
    flex-direction: column;
    gap: 7px;
    padding: 14px 15px;
    border: 1px solid var(--workspace-line);
    border-radius: 10px;
    text-align: left;
    font: inherit;
    color: var(--workspace-ink);
    background: var(--workspace-paper);
}

.welcome-agent-title {
    font-size: 14px;
    font-weight: 650;
}

.welcome-agent-description {
    color: var(--workspace-muted);
    font-size: 13px;
    line-height: 1.55;
    overflow-wrap: anywhere;
}

.welcome-features {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 8px;
    margin: 18px 0 0;
    padding: 0;
    list-style: none;
}

.welcome-features li {
    padding: 6px 11px;
    border-radius: 6px;
    color: var(--workspace-muted);
    background: var(--workspace-canvas);
    font-size: 13px;
}

.chat-thread {
    padding: 26px 0 8px;
}

.chat-row {
    display: flex;
    margin-bottom: 22px;
}

.chat-row-user {
    justify-content: flex-end;
}

.chat-bubble {
    max-width: 100%;
    min-width: 0;
    line-height: 1.75;
    overflow-wrap: anywhere;
}

.chat-bubble-user {
    max-width: 82%;
    padding: 9px 14px;
    border-radius: 14px 14px 3px 14px;
    background: var(--chat-bubble-fill);
    color: var(--chat-bubble-ink);
}

.chat-status {
    color: #909399;
    font-size: 13px;
}

.trace-link {
    margin-top: 5px;
}

.composer-wrap {
    padding: 12px 0 22px;
    flex-shrink: 0;
}

.chat-composer {
    position: relative;
    padding: 10px 12px 9px;
    border: 1px solid var(--chat-composer-line, var(--workspace-line));
    border-radius: 14px;
    background: var(--workspace-paper);
    box-shadow: 0 4px 18px #2427290a;
}

.chat-composer:focus-within {
    border-color: var(--el-color-primary);
}

.mention-menu {
    position: absolute;
    z-index: 5;
    bottom: calc(100% + 8px);
    left: 0;
    width: min(370px, 100%);
    max-height: 260px;
    overflow-y: auto;
    padding: 5px;
    border: 1px solid var(--workspace-line);
    border-radius: 10px;
    background: var(--workspace-paper);
    box-shadow: 0 5px 18px #24272914;
}

.mention-heading {
    padding: 6px 9px;
    color: var(--workspace-muted);
    font-size: 12px;
}

.mention-option {
    display: grid;
    gap: 3px;
    width: 100%;
    padding: 7px 9px;
    border: 0;
    border-radius: 6px;
    color: var(--workspace-ink);
    background: transparent;
    text-align: left;
    cursor: pointer;
}

.mention-option[aria-selected='true'] {
    background: var(--workspace-accent-soft);
}

.mention-option small {
    color: var(--workspace-muted);
}

.sent-mentions {
    display: flex;
    flex-wrap: wrap;
    gap: 5px 12px;
    margin-bottom: 5px;
    font-size: 13px;
    font-weight: 600;
}

.chat-composer :deep(.el-textarea__inner),
.chat-composer :deep(.is-disabled .el-textarea__inner) {
    padding: 4px 5px;
    resize: none;
    color: var(--workspace-ink);
    background: var(--workspace-paper);
    box-shadow: none;
}

.composer-tools {
    display: flex;
    align-items: center;
    min-width: 0;
    margin-top: 6px;
    gap: 8px;
}

.composer-tools .composer-action {
    --el-button-disabled-bg-color: var(--chat-disabled-action, var(--el-color-primary-light-5));
    --el-button-disabled-border-color: var(--el-button-disabled-bg-color);
    --el-button-disabled-text-color: var(--chat-disabled-action-ink, var(--el-color-white));
    position: relative;
    margin-left: auto;
    width: 36px;
    height: 36px;
    flex: 0 0 36px;
    padding: 0;
    font-size: 18px;
}

.composer-action.is-running::after {
    content: '';
    position: absolute;
    inset: 2px;
    border: 2px solid #ffffff30;
    border-top-color: currentColor;
    border-radius: 50%;
    animation: composer-spin 1.1s linear infinite;
    pointer-events: none;
}

.pause-icon {
    display: block;
    width: 10px;
    height: 10px;
    border-radius: 2px;
    background: currentColor;
}

.resume-icon {
    display: block;
    margin-left: 2px;
    border-block: 6px solid transparent;
    border-inline-start: 10px solid currentColor;
}

@keyframes composer-spin {
    to {
        transform: rotate(360deg);
    }
}

@media (prefers-reduced-motion: reduce) {
    .composer-action.is-running::after {
        animation: none;
    }
}

.draft-reference,
.sent-reference {
    border-radius: 6px;
    padding: 6px 10px;
    overflow-wrap: anywhere;
}

.draft-files {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    padding: 0 5px 6px;
}

.draft-reference {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 8px;
    background: var(--workspace-accent-soft);
    color: var(--workspace-ink);
}

.draft-reference .el-button {
    flex-shrink: 0;
}

.sent-reference {
    margin-bottom: 6px;
    background: var(--workspace-accent-soft);
}

.chat-content :deep(p) {
    margin: 0 0 8px;
}

.chat-content > :deep(:first-child) {
    margin-top: 0;
}

.chat-content > :deep(:last-child) {
    margin-bottom: 0;
}

.chat-content :deep(table) {
    display: block;
    max-width: 100%;
    overflow-x: auto;
    border-collapse: collapse;
}

.chat-content :deep(th),
.chat-content :deep(td) {
    border: 1px solid var(--workspace-line);
    padding: 6px 10px;
}

.chat-content :deep(th) {
    background: var(--workspace-raised);
}

.chat-content :deep(pre) {
    overflow-x: auto;
}

.pending-issue-filters :deep(.el-select) {
    width: 160px;
}

@media (max-width: 600px) {
    .chat-topbar {
        min-height: 56px;
        padding: 8px 10px;
        gap: 6px;
    }

    .chat-topbar h1 {
        font-size: 14px;
    }

    .chat-tools {
        gap: 5px;
    }

    .chat-tabs button,
    .pending-button {
        padding-inline: 6px;
        font-size: 12px;
    }

    .composer-wrap {
        padding-bottom: 12px;
    }

    .chat-bubble-user {
        max-width: 94%;
    }
}
</style>
