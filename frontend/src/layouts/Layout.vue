<template>
    <div class="common-layout" @keydown.esc="historyVisible = false">
        <aside class="navigation-rail">
            <img class="rail-mark" :src="BRAND_MARK_URL" alt="" width="36" height="36" />
            <nav class="rail-links" aria-label="业务导航">
                <el-tooltip
                    v-for="item in visibleNavigation"
                    :key="item.name"
                    :content="item.label"
                    placement="right"
                    :show-after="280"
                >
                    <router-link
                        :to="{ name: item.name }"
                        class="rail-link"
                        :aria-label="item.label"
                        @click="historyVisible = false"
                    >
                        <el-icon><component :is="item.icon" /></el-icon>
                    </router-link>
                </el-tooltip>
            </nav>
            <button
                v-if="currentUser"
                type="button"
                class="rail-link rail-history"
                :aria-label="hasRunningChat ? '会话侧栏，有任务运行中' : '会话侧栏'"
                aria-controls="session-sidebar"
                :aria-expanded="historyVisible"
                @click="historyVisible = !historyVisible"
            >
                <el-icon v-if="hasRunningChat" class="history-running is-loading"><Loading /></el-icon>
                <el-icon v-else><ChatLineSquare /></el-icon>
            </button>
        </aside>

        <aside id="session-sidebar" class="session-sidebar" :class="{ 'is-open': historyVisible }">
            <div class="sidebar-heading">
                <span>财税智能助手</span>
                <button type="button" class="sidebar-close" aria-label="关闭会话侧栏" @click="historyVisible = false">
                    <el-icon><Close /></el-icon>
                </button>
            </div>
            <button v-if="currentUser" type="button" class="new-chat" @click="openChat()">
                <el-icon><Plus /></el-icon>
                新会话
            </button>
            <nav v-if="currentUser" class="chat-history" aria-label="历史会话">
                <h2>历史会话</h2>
                <p v-if="!chatHistory.length && !historyLoading" class="history-empty">暂无会话</p>
                <div
                    v-for="item in chatHistory"
                    :key="item.session_id"
                    class="history-row"
                    :class="{ active: route.name === 'AIChat' && route.query.session === item.session_id }"
                >
                    <button
                        type="button"
                        class="history-title"
                        :title="item.title"
                        :aria-current="route.name === 'AIChat' && route.query.session === item.session_id ? 'page' : undefined"
                        @click="openChat(item)"
                    >{{ item.title }}</button>
                    <el-icon v-if="item.running" class="history-running is-loading" role="img" aria-label="运行中" title="运行中">
                        <Loading />
                    </el-icon>
                    <el-button
                        class="history-delete"
                        type="danger"
                        link
                        :icon="Delete"
                        :aria-label="`删除会话：${item.title}`"
                        @click="removeChat(item)"
                    />
                </div>
                <button v-if="historyTotal > 10" type="button" class="history-control" :disabled="historyLoading" @click="toggleHistory">
                    {{ historyExpanded ? '收起历史' : '展开全部历史' }}
                </button>
            </nav>
            <div v-if="currentUser" class="sidebar-account">
                <el-dropdown trigger="click" placement="top-start" @command="handleAccountAction">
                    <button type="button" class="user-switch" aria-label="用户菜单">
                        <span class="user-icon"><el-icon><User /></el-icon></span>
                        <span class="user-name">{{ currentUser.name }}</span>
                        <span v-if="isAdmin" class="user-role">管理员</span>
                    </button>
                    <template #dropdown>
                        <el-dropdown-menu>
                            <el-dropdown-item command="theme">外观主题</el-dropdown-item>
                            <el-dropdown-item command="health">检查连接</el-dropdown-item>
                            <el-dropdown-item command="logout">退出登录</el-dropdown-item>
                        </el-dropdown-menu>
                    </template>
                </el-dropdown>
            </div>
        </aside>
        <button
            v-if="historyVisible"
            type="button"
            class="sidebar-scrim"
            aria-label="关闭会话侧栏"
            tabindex="-1"
            @click="historyVisible = false"
        />

        <el-main class="layout-main" :class="{ 'layout-chat': route.name === 'AIChat' }" v-loading="loading">
            <el-alert
                v-if="identityError"
                :title="identityError"
                type="error"
                :closable="false"
            />
            <router-view v-if="currentUser && canOpenPage" :key="currentUser.id" />
        </el-main>
        <el-dialog v-model="themeVisible" title="外观主题" width="min(340px, 92vw)" append-to-body>
            <el-radio-group v-model="activeTheme" aria-label="外观主题" @change="setTheme">
                <el-radio v-for="option in themeOptions" :key="option.value" :value="option.value">
                    {{ option.label }}
                </el-radio>
            </el-radio-group>
        </el-dialog>
    </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
    ChatLineSquare,
    Connection,
    Close,
    Delete,
    Folder,
    House,
    List,
    Loading,
    Plus,
    Reading,
    Setting,
    Tickets,
    User,
    UserFilled,
    Wallet
} from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { getCurrentUserApi } from '@/api/user'
import { getHealthApi } from '@/api/health'
import { deleteSessionApi, getSessionListApi } from '@/api/ai'
import { getToken, logout } from '@/utils/auth'
import { BRAND_MARK_URL, ROLE_ADMIN } from '@/utils/constants'
import { canManageAgents } from '@/utils/permission'
import { getTheme, setTheme, themeOptions } from '@/utils/theme'
import { useUser } from '@/utils/user'

const route = useRoute()
const router = useRouter()
const navigationItems = [
    { name: 'AIChat', label: '首页', icon: House },
    { name: 'Invoice', label: '发票资料', icon: Tickets },
    { name: 'BankTransaction', label: '银行流水', icon: Wallet },
    { name: 'UploadedFiles', label: '我的资料', icon: Folder },
    { name: 'PendingIssues', label: '待办事项', icon: List },
    { name: 'KnowledgeBase', label: '知识库', icon: Reading, adminOnly: true },
    { name: 'AgentManagement', label: 'Agent 管理', icon: Connection, agentManagerOnly: true },
    { name: 'UserPermissions', label: '用户权限', icon: UserFilled, adminOnly: true },
    { name: 'PersonalMemory', label: '我的偏好', icon: Setting }
]
const { userInfo, updateUser } = useUser()
const identityReady = ref(false)
const currentUser = computed(() => identityReady.value ? userInfo.value : null)
const isAdmin = computed(() => currentUser.value?.role === ROLE_ADMIN)
const canOpen = (policy) => (!policy.adminOnly || isAdmin.value) &&
    (!policy.agentManagerOnly || canManageAgents(currentUser.value))
const canOpenPage = computed(() => canOpen(route.meta))
const visibleNavigation = computed(() => navigationItems.filter(canOpen))
const historyVisible = ref(false)
const themeVisible = ref(false)
const activeTheme = ref(getTheme())
const loading = ref(false)
const identityError = ref('')
const chatHistory = ref([])
const hasRunningChat = computed(() => chatHistory.value.some((item) => item.running))
const historyExpanded = ref(false)
const historyLoading = ref(false)
const historyTotal = ref(0)
let historyVersion = 0
let historyRefreshTimer

watch([currentUser, canOpenPage], ([user, allowed]) => {
    if (user && !allowed) router.replace('/manager/home')
})

const loadHistory = async (background = false) => {
    window.clearTimeout(historyRefreshTimer)
    const version = ++historyVersion
    if (!currentUser.value) {
        chatHistory.value = []
        historyTotal.value = 0
        historyExpanded.value = false
        historyLoading.value = false
        return
    }
    if (!background) historyLoading.value = true
    try {
        const size = historyExpanded.value ? 100 : 10
        const { data } = await getSessionListApi({ page: 1, page_size: size }, background)
        const rows = data.list.slice()
        for (let page = 2; historyExpanded.value && rows.length < data.total && version === historyVersion; page += 1) {
            const next = (await getSessionListApi({ page, page_size: size }, background)).data.list
            if (!next.length) break
            rows.push(...next)
        }
        if (version === historyVersion) {
            historyTotal.value = data.total
            chatHistory.value = [...new Map(rows.map((item) => [item.session_id, item])).values()]
        }
    } catch {
        // 切换账号时忽略旧请求，实际接口错误由统一拦截器提示。
    } finally {
        if (version === historyVersion) {
            historyLoading.value = false
            if (hasRunningChat.value) {
                historyRefreshTimer = window.setTimeout(() => loadHistory(true), 1500)
            }
        }
    }
}

const refreshHistory = () => loadHistory()
watch(currentUser, refreshHistory)
watch(() => route.name, refreshHistory)

const toggleHistory = () => {
    historyExpanded.value = !historyExpanded.value
    loadHistory()
}

const openChat = (item) => {
    historyVisible.value = false
    return router.push({ name: 'AIChat', query: item ? { session: item.session_id } : { new: '1' } })
}

const handleAccountAction = async (command) => {
    if (command === 'theme') {
        themeVisible.value = true
        return
    }
    if (command === 'logout') {
        logout()
        return
    }
    try {
        const { data } = await getHealthApi()
        if (data.status === 'ok') ElMessage.success('后端连接正常')
        else ElMessage.warning('后端暂时无法连接')
    } catch {
        // 接口错误由统一拦截器提示。
    }
}

const removeChat = async (item) => {
    const userId = currentUser.value.id
    try {
        await ElMessageBox.confirm(`确认删除「${item.title}」？`, '删除会话', {
            type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消', lockScroll: false
        })
        if (currentUser.value?.id !== userId) return
        await deleteSessionApi(item.session_id)
        if (route.name === 'AIChat' && route.query.session === item.session_id) await openChat()
        await loadHistory()
    } catch {
        // 取消或失败时保留会话。
    }
}

const loadIdentity = async (background = false) => {
    const token = getToken()
    if (!token) {
        logout()
        return
    }
    if (!background) {
        loading.value = true
        identityReady.value = false
        identityError.value = ''
    }
    try {
        const result = await getCurrentUserApi()
        if (token !== getToken()) return
        updateUser(result.data)
        identityReady.value = true
    } catch (error) {
        if (!background && token === getToken()) identityError.value = error.message || '暂时无法获取用户信息'
    } finally {
        if (!background && token === getToken()) loading.value = false
    }
}

const handleStorage = (event) => {
    if (event.key === 'token' || event.key === null) loadIdentity()
}
const refreshIdentity = () => {
    if (identityReady.value && getToken()) loadIdentity(true)
}

onMounted(() => {
    window.addEventListener('focus', refreshIdentity)
    window.addEventListener('storage', handleStorage)
    window.addEventListener('chat-sessions-changed', refreshHistory)
    loadIdentity()
})

onBeforeUnmount(() => {
    historyVersion += 1
    window.clearTimeout(historyRefreshTimer)
    window.removeEventListener('focus', refreshIdentity)
    window.removeEventListener('storage', handleStorage)
    window.removeEventListener('chat-sessions-changed', refreshHistory)
})
</script>

<style scoped>
.common-layout {
    --rail-width: 66px;
    display: grid;
    grid-template-columns: var(--rail-width) 250px minmax(0, 1fr);
    height: 100vh;
    height: 100dvh;
    overflow: hidden;
    position: relative;
    color: var(--workspace-ink);
}

.navigation-rail {
    display: flex;
    flex-direction: column;
    align-items: center;
    padding: 16px 8px 12px;
    gap: 18px;
    background: var(--workspace-rail);
    border-right: 1px solid var(--workspace-line);
    overflow-y: auto;
    position: relative;
    z-index: 3;
}

.rail-mark {
    flex-shrink: 0;
    border-radius: 9px;
}

.rail-links {
    display: grid;
    gap: 6px;
}

.rail-link {
    display: grid;
    place-items: center;
    width: 42px;
    height: 42px;
    border-radius: 10px;
    background: transparent;
    border: 1px solid transparent;
    color: var(--rail-link-color, var(--workspace-muted));
    font-size: 19px;
    cursor: pointer;
}

.rail-link:hover {
    background: var(--workspace-raised);
    color: var(--workspace-ink);
}

.rail-history,
.sidebar-close,
.sidebar-scrim {
    display: none;
}

.session-sidebar {
    display: flex;
    flex-direction: column;
    min-height: 0;
    min-width: 0;
    padding: 22px 14px 12px;
    background: var(--workspace-sidebar);
    border-right: 1px solid var(--workspace-line);
}

.sidebar-heading {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 6px;
    height: 32px;
    flex-shrink: 0;
    font-size: 18px;
    font-weight: 650;
}

.new-chat {
    display: flex;
    align-items: center;
    gap: 8px;
    margin: 18px 0 22px;
    padding: 10px 11px;
    color: var(--workspace-accent);
    background: var(--workspace-paper);
    border: 1px solid var(--workspace-line);
    border-radius: 9px;
    font: inherit;
    font-weight: 600;
    cursor: pointer;
}

.new-chat:hover {
    background: var(--workspace-accent-soft);
    color: var(--el-color-primary);
}

.chat-history {
    flex: 1;
    overflow-y: auto;
    overscroll-behavior: contain;
}

.chat-history h2 {
    margin: 0 0 8px 7px;
    color: var(--workspace-muted);
    font-size: 12px;
    font-weight: 650;
}

.history-empty {
    margin: 12px 7px;
    color: var(--workspace-muted);
    font-size: 13px;
}

.history-row {
    display: flex;
    align-items: center;
    gap: 3px;
    border-radius: 7px;
    margin-bottom: 2px;
}

.history-row:hover {
    background: var(--workspace-accent-soft);
}

.history-row.active {
    background: var(--sidebar-selected);
}

.rail-link:is(.router-link-active, [aria-expanded='true']) {
    background: var(--rail-selected, var(--sidebar-selected));
    color: var(--el-color-primary);
}

.history-title,
.history-control {
    text-align: left;
    background: transparent;
    border: 0;
    cursor: pointer;
    font: inherit;
    font-size: 13px;
    padding: 8px;
    color: var(--workspace-ink);
}

.history-title {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.history-row.active .history-title {
    font-weight: 650;
}

.history-control,
.history-running {
    color: var(--el-color-primary);
}

.history-control:disabled {
    cursor: default;
}

.history-running {
    flex-shrink: 0;
    font-size: 14px;
}

.rail-history[aria-expanded='false'] .history-running {
    color: var(--rail-link-color, var(--el-color-primary));
}

.history-delete {
    min-width: 22px;
    margin-right: 4px;
    opacity: 0;
}

.history-row:hover .history-delete,
.history-row:focus-within .history-delete {
    opacity: 1;
}

.sidebar-account {
    flex-shrink: 0;
    padding-top: 10px;
    border-top: 1px solid var(--workspace-line);
}

.sidebar-account :deep(.el-dropdown) {
    display: flex;
}

.user-switch {
    display: flex;
    align-items: center;
    gap: 9px;
    width: 100%;
    min-width: 0;
    padding: 6px;
    border: 0;
    border-radius: 8px;
    background: transparent;
    color: inherit;
    font: inherit;
    cursor: pointer;
    text-align: left;
}

.user-switch:hover {
    background: var(--workspace-accent-soft);
}

.user-icon {
    display: grid;
    place-items: center;
    width: 30px;
    height: 30px;
    border-radius: 50%;
    background: var(--workspace-accent-soft);
    color: var(--workspace-muted);
    flex-shrink: 0;
}

.user-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.user-role {
    margin-left: auto;
    flex-shrink: 0;
    color: var(--workspace-muted);
    font-size: 12px;
}

.layout-main {
    min-width: 0;
    overflow: auto;
    padding: 24px;
    background: var(--workspace-canvas);
}

.layout-chat {
    padding: 0;
    background: var(--workspace-paper);
}

.common-layout button:focus-visible,
.rail-link:focus-visible {
    outline: 2px solid var(--el-color-primary);
    outline-offset: -2px;
}

@media (prefers-reduced-motion: reduce) {
    .history-running.is-loading {
        animation: none;
    }
}

@media (max-width: 900px) {
    .common-layout {
        --rail-width: 54px;
        grid-template-columns: var(--rail-width) minmax(0, 1fr);
    }

    .navigation-rail {
        padding-inline: 6px;
    }

    .rail-history {
        display: grid;
        flex-shrink: 0;
        margin-top: auto;
    }

    .session-sidebar {
        display: none;
        position: absolute;
        inset: 0 auto 0 var(--rail-width);
        width: min(250px, calc(100% - var(--rail-width)));
        z-index: 2;
    }

    .session-sidebar.is-open {
        display: flex;
    }

    .sidebar-close {
        display: grid;
        place-items: center;
        width: 32px;
        height: 32px;
        color: var(--workspace-muted);
        border: 0;
        border-radius: 8px;
        background: transparent;
        cursor: pointer;
    }

    .sidebar-scrim {
        display: block;
        position: absolute;
        inset: 0 0 0 var(--rail-width);
        z-index: 1;
        border: 0;
        background: #24272944;
    }

    .layout-main:not(.layout-chat) {
        padding: 12px;
    }

    .history-delete {
        opacity: 1;
    }
}
</style>
