<template>
  <div class="profile-container">
    <div class="profile-card">
      <h2>个人中心</h2>

      <div class="profile-section">
        <h3>基本信息</h3>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="用户名">{{ authStore.user?.username }}</el-descriptions-item>
          <el-descriptions-item label="邮箱">{{ authStore.user?.email || '-' }}</el-descriptions-item>
          <el-descriptions-item label="角色">{{ roleLabel(authStore.user?.role) }}</el-descriptions-item>
          <el-descriptions-item label="注册时间">{{ formatDate(authStore.user?.created_at) }}</el-descriptions-item>
        </el-descriptions>
      </div>

      <div class="profile-section">
        <h3>修改密码</h3>
        <el-form :model="passwordForm" label-width="100px" style="max-width: 400px">
          <el-form-item label="原密码">
            <el-input v-model="passwordForm.old_password" type="password" show-password />
          </el-form-item>
          <el-form-item label="新密码">
            <el-input v-model="passwordForm.new_password" type="password" show-password />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :loading="changingPassword" @click="handleChangePassword">
              修改密码
            </el-button>
          </el-form-item>
        </el-form>
      </div>

      <div class="profile-section">
        <h3>Token使用统计</h3>
        <el-table :data="tokenUsage.daily_usage" stripe style="width: 100%">
          <el-table-column prop="date" label="日期" />
          <el-table-column prop="tokens" label="Token消耗" />
          <el-table-column prop="requests" label="请求数" />
        </el-table>
        <div class="usage-summary">
          <span>总计: {{ tokenUsage.total_tokens }} Tokens / {{ tokenUsage.total_requests }} 次请求</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useAuthStore } from '../stores/auth'
import { userApi } from '../api'
import { ElMessage } from 'element-plus'

const authStore = useAuthStore()
const changingPassword = ref(false)
const tokenUsage = ref({ total_tokens: 0, total_requests: 0, daily_usage: [] })

const passwordForm = ref({
  old_password: '',
  new_password: '',
})

onMounted(async () => {
  if (authStore.user?.id) {
    try {
      const res = await userApi.getTokenUsage(authStore.user.id)
      if (res.code === 200) {
        tokenUsage.value = res.data
      }
    } catch (e) {
      // ignore
    }
  }
})

async function handleChangePassword() {
  if (!passwordForm.value.old_password || !passwordForm.value.new_password) {
    ElMessage.warning('请填写原密码和新密码')
    return
  }
  changingPassword.value = true
  try {
    const res = await userApi.changePassword(authStore.user.id, passwordForm.value)
    if (res.code === 200) {
      ElMessage.success('密码修改成功')
      passwordForm.value = { old_password: '', new_password: '' }
    } else {
      ElMessage.error(res.message || '修改失败')
    }
  } catch (e) {
    ElMessage.error('修改失败')
  } finally {
    changingPassword.value = false
  }
}

function formatDate(dateStr) {
  if (!dateStr) return '-'
  return new Date(dateStr).toLocaleString('zh-CN')
}

function roleLabel(role) {
  const map = { super_admin: '超级管理员', admin: '管理员', user: '普通用户' }
  return map[role] || role
}
</script>

<style scoped>
.profile-container {
  padding: 28px 32px;
  height: 100vh;
  overflow-y: auto;
  background: #f8f9fc;
}

.profile-card {
  max-width: 800px;
  margin: 0 auto;
  background: white;
  border-radius: 16px;
  padding: 36px;
  border: 1px solid #eef0f4;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.04);
}

.profile-card h2 {
  margin: 0 0 28px;
  color: #1a1a2e;
  font-size: 22px;
  font-weight: 600;
}

.profile-section {
  margin-bottom: 36px;
}

.profile-section h3 {
  margin: 0 0 16px;
  color: #1a1a2e;
  font-size: 16px;
  font-weight: 600;
}

.profile-section :deep(.el-descriptions) {
  border-radius: 10px;
  overflow: hidden;
}

.profile-section :deep(.el-table) {
  border-radius: 10px;
  overflow: hidden;
}

.usage-summary {
  margin-top: 14px;
  font-size: 14px;
  color: #909399;
}
</style>
