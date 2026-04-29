<template>
  <el-container class="layout-container">
    <!-- 移动端侧边栏遮罩层，点击可关闭侧边栏 -->
    <div
      v-if="themeStore.isMobile && !themeStore.sidebarCollapsed"
      class="sidebar-overlay"
      @click="themeStore.toggleSidebar"
    ></div>
    <el-aside
      :width="themeStore.sidebarCollapsed ? '64px' : '220px'"
      class="layout-aside"
      :class="{ collapsed: themeStore.sidebarCollapsed, mobile: themeStore.isMobile }"
    >
      <div class="aside-header">
        <div class="brand">
          <div class="brand-icon">AI</div>
          <span v-show="!themeStore.sidebarCollapsed" class="brand-name">{{ t('nav.brand') }}</span>
        </div>
      </div>
      <el-menu
        :default-active="currentRoute"
        :collapse="themeStore.sidebarCollapsed"
        router
        class="aside-menu"
      >
        <el-menu-item index="/qa">
          <el-icon><ChatDotRound /></el-icon>
          <span>{{ t('nav.qa') }}</span>
        </el-menu-item>
        <el-menu-item index="/knowledge">
          <el-icon><Folder /></el-icon>
          <span>{{ t('nav.knowledge') }}</span>
        </el-menu-item>
        <el-menu-item index="/workflow">
          <el-icon><Connection /></el-icon>
          <span>{{ t('nav.workflow') }}</span>
        </el-menu-item>
        <el-menu-item index="/graph">
          <el-icon><Share /></el-icon>
          <span>{{ t('nav.graph') }}</span>
        </el-menu-item>
        <el-menu-item index="/finance">
          <el-icon><Money /></el-icon>
          <span>{{ t('nav.finance') }}</span>
        </el-menu-item>
        <el-menu-item index="/legal">
          <el-icon><Briefcase /></el-icon>
          <span>{{ t('nav.legal') }}</span>
        </el-menu-item>
        <el-menu-item index="/compliance">
          <el-icon><Lock /></el-icon>
          <span>{{ t('nav.compliance') }}</span>
        </el-menu-item>
        <el-menu-item index="/collaboration">
          <el-icon><Operation /></el-icon>
          <span>{{ t('nav.collaboration') }}</span>
        </el-menu-item>
        <el-menu-item index="/gov-medical">
          <el-icon><FirstAidKit /></el-icon>
          <span>{{ t('nav.govMedical') }}</span>
        </el-menu-item>
        <el-menu-item index="/platform">
          <el-icon><Opportunity /></el-icon>
          <span>{{ t('nav.platform') }}</span>
        </el-menu-item>
        <el-menu-item v-if="authStore.isSuperAdmin" index="/users">
          <el-icon><UserFilled /></el-icon>
          <span>{{ t('nav.users') }}</span>
        </el-menu-item>
        <el-menu-item v-if="authStore.isAdmin" index="/admin">
          <el-icon><Setting /></el-icon>
          <span>{{ t('nav.admin') }}</span>
        </el-menu-item>
        <el-menu-item v-if="authStore.isAdmin" index="/monitor">
          <el-icon><DataAnalysis /></el-icon>
          <span>{{ t('nav.monitor') }}</span>
        </el-menu-item>
        <el-menu-item index="/profile">
          <el-icon><User /></el-icon>
          <span>{{ t('nav.profile') }}</span>
        </el-menu-item>
      </el-menu>
      <div class="aside-footer">
        <div class="user-info" v-show="!themeStore.sidebarCollapsed">
          <el-avatar :size="32" class="user-avatar">{{ authStore.user?.username?.charAt(0) }}</el-avatar>
          <span class="username">{{ authStore.user?.username }}</span>
        </div>
        <el-button text class="logout-btn" @click="handleLogout">
          <el-icon><SwitchButton /></el-icon>
          <span v-show="!themeStore.sidebarCollapsed">{{ t('nav.logout') }}</span>
        </el-button>
      </div>
    </el-aside>

    <div class="layout-right" :class="{ 'sidebar-collapsed': themeStore.sidebarCollapsed }">
      <header class="layout-header">
        <div class="header-left">
          <el-button text class="collapse-btn" @click="themeStore.toggleSidebar">
            <el-icon :size="18">
              <Fold v-if="!themeStore.sidebarCollapsed" />
              <Expand v-else />
            </el-icon>
          </el-button>
        </div>
        <div class="header-right">
          <el-dropdown @command="handleLocaleChange" class="locale-dropdown">
            <el-button text>
              <el-icon :size="18"><Operation /></el-icon>
            </el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="zh-CN" :class="{ active: currentLocale === 'zh-CN' }">简体中文</el-dropdown-item>
                <el-dropdown-item command="en-US" :class="{ active: currentLocale === 'en-US' }">English</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <el-button text class="theme-toggle" @click="themeStore.toggleDark">
            <el-icon :size="18">
              <Sunny v-if="themeStore.isDark" />
              <Moon v-else />
            </el-icon>
          </el-button>
          <el-popover placement="bottom-end" :width="280" trigger="click">
            <template #reference>
              <el-button text>
                <el-icon :size="18"><Brush /></el-icon>
              </el-button>
            </template>
            <ThemeSettings />
          </el-popover>
        </div>
      </header>
      <main class="layout-main">
        <router-view />
      </main>
    </div>
  </el-container>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useAuthStore } from '../stores/auth'
import { useThemeStore } from '../stores/theme'
import { setLocale, getLocale } from '../i18n'
import ThemeSettings from '../components/common/ThemeSettings.vue'
import {
  ChatDotRound, Folder, User, UserFilled, DataAnalysis,
  Share, Setting, Connection, Fold, Expand, Sunny, Moon,
  Brush, SwitchButton, Operation, Money, Briefcase, Lock, FirstAidKit, Opportunity,
} from '@element-plus/icons-vue'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()       // 认证状态管理（用户信息、角色判断）
const themeStore = useThemeStore()     // 主题状态管理（暗色模式、侧边栏折叠、移动端适配）
const { t } = useI18n()                // 国际化翻译函数

// 当前路由路径，用于侧边栏菜单高亮
const currentRoute = computed(() => route.path)
// 当前语言标识，用于语言切换下拉框高亮
const currentLocale = computed(() => getLocale())

/** 切换界面语言 */
function handleLocaleChange(locale) {
  setLocale(locale)
}

/** 退出登录，清除认证状态并跳转登录页 */
function handleLogout() {
  authStore.logout()
  router.push('/login')
}
</script>

<style scoped>
.layout-container {
  height: 100vh;
  overflow: hidden;
  position: relative;
}

.sidebar-overlay {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: rgba(0, 0, 0, 0.5);
  z-index: 999;
}

.layout-aside {
  background: var(--ida-sidebar-bg);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  transition: width var(--ida-transition-normal);
  border-right: none;
  flex-shrink: 0;
}

.layout-aside.collapsed .aside-header {
  padding: 16px 0;
  justify-content: center;
}

.layout-aside.mobile {
  position: fixed;
  z-index: 1000;
  height: 100vh;
  transform: translateX(-100%);
  transition: transform var(--ida-transition-normal);
}

.layout-aside.mobile:not(.collapsed) {
  transform: translateX(0);
}

.aside-header {
  padding: 20px 16px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.06);
  display: flex;
  align-items: center;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  overflow: hidden;
}

.brand-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: linear-gradient(135deg, var(--ida-primary), var(--ida-primary-dark-2));
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 700;
  color: white;
  flex-shrink: 0;
}

.brand-name {
  color: #fff;
  font-size: 15px;
  font-weight: 600;
  white-space: nowrap;
}

.aside-menu {
  flex: 1;
  border-right: none;
  background: transparent;
  padding: 8px;
  overflow-y: auto;
}

.aside-menu .el-menu-item {
  color: var(--ida-sidebar-text);
  border-radius: 8px;
  margin-bottom: 2px;
  height: 42px;
  line-height: 42px;
  transition: all var(--ida-transition-fast);
}

.aside-menu .el-menu-item:hover {
  background: rgba(255, 255, 255, 0.08);
  color: rgba(255, 255, 255, 0.9);
}

.aside-menu .el-menu-item.is-active {
  background: rgba(64, 158, 255, 0.2);
  color: var(--ida-sidebar-active-text);
}

.aside-menu .el-menu-item .el-icon {
  font-size: 18px;
}

.aside-footer {
  padding: 12px 16px;
  border-top: 1px solid rgba(255, 255, 255, 0.06);
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.user-info {
  display: flex;
  align-items: center;
  gap: 8px;
  overflow: hidden;
}

.user-avatar {
  background: linear-gradient(135deg, var(--ida-primary), var(--ida-primary-dark-2));
  color: white;
  font-weight: 600;
  flex-shrink: 0;
}

.username {
  color: rgba(255, 255, 255, 0.75);
  font-size: 13px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.logout-btn {
  color: rgba(255, 255, 255, 0.4);
  font-size: 13px;
}

.logout-btn:hover {
  color: rgba(255, 255, 255, 0.8);
}

.layout-right {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  transition: margin-left var(--ida-transition-normal);
}

.layout-header {
  height: var(--ida-header-height);
  background: var(--ida-header-bg);
  border-bottom: 1px solid var(--ida-border-light);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--ida-spacing-md);
  flex-shrink: 0;
  box-shadow: var(--ida-shadow-sm);
}

.header-left,
.header-right {
  display: flex;
  align-items: center;
  gap: 4px;
}

.collapse-btn {
  color: var(--ida-text-regular);
}

.theme-toggle {
  color: var(--ida-text-regular);
}

.locale-dropdown {
  cursor: pointer;
}

.locale-dropdown .el-button {
  color: var(--ida-text-regular);
}

:deep(.el-dropdown-menu__item.active) {
  color: var(--ida-primary);
  font-weight: 600;
}

.layout-main {
  flex: 1;
  background: var(--ida-bg-page);
  overflow: auto;
}

@media (max-width: 768px) {
  .layout-aside {
    position: fixed;
    z-index: 1000;
    height: 100vh;
  }

  .layout-right {
    margin-left: 0 !important;
  }

  .layout-header {
    padding: 0 var(--ida-spacing-sm);
  }
}
</style>
