// 沿用原项目保存 token、用户信息的方式
const TOKEN_KEY = 'token'
const USER_KEY = 'userInfo'
let activeToken = getToken()

window.addEventListener('storage', (event) => {
    if (event.key === TOKEN_KEY || event.key === null) activeToken = getToken()
})

export function getToken() {
    return localStorage.getItem(TOKEN_KEY)
}

export function requireCurrentToken(token) {
    if (token !== getToken()) throw new DOMException('登录身份已切换', 'AbortError')
}

export function getRequestToken() {
    // 跨标签页通知到达前，旧页面不能使用新账号的凭据提交请求。
    requireCurrentToken(activeToken)
    return activeToken
}

export function setToken(token) {
    localStorage.setItem(TOKEN_KEY, token)
    activeToken = token
}

export function removeToken() {
    localStorage.removeItem(TOKEN_KEY)
    activeToken = null
}

export function getUserInfo() {
    const user = localStorage.getItem(USER_KEY)
    try {
        return user ? JSON.parse(user) : null
    } catch {
        return null
    }
}

export function setUserInfo(userInfo) {
    localStorage.setItem(USER_KEY, JSON.stringify(userInfo))
}

export function removeUserInfo() {
    localStorage.removeItem(USER_KEY)
}

export function logout() {
    removeToken()
    removeUserInfo()
    window.dispatchEvent(new Event('auth:logout'))
}
