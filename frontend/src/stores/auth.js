import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { authApi } from '../api'

export const useAuthStore = defineStore('auth', () => {
  const user = ref(JSON.parse(localStorage.getItem('user') || 'null'))
  const accessToken = ref(localStorage.getItem('access_token') || '')
  const refreshToken = ref(localStorage.getItem('refresh_token') || '')

  const isAuthenticated = computed(() => !!accessToken.value)
  const isAdmin = computed(() => user.value?.role === 'admin' || user.value?.role === 'super_admin')
  const isSuperAdmin = computed(() => user.value?.role === 'super_admin')

  async function login(username, password) {
    const res = await authApi.login({ username, password })
    if (res.code === 200) {
      const { user: userData, access_token, refresh_token } = res.data
      user.value = userData
      accessToken.value = access_token
      refreshToken.value = refresh_token
      localStorage.setItem('user', JSON.stringify(userData))
      localStorage.setItem('access_token', access_token)
      localStorage.setItem('refresh_token', refresh_token)
    }
    return res
  }

  async function register(username, email, password) {
    return await authApi.register({ username, email, password })
  }

  function logout() {
    user.value = null
    accessToken.value = ''
    refreshToken.value = ''
    localStorage.removeItem('user')
    localStorage.removeItem('access_token')
    localStorage.removeItem('refresh_token')
  }

  return { user, accessToken, refreshToken, isAuthenticated, isAdmin, isSuperAdmin, login, register, logout }
})
