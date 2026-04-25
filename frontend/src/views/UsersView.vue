<template>
  <div class="users-container">
    <div class="users-header">
      <h2>用户管理</h2>
      <el-button type="primary" @click="showCreateDialog">创建用户</el-button>
    </div>

    <el-table :data="users" stripe v-loading="loading" style="width: 100%">
      <el-table-column prop="username" label="用户名" width="150" />
      <el-table-column prop="email" label="邮箱" width="220" />
      <el-table-column prop="role" label="角色" width="140">
        <template #default="{ row }">
          <el-tag :type="roleTagType(row.role)">{{ roleLabel(row.role) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="is_active" label="状态" width="100">
        <template #default="{ row }">
          <el-tag :type="row.is_active ? 'success' : 'danger'" size="small">
            {{ row.is_active ? '启用' : '禁用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="created_at" label="创建时间" width="180">
        <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" min-width="240">
        <template #default="{ row }">
          <el-button
            v-if="row.role !== 'super_admin'"
            size="small"
            :type="row.is_active ? 'warning' : 'success'"
            @click="handleToggleActive(row)"
          >
            {{ row.is_active ? '禁用' : '启用' }}
          </el-button>
          <el-button
            v-if="row.role !== 'super_admin'"
            size="small"
            type="primary"
            @click="showResetPasswordDialog(row)"
          >
            重置密码
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="pagination-wrapper">
      <el-pagination
        v-model:current-page="currentPage"
        :page-size="20"
        :total="total"
        layout="total, prev, pager, next"
        @current-change="fetchUsers"
      />
    </div>

    <el-dialog v-model="createDialogVisible" title="创建用户" width="460px" destroy-on-close>
      <el-form :model="createForm" label-width="80px">
        <el-form-item label="用户名">
          <el-input v-model="createForm.username" placeholder="请输入用户名" />
        </el-form-item>
        <el-form-item label="邮箱">
          <el-input v-model="createForm.email" placeholder="请输入邮箱" />
        </el-form-item>
        <el-form-item label="密码">
          <el-input v-model="createForm.password" type="password" show-password placeholder="至少8位，含大小写字母和数字" />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="createForm.role" style="width: 100%">
            <el-option label="普通用户" value="user" />
            <el-option label="管理员" value="admin" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleCreate">确认创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="resetDialogVisible" title="重置密码" width="460px" destroy-on-close>
      <p style="margin-bottom: 16px; color: #606266;">
        为用户 <strong>{{ resetTargetUser?.username }}</strong> 设置新密码
      </p>
      <el-form :model="resetForm" label-width="80px">
        <el-form-item label="新密码">
          <el-input v-model="resetForm.new_password" type="password" show-password placeholder="至少8位，含大小写字母和数字" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="resetDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleResetPassword">确认重置</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { userApi } from '../api'
import { ElMessage, ElMessageBox } from 'element-plus'

const loading = ref(false)
const submitting = ref(false)
const users = ref([])
const total = ref(0)
const currentPage = ref(1)

const createDialogVisible = ref(false)
const resetDialogVisible = ref(false)
const resetTargetUser = ref(null)

const createForm = ref({ username: '', email: '', password: '', role: 'user' })
const resetForm = ref({ new_password: '' })

onMounted(() => {
  fetchUsers()
})

async function fetchUsers() {
  loading.value = true
  try {
    const res = await userApi.list(currentPage.value)
    if (res.code === 200) {
      users.value = res.data.users
      total.value = res.data.total
    }
  } catch (e) {
    ElMessage.error('获取用户列表失败')
  } finally {
    loading.value = false
  }
}

function showCreateDialog() {
  createForm.value = { username: '', email: '', password: '', role: 'user' }
  createDialogVisible.value = true
}

async function handleCreate() {
  const form = createForm.value
  if (!form.username || !form.password) {
    ElMessage.warning('用户名和密码不能为空')
    return
  }
  submitting.value = true
  try {
    const res = await userApi.create(form)
    if (res.code === 200) {
      ElMessage.success('用户创建成功')
      createDialogVisible.value = false
      fetchUsers()
    } else {
      ElMessage.error(res.message || '创建失败')
    }
  } catch (e) {
    ElMessage.error('创建请求失败')
  } finally {
    submitting.value = false
  }
}

function showResetPasswordDialog(user) {
  resetTargetUser.value = user
  resetForm.value = { new_password: '' }
  resetDialogVisible.value = true
}

async function handleResetPassword() {
  if (!resetForm.value.new_password) {
    ElMessage.warning('请输入新密码')
    return
  }
  submitting.value = true
  try {
    const res = await userApi.resetPassword(resetTargetUser.value.id, resetForm.value)
    if (res.code === 200) {
      ElMessage.success('密码重置成功')
      resetDialogVisible.value = false
    } else {
      ElMessage.error(res.message || '重置失败')
    }
  } catch (e) {
    ElMessage.error('重置请求失败')
  } finally {
    submitting.value = false
  }
}

async function handleToggleActive(user) {
  const action = user.is_active ? '禁用' : '启用'
  try {
    await ElMessageBox.confirm(`确定要${action}用户 ${user.username} 吗？`, '确认操作', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning',
    })
    const res = await userApi.toggleActive(user.id)
    if (res.code === 200) {
      ElMessage.success(res.message)
      fetchUsers()
    } else {
      ElMessage.error(res.message || '操作失败')
    }
  } catch {
    // 用户取消
  }
}

function roleLabel(role) {
  const map = { super_admin: '超级管理员', admin: '管理员', user: '普通用户' }
  return map[role] || role
}

function roleTagType(role) {
  const map = { super_admin: 'danger', admin: 'warning', user: 'info' }
  return map[role] || 'info'
}

function formatDate(dateStr) {
  if (!dateStr) return '-'
  return new Date(dateStr).toLocaleString('zh-CN')
}
</script>

<style scoped>
.users-container {
  padding: 28px 32px;
  height: 100vh;
  overflow-y: auto;
  background: #f8f9fc;
}

.users-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 24px;
}

.users-header h2 {
  margin: 0;
  color: #1a1a2e;
  font-size: 22px;
  font-weight: 600;
}

.users-header :deep(.el-button--primary) {
  border-radius: 10px;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  border: none;
  font-weight: 500;
}

.users-container :deep(.el-table) {
  border-radius: 12px;
  overflow: hidden;
}

.users-container :deep(.el-table th.el-table__cell) {
  background: #f8f9fc;
  color: #606266;
  font-weight: 600;
}

.pagination-wrapper {
  margin-top: 24px;
  display: flex;
  justify-content: flex-end;
}
</style>
