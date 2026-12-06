import { createRouter, createWebHistory } from 'vue-router'
import { getCurrentUserApi } from '@/api/user'
import { getToken, getUserInfo } from '@/utils/auth'
import { ROLE_ADMIN } from '@/utils/constants'
import { canManageAgents } from '@/utils/permission'
import { useUser } from '@/utils/user'

const router = createRouter({
    history: createWebHistory(import.meta.env.BASE_URL),
    routes: [
        { path: '/', redirect: '/manager/home' },
        { path: '/login', name: 'Login', component: () => import('@/views/Login.vue') },
        {
            path: '/manager',
            component: () => import('@/layouts/Layout.vue'),
            children: [
                { path: '', redirect: '/manager/home' },
                { path: 'home', name: 'AIChat', component: () => import('@/views/AIChat.vue') },
                {
                    path: 'ai-chat',
                    redirect: (to) => ({ name: 'AIChat', query: to.query, hash: to.hash })
                },
                {
                    path: 'knowledge-base',
                    name: 'KnowledgeBase',
                    meta: { adminOnly: true },
                    component: () => import('@/views/KnowledgeBase.vue')
                },
                {
                    path: 'agents',
                    name: 'AgentManagement',
                    meta: { agentManagerOnly: true },
                    component: () => import('@/views/AgentManagement.vue')
                },
                {
                    path: 'user-permissions',
                    name: 'UserPermissions',
                    meta: { adminOnly: true },
                    component: () => import('@/views/UserPermissions.vue')
                },
                {
                    path: 'invoice',
                    name: 'Invoice',
                    component: () => import('@/views/Invoice.vue')
                },
                {
                    path: 'bank-transaction',
                    name: 'BankTransaction',
                    component: () => import('@/views/BankTransaction.vue')
                },
                {
                    path: 'uploaded-files',
                    name: 'UploadedFiles',
                    component: () => import('@/views/UploadedFiles.vue')
                },
                {
                    path: 'pending-issues',
                    name: 'PendingIssues',
                    component: () => import('@/views/PendingIssues.vue')
                },
                {
                    path: 'memory',
                    name: 'PersonalMemory',
                    component: () => import('@/views/PersonalMemory.vue')
                }
            ]
        },
        { path: '/:pathMatch(.*)*', redirect: '/manager/home' }
    ]
})

router.beforeEach(async (to) => {
    if (to.path !== '/login' && !getToken()) {
        return { path: '/login', query: { redirect: to.fullPath } }
    }
    // 守卫先用缓存身份拦一层，Layout 取到最新用户信息后还会再校验一次。
    if (to.meta.adminOnly && getUserInfo()?.role !== ROLE_ADMIN) {
        return { path: '/manager/home' }
    }
    if (to.meta.agentManagerOnly) {
        try {
            const { data } = await getCurrentUserApi()
            useUser().updateUser(data)
            if (!canManageAgents(data)) return { name: 'AIChat' }
        } catch {
            return getToken() ? { name: 'AIChat' } : { path: '/login', query: { redirect: to.fullPath } }
        }
    }
    return true
})

window.addEventListener('auth:logout', () => {
    const route = router.currentRoute.value
    if (route.path.startsWith('/manager')) {
        router.replace({ path: '/login', query: { redirect: route.fullPath } })
    }
})

export default router
