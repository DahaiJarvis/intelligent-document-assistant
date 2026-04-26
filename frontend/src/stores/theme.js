/**
 * 主题管理Store - 管理暗色模式、主题色和布局设置
 *
 * 功能：
 * 1. 暗色模式切换（自动检测系统偏好 + 手动切换 + 持久化）
 * 2. 主题色自定义
 * 3. 侧边栏折叠状态
 * 4. 响应式布局状态
 *
 * 持久化策略：
 * - 使用localStorage存储用户偏好
 * - 键名前缀：ida_theme_
 */

import { defineStore } from 'pinia'
import { ref, watch } from 'vue'

const STORAGE_KEYS = {
  darkMode: 'ida_theme_dark_mode',
  primaryColor: 'ida_theme_primary_color',
  sidebarCollapsed: 'ida_theme_sidebar_collapsed',
}

function getStoredValue(key, defaultValue) {
  try {
    const stored = localStorage.getItem(key)
    return stored !== null ? JSON.parse(stored) : defaultValue
  } catch {
    return defaultValue
  }
}

function setStoredValue(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // localStorage不可用时静默失败
  }
}

function getSystemDarkPreference() {
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false
}

export const useThemeStore = defineStore('theme', () => {
  const isDark = ref(getStoredValue(STORAGE_KEYS.darkMode, getSystemDarkPreference()))
  const primaryColor = ref(getStoredValue(STORAGE_KEYS.primaryColor, '#409eff'))
  const sidebarCollapsed = ref(getStoredValue(STORAGE_KEYS.sidebarCollapsed, false))
  const isMobile = ref(window.innerWidth < 768)

  function applyDarkMode(dark) {
    if (dark) {
      document.documentElement.classList.add('dark')
    } else {
      document.documentElement.classList.remove('dark')
    }
  }

  function applyPrimaryColor(color) {
    document.documentElement.style.setProperty('--ida-primary', color)
    document.documentElement.style.setProperty('--el-color-primary', color)

    const r = parseInt(color.slice(1, 3), 16)
    const g = parseInt(color.slice(3, 5), 16)
    const b = parseInt(color.slice(5, 7), 16)

    const mix = (weight, base) => {
      const br = base === 'white' ? 255 : 0
      const bg = base === 'white' ? 255 : 0
      const bb = base === 'white' ? 255 : 0
      return `rgb(${Math.round(r * (1 - weight) + br * weight)}, ${Math.round(g * (1 - weight) + bg * weight)}, ${Math.round(b * (1 - weight) + bb * weight)})`
    }

    document.documentElement.style.setProperty('--ida-primary-light-3', mix(0.3, 'white'))
    document.documentElement.style.setProperty('--ida-primary-light-5', mix(0.5, 'white'))
    document.documentElement.style.setProperty('--ida-primary-light-7', mix(0.7, 'white'))
    document.documentElement.style.setProperty('--ida-primary-light-9', mix(0.9, 'white'))
    document.documentElement.style.setProperty('--ida-primary-dark-2', mix(0.2, 'black'))

    document.documentElement.style.setProperty('--el-color-primary-light-3', mix(0.3, 'white'))
    document.documentElement.style.setProperty('--el-color-primary-light-5', mix(0.5, 'white'))
    document.documentElement.style.setProperty('--el-color-primary-light-7', mix(0.7, 'white'))
    document.documentElement.style.setProperty('--el-color-primary-light-9', mix(0.9, 'white'))
    document.documentElement.style.setProperty('--el-color-primary-dark-2', mix(0.2, 'black'))
  }

  function toggleDark() {
    isDark.value = !isDark.value
  }

  function setDarkMode(dark) {
    isDark.value = dark
  }

  function setPrimaryColor(color) {
    if (/^#[0-9a-fA-F]{6}$/.test(color)) {
      primaryColor.value = color
    }
  }

  function toggleSidebar() {
    sidebarCollapsed.value = !sidebarCollapsed.value
  }

  function setSidebarCollapsed(collapsed) {
    sidebarCollapsed.value = collapsed
  }

  function updateMobileState() {
    isMobile.value = window.innerWidth < 768
    if (isMobile.value) {
      sidebarCollapsed.value = true
    }
  }

  watch(isDark, (val) => {
    applyDarkMode(val)
    setStoredValue(STORAGE_KEYS.darkMode, val)
  })

  watch(primaryColor, (val) => {
    applyPrimaryColor(val)
    setStoredValue(STORAGE_KEYS.primaryColor, val)
  })

  watch(sidebarCollapsed, (val) => {
    setStoredValue(STORAGE_KEYS.sidebarCollapsed, val)
  })

  applyDarkMode(isDark.value)
  applyPrimaryColor(primaryColor.value)

  if (typeof window !== 'undefined') {
    window.addEventListener('resize', updateMobileState)

    const mediaQuery = window.matchMedia('(prefers-color-scheme: dark)')
    mediaQuery.addEventListener('change', (e) => {
      const stored = getStoredValue(STORAGE_KEYS.darkMode, null)
      if (stored === null) {
        isDark.value = e.matches
      }
    })
  }

  return {
    isDark,
    primaryColor,
    sidebarCollapsed,
    isMobile,
    toggleDark,
    setDarkMode,
    setPrimaryColor,
    toggleSidebar,
    setSidebarCollapsed,
    updateMobileState,
  }
})
