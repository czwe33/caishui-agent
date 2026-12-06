import { ref } from 'vue'
import { getUserInfo, setToken, setUserInfo } from './auth'

const userInfo = ref(getUserInfo())

export function useUser() {
    function updateUser(user) {
        setUserInfo(user)
        userInfo.value = user
    }

    function saveLoginData(data) {
        setToken(data.token)
        updateUser(data.user)
    }

    return { userInfo, updateUser, saveLoginData }
}
