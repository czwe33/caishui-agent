<template>
    <main class="login-page">
        <el-card class="login-card" shadow="never">
            <h1>财税智能助手</h1>
            <el-form :model="form" @submit.prevent="login">
                <el-form-item>
                    <el-input
                        v-model.trim="form.username"
                        aria-label="账号"
                        placeholder="请输入用户编号"
                        autocomplete="username"
                        :prefix-icon="User"
                        size="large"
                        :maxlength="32"
                    />
                </el-form-item>
                <el-form-item>
                    <el-input
                        v-model="form.password"
                        aria-label="密码"
                        placeholder="请输入密码"
                        autocomplete="current-password"
                        :prefix-icon="Lock"
                        type="password"
                        size="large"
                        :maxlength="256"
                        show-password
                    />
                </el-form-item>
                <el-button
                    class="login-submit"
                    native-type="submit"
                    type="primary"
                    size="large"
                    :disabled="!form.username || !form.password"
                    :loading="loading"
                    >登录</el-button
                >
            </el-form>
        </el-card>
    </main>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { Lock, User } from '@element-plus/icons-vue'
import { useRoute, useRouter } from 'vue-router'
import { loginApi } from '@/api/auth'
import { useUser } from '@/utils/user'

const route = useRoute()
const router = useRouter()
const { saveLoginData } = useUser()
const form = reactive({ username: '', password: '' })
const loading = ref(false)

const login = async () => {
    if (loading.value || !form.username || !form.password) return
    loading.value = true
    try {
        const result = await loginApi(form)
        saveLoginData(result.data)
        const redirect = route.query.redirect
        const destination = typeof redirect === 'string' && redirect.startsWith('/manager/')
            ? router.resolve(redirect) : null
        const opensChat = destination?.name === 'AIChat' || destination?.matched.at(-1)?.path === '/manager/ai-chat'
        await router.replace(destination && !opensChat ? redirect : { name: 'AIChat' })
    } catch {
        // 请求拦截器已提示失败原因。
    } finally {
        loading.value = false
    }
}
</script>

<style scoped>
.login-page {
    min-height: 100dvh;
    display: grid;
    place-items: center;
    padding: 20px;
    background: var(--workspace-canvas);
}

.login-card {
    width: min(400px, 100%);
    padding: 12px;
}

.login-card h1 {
    margin: 0 0 24px;
    text-align: center;
    font-size: 24px;
}

.login-submit {
    width: 100%;
}
</style>
