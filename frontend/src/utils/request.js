import axios from 'axios'
import { ElMessage } from 'element-plus'
import { getRequestToken, logout, requireCurrentToken } from './auth'

const service = axios.create({
    baseURL: import.meta.env.VITE_API_BASE_URL || '',
    timeout: 30000
})

service.interceptors.request.use(
    (config) => {
        const token = getRequestToken()
        config.authToken = token
        if (token) config.headers.Authorization = `Bearer ${token}`
        return config
    },
    (error) => { throw error },
    { synchronous: true }
)

service.interceptors.response.use(
    (res) => {
        requireCurrentToken(res.config.authToken)
        const data = res.data
        if (data.code !== 200) {
            const error = new Error(data.message || '请求失败')
            error.code = data.code
            if (data.code === 401) logout()
            if (!res.config.silent) ElMessage.error(error.message)
            return Promise.reject(error)
        }
        return data
    },
    (error) => {
        if (error.config) requireCurrentToken(error.config.authToken)
        if (error.response?.status === 401) logout()
        const message = error.response?.data?.message || '网络异常，请检查后端服务'
        if (!error.config?.silent) ElMessage.error(message)
        error.message = message
        return Promise.reject(error)
    }
)

export default service
