/**
 * i18n国际化配置
 *
 * 功能：
 * 1. 支持中文（zh-CN）和英文（en-US）两种语言
 * 2. 默认语言跟随浏览器语言设置
 * 3. 用户手动切换语言后持久化到localStorage
 * 4. 提供语言切换的API供组件使用
 *
 * 使用方式：
 * - 模板中：{{ $t('common.save') }}
 * - 脚本中：import { useI18n } from 'vue-i18n'; const { t } = useI18n()
 * - 切换语言：i18n.global.locale.value = 'en-US'
 */

import { createI18n } from 'vue-i18n'
import zhCN from './locales/zh-CN'
import enUS from './locales/en-US'

const STORAGE_KEY = 'ida_locale'

function detectLocale() {
  const stored = localStorage.getItem(STORAGE_KEY)
  if (stored && ['zh-CN', 'en-US'].includes(stored)) {
    return stored
  }

  const browserLang = navigator.language || navigator.userLanguage
  if (browserLang.startsWith('zh')) {
    return 'zh-CN'
  }
  return 'en-US'
}

const i18n = createI18n({
  legacy: false,
  locale: detectLocale(),
  fallbackLocale: 'zh-CN',
  messages: {
    'zh-CN': zhCN,
    'en-US': enUS,
  },
})

export function setLocale(locale) {
  i18n.global.locale.value = locale
  localStorage.setItem(STORAGE_KEY, locale)
  document.documentElement.setAttribute('lang', locale)
}

export function getLocale() {
  return i18n.global.locale.value
}

export const SUPPORTED_LOCALES = [
  { value: 'zh-CN', label: '简体中文' },
  { value: 'en-US', label: 'English' },
]

export default i18n
