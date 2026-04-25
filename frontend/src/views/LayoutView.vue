<template>
  <el-container class="layout-container">
    <el-aside width="260px" class="layout-aside">
      <div class="aside-header">
        <div class="brand">
          <div class="brand-icon">AI</div>
          <span class="brand-name">智能文档助手</span>
        </div>
      </div>
      <el-menu :default-active="currentRoute" router class="aside-menu">
        <el-menu-item index="/qa">
          <el-icon><ChatDotRound /></el-icon>
          <span>智能问答</span>
        </el-menu-item>
        <el-menu-item index="/knowledge">
          <el-icon><Folder /></el-icon>
          <span>知识库管理</span>
        </el-menu-item>
        <el-menu-item index="/graph">
          <el-icon><Share /></el-icon>
          <span>知识图谱</span>
        </el-menu-item>
        <el-menu-item v-if="authStore.isSuperAdmin" index="/users">
          <el-icon><UserFilled /></el-icon>
          <span>用户管理</span>
        </el-menu-item>
        <el-menu-item v-if="authStore.isAdmin" index="/admin">
          <el-icon><Setting /></el-icon>
          <span>系统管理</span>
        </el-menu-item>
        <el-menu-item v-if="authStore.isAdmin" index="/monitor">
          <el-icon><DataAnalysis /></el-icon>
          <span>系统监控</span>
        </el-menu-item>
        <el-menu-item index="/profile">
          <el-icon><User /></el-icon>
          <span>个人中心</span>
        </el-menu-item>
      </el-menu>
      <div class="aside-footer">
        <div class="user-info">
          <el-avatar :size="32" class="user-avatar">{{ authStore.user?.username?.charAt(0) }}</el-avatar>
          <span class="username">{{ authStore.user?.username }}</span>
        </div>
        <el-button text class="logout-btn" @click="handleLogout">退出</el-button>
      </div>
    </el-aside>
    <el-main class="layout-main">
      <router-view />
    </el-main>
  </el-container>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { ChatDotRound, Folder, User, UserFilled, DataAnalysis, Share, Setting } from '@element-plus/icons-vue'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()

const currentRoute = computed(() => route.path)

function handleLogout() {
  authStore.logout()
  router.push('/login')
}
</script>

<style scoped>
.layout-container {
  height: 100vh;
}

.layout-aside {
  background: linear-gradient(180deg, #1a1a2e 0%, #16213e 100%);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-right: none;
}

.aside-header {
  padding: 24px 20px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.06);
}

.brand {
  display: flex;
  align-items: center;
  gap: 12px;
}

.brand-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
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
  font-size: 16px;
  font-weight: 600;
}

.aside-menu {
  flex: 1;
  border-right: none;
  background: transparent;
  padding: 8px;
}

.aside-menu .el-menu-item {
  color: rgba(255, 255, 255, 0.55);
  border-radius: 10px;
  margin-bottom: 2px;
  height: 44px;
  line-height: 44px;
  transition: all 0.2s;
}

.aside-menu .el-menu-item:hover {
  background: rgba(255, 255, 255, 0.08);
  color: rgba(255, 255, 255, 0.9);
}

.aside-menu .el-menu-item.is-active {
  background: rgba(79, 70, 229, 0.25);
  color: #a5b4fc;
}

.aside-menu .el-menu-item .el-icon {
  font-size: 18px;
}

.aside-footer {
  padding: 16px 20px;
  border-top: 1px solid rgba(255, 255, 255, 0.06);
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.user-info {
  display: flex;
  align-items: center;
  gap: 10px;
}

.user-avatar {
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  color: white;
  font-weight: 600;
}

.username {
  color: rgba(255, 255, 255, 0.75);
  font-size: 14px;
}

.logout-btn {
  color: rgba(255, 255, 255, 0.4);
  font-size: 13px;
}

.logout-btn:hover {
  color: rgba(255, 255, 255, 0.8);
}

.layout-main {
  background: #f8f9fc;
  padding: 0;
  overflow: hidden;
}
</style>
