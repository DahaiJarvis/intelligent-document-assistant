import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { authApi } from '../api'

function _getCsrfTokenFromCookie() {
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/)
  return match ? decodeURIComponent(match[1]) : ''
}

function _extractCsrfTokenPart(cookieValue) {
  if (!cookieValue) return ''
  return cookieValue.split('.')[0]
}

export const useAuthStore = defineStore('auth', () => {
  const user = ref(JSON.parse(sessionStorage.getItem('user') || 'null'))
  const csrfToken = ref(_extractCsrfTokenPart(_getCsrfTokenFromCookie()))
  const _isAuthChecked = ref(false)

  const isAuthenticated = computed(() => !!user.value)
  const isAdmin = computed(() => user.value?.role === 'admin' || user.value?.role === 'super_admin')
  const isSuperAdmin = computed(() => user.value?.role === 'super_admin')

  async function login(username, password) {
    const res = await authApi.login({ username, password })
    if (res.code === 200) {
      const { user: userData, csrf_token } = res.data
      user.value = userData
      csrfToken.value = csrf_token
      sessionStorage.setItem('user', JSON.stringify(userData))
    }
    return res
  }

  async function register(username, email, password) {
    return await authApi.register({ username, email, password })
  }

  function logout() {
    user.value = null
    csrfToken.value = ''
    sessionStorage.removeItem('user')
    authApi.logout().catch(() => {})
  }

  async function checkAuth() {
    if (_isAuthChecked.value && user.value) return true
    try {
      const res = await authApi.getMe()
      if (res.code === 200) {
        user.value = res.data
        sessionStorage.setItem('user', JSON.stringify(res.data))
        csrfToken.value = _extractCsrfTokenPart(_getCsrfTokenFromCookie())
        _isAuthChecked.value = true
        return true
      }
    } catch {
      user.value = null
      sessionStorage.removeItem('user')
    }
    _isAuthChecked.value = true
    return false
  }

  async function refreshAccessToken() {
    try {
      const res = await authApi.refresh()
      if (res.code === 200 && res.data?.csrf_token) {
        csrfToken.value = res.data.csrf_token
      }
      return res.code === 200
    } catch {
      return false
    }
  }

  return {
    user, csrfToken, isAuthenticated, isAdmin, isSuperAdmin,
    login, register, logout, checkAuth, refreshAccessToken,
  }
})
