<template>
  <div class="admin-container">
    <el-tabs v-model="activeTab" class="admin-tabs">
      <el-tab-pane label="部门管理" name="departments">
        <div class="tab-header">
          <el-button type="primary" @click="showDeptDialog()">创建部门</el-button>
        </div>
        <el-table :data="departments" stripe v-loading="deptLoading" style="width: 100%">
          <el-table-column prop="name" label="部门名称" min-width="150" />
          <el-table-column prop="description" label="描述" min-width="200" />
          <el-table-column prop="manager_name" label="负责人" width="120" />
          <el-table-column label="成员数" width="100">
            <template #default="{ row }">
              <el-button text type="primary" size="small" @click="showMembersDialog(row)">
                查看成员
              </el-button>
            </template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.status === 'active' ? 'success' : 'danger'" size="small">
                {{ row.status === 'active' ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="180">
            <template #default="{ row }">
              <el-button text size="small" type="primary" @click="showDeptDialog(row)">编辑</el-button>
              <el-button text size="small" type="danger" @click="handleDeleteDept(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="pagination-wrapper">
          <el-pagination
            v-model:current-page="deptPage"
            :page-size="20"
            :total="deptTotal"
            layout="total, prev, pager, next"
            @current-change="fetchDepartments"
          />
        </div>
      </el-tab-pane>

      <el-tab-pane label="知识库管理" name="knowledge-bases">
        <div class="tab-header">
          <el-select v-model="kbFilterLevel" placeholder="权限级别" clearable style="width: 150px; margin-right: 12px" @change="fetchAdminKBs">
            <el-option label="公司级" value="company" />
            <el-option label="部门级" value="department" />
            <el-option label="个人级" value="personal" />
          </el-select>
          <el-select v-model="kbFilterDept" placeholder="所属部门" clearable style="width: 180px" @change="fetchAdminKBs">
            <el-option v-for="d in departments" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
        </div>
        <el-table :data="adminKBs" stripe v-loading="kbLoading" style="width: 100%">
          <el-table-column prop="name" label="知识库名称" min-width="160" />
          <el-table-column prop="access_level" label="权限级别" width="100">
            <template #default="{ row }">
              <el-tag :type="accessLevelTagType(row.access_level)" size="small">
                {{ accessLevelLabel(row.access_level) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="department_name" label="所属部门" width="120" />
          <el-table-column prop="owner_name" label="所有者" width="100" />
          <el-table-column prop="document_count" label="文档数" width="80" />
          <el-table-column label="操作" width="160">
            <template #default="{ row }">
              <el-button text size="small" type="primary" @click="showKBPermDialog(row)">权限管理</el-button>
              <el-button text size="small" type="danger" @click="handleAdminDeleteKB(row.id)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="pagination-wrapper">
          <el-pagination
            v-model:current-page="kbPage"
            :page-size="20"
            :total="kbTotal"
            layout="total, prev, pager, next"
            @current-change="fetchAdminKBs"
          />
        </div>
      </el-tab-pane>

      <el-tab-pane label="审计日志" name="audit-logs">
        <div class="tab-header">
          <el-select v-model="auditFilterAction" placeholder="操作类型" clearable style="width: 150px; margin-right: 12px">
            <el-option label="创建" value="create" />
            <el-option label="更新" value="update" />
            <el-option label="删除" value="delete" />
            <el-option label="授权" value="grant_permission" />
            <el-option label="撤销" value="revoke_permission" />
            <el-option label="登录" value="login" />
            <el-option label="上传" value="upload" />
          </el-select>
          <el-select v-model="auditFilterResource" placeholder="资源类型" clearable style="width: 150px; margin-right: 12px">
            <el-option label="知识库" value="knowledge_base" />
            <el-option label="文档" value="document" />
            <el-option label="部门" value="department" />
            <el-option label="用户" value="user" />
            <el-option label="认证" value="auth" />
          </el-select>
          <el-button type="primary" @click="fetchAuditLogs">查询</el-button>
        </div>
        <el-table :data="auditLogs" stripe v-loading="auditLoading" style="width: 100%">
          <el-table-column prop="timestamp" label="时间" width="180">
            <template #default="{ row }">{{ formatDate(row.timestamp) }}</template>
          </el-table-column>
          <el-table-column prop="username" label="操作者" width="120" />
          <el-table-column prop="action" label="操作" width="140">
            <template #default="{ row }">
              <el-tag :type="actionTagType(row.action)" size="small">{{ actionLabel(row.action) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="resource_type" label="资源类型" width="100">
            <template #default="{ row }">{{ resourceLabel(row.resource_type) }}</template>
          </el-table-column>
          <el-table-column prop="resource_id" label="资源ID" width="120" show-overflow-tooltip />
          <el-table-column prop="detail" label="详情" min-width="200" show-overflow-tooltip />
          <el-table-column prop="ip_address" label="IP" width="130" />
          <el-table-column prop="status" label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.status === 'success' ? 'success' : 'danger'" size="small">
                {{ row.status === 'success' ? '成功' : '失败' }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
        <div class="pagination-wrapper">
          <el-pagination
            v-model:current-page="auditPage"
            :page-size="20"
            :total="auditTotal"
            layout="total, prev, pager, next"
            @current-change="fetchAuditLogs"
          />
        </div>
      </el-tab-pane>

      <el-tab-pane label="数据管理" name="data-management">
        <el-row :gutter="20">
          <el-col :span="12">
            <el-card shadow="hover">
              <template #header>
                <div style="display: flex; justify-content: space-between; align-items: center;">
                  <span>数据保留策略</span>
                  <div>
                    <el-button size="small" @click="previewRetention" :loading="retentionLoading">预览</el-button>
                    <el-button type="danger" size="small" @click="enforceRetention" :loading="retentionLoading">执行清理</el-button>
                  </div>
                </div>
              </template>
              <el-descriptions :column="1" border v-if="retentionPreview">
                <el-descriptions-item v-for="(count, type) in retentionPreview" :key="type" :label="dataTypeName(type)">
                  {{ count }} 条过期记录
                </el-descriptions-item>
              </el-descriptions>
              <el-empty v-else description="点击预览查看过期数据统计" />
            </el-card>
          </el-col>
          <el-col :span="12">
            <el-card shadow="hover">
              <template #header>
                <span>用户数据删除请求</span>
              </template>
              <div style="margin-bottom: 16px;">
                <el-form :inline="true">
                  <el-form-item label="用户ID">
                    <el-input v-model="deletionUserId" placeholder="输入用户ID" style="width: 200px" />
                  </el-form-item>
                  <el-form-item label="范围">
                    <el-select v-model="deletionScope" style="width: 120px">
                      <el-option label="全部" value="all" />
                      <el-option label="查询记录" value="queries" />
                      <el-option label="对话记录" value="conversations" />
                      <el-option label="反馈记录" value="feedback" />
                      <el-option label="会话记录" value="sessions" />
                      <el-option label="审计日志" value="audit_logs" />
                    </el-select>
                  </el-form-item>
                  <el-form-item>
                    <el-button type="warning" @click="requestDataDeletion">提交删除请求</el-button>
                  </el-form-item>
                </el-form>
              </div>
              <el-table :data="pendingDeletions" stripe style="width: 100%" empty-text="暂无待处理请求">
                <el-table-column prop="id" label="请求ID" width="160" />
                <el-table-column prop="scope" label="范围" width="100" />
                <el-table-column prop="status" label="状态" width="80">
                  <template #default="{ row }">
                    <el-tag :type="row.status === 'requested' ? 'warning' : row.status === 'completed' ? 'success' : 'info'" size="small">
                      {{ deletionStatusLabel(row.status) }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="created_at" label="创建时间" width="180">
                  <template #default="{ row }">{{ formatDate(row.created_at) }}</template>
                </el-table-column>
                <el-table-column label="操作" width="160">
                  <template #default="{ row }">
                    <el-button text size="small" type="danger" @click="executeDeletion(row.id)">执行</el-button>
                    <el-button text size="small" @click="cancelDeletion(row.id)">取消</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-card>
          </el-col>
        </el-row>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="deptDialogVisible" :title="editingDept ? '编辑部门' : '创建部门'" width="480px" destroy-on-close>
      <el-form :model="deptForm" label-width="80px">
        <el-form-item label="名称">
          <el-input v-model="deptForm.name" placeholder="请输入部门名称" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="deptForm.description" type="textarea" :rows="3" placeholder="请输入描述" />
        </el-form-item>
        <el-form-item label="上级部门">
          <el-select v-model="deptForm.parent_id" placeholder="无（顶级部门）" clearable style="width: 100%">
            <el-option v-for="d in departments" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="负责人">
          <el-select v-model="deptForm.manager_id" placeholder="选择负责人" clearable filterable style="width: 100%">
            <el-option v-for="u in allUsers" :key="u.id" :label="u.username" :value="u.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="deptDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleDeptSubmit">确认</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="membersDialogVisible" :title="`${selectedDept?.name || ''} - 成员管理`" width="600px" destroy-on-close>
      <div style="margin-bottom: 16px; display: flex; gap: 12px; align-items: center">
        <el-select v-model="addMemberUserId" placeholder="选择用户添加" filterable style="flex: 1">
          <el-option v-for="u in allUsers" :key="u.id" :label="`${u.username} (${u.email})`" :value="u.id" />
        </el-select>
        <el-button type="primary" @click="handleAddMember">添加</el-button>
      </div>
      <el-table :data="deptMembers" stripe style="width: 100%">
        <el-table-column prop="username" label="用户名" width="150" />
        <el-table-column prop="email" label="邮箱" min-width="200" />
        <el-table-column prop="role" label="角色" width="120">
          <template #default="{ row }">
            <el-tag :type="roleTagType(row.role)" size="small">{{ roleLabel(row.role) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="80">
          <template #default="{ row }">
            <el-button text size="small" type="danger" @click="handleRemoveMember(row.id)">移除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>

    <el-dialog v-model="kbPermDialogVisible" :title="`${selectedKB?.name || ''} - 权限管理`" width="600px" destroy-on-close>
      <div style="margin-bottom: 16px; display: flex; gap: 12px; align-items: center">
        <el-select v-model="grantPermUserId" placeholder="选择用户" filterable style="flex: 1">
          <el-option v-for="u in allUsers" :key="u.id" :label="`${u.username} (${u.email})`" :value="u.id" />
        </el-select>
        <el-select v-model="grantPermType" placeholder="权限类型" style="width: 120px">
          <el-option label="只读" value="viewer" />
          <el-option label="编辑" value="editor" />
          <el-option label="管理" value="admin" />
        </el-select>
        <el-button type="primary" @click="handleGrantPerm">授权</el-button>
      </div>
      <el-table :data="kbPermissions" stripe style="width: 100%">
        <el-table-column prop="username" label="用户名" width="150" />
        <el-table-column prop="permission" label="权限" width="100">
          <template #default="{ row }">
            <el-tag :type="permTagType(row.permission)" size="small">{{ permLabel(row.permission) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="granted_by_username" label="授权人" width="120" />
        <el-table-column prop="granted_at" label="授权时间" width="180">
          <template #default="{ row }">{{ formatDate(row.granted_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="80">
          <template #default="{ row }">
            <el-button text size="small" type="danger" @click="handleRevokePerm(row.user_id)">撤销</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { adminApi, kbApi, userApi, dataManagementApi } from '../api'
import { ElMessage, ElMessageBox } from 'element-plus'

const activeTab = ref('departments')

const departments = ref([])
const deptLoading = ref(false)
const deptPage = ref(1)
const deptTotal = ref(0)

const deptDialogVisible = ref(false)
const editingDept = ref(null)
const deptForm = ref({ name: '', description: '', parent_id: null, manager_id: null })
const submitting = ref(false)

const allUsers = ref([])

const membersDialogVisible = ref(false)
const selectedDept = ref(null)
const deptMembers = ref([])
const addMemberUserId = ref(null)

const adminKBs = ref([])
const kbLoading = ref(false)
const kbPage = ref(1)
const kbTotal = ref(0)
const kbFilterLevel = ref(null)
const kbFilterDept = ref(null)

const kbPermDialogVisible = ref(false)
const selectedKB = ref(null)
const kbPermissions = ref([])
const grantPermUserId = ref(null)
const grantPermType = ref('viewer')

const auditLogs = ref([])
const auditLoading = ref(false)
const auditPage = ref(1)
const auditTotal = ref(0)
const auditFilterAction = ref(null)
const auditFilterResource = ref(null)

onMounted(() => {
  fetchDepartments()
  fetchAllUsers()
})

async function fetchAllUsers() {
  try {
    const res = await userApi.list(1, 200)
    if (res.code === 200) {
      allUsers.value = res.data.users
    }
  } catch (e) { /* ignore */ }
}

async function fetchDepartments() {
  deptLoading.value = true
  try {
    const res = await adminApi.listDepartments(deptPage.value)
    if (res.code === 200) {
      departments.value = res.data.departments
      deptTotal.value = res.data.total
    }
  } catch (e) {
    ElMessage.error('加载部门列表失败: ' + (e.message || ''))
  } finally {
    deptLoading.value = false
  }
}

function showDeptDialog(dept = null) {
  editingDept.value = dept
  deptForm.value = dept
    ? { name: dept.name, description: dept.description || '', parent_id: dept.parent_id, manager_id: dept.manager_id }
    : { name: '', description: '', parent_id: null, manager_id: null }
  deptDialogVisible.value = true
}

async function handleDeptSubmit() {
  if (!deptForm.value.name) {
    ElMessage.warning('请输入部门名称')
    return
  }
  submitting.value = true
  try {
    let res
    if (editingDept.value) {
      res = await adminApi.updateDepartment(editingDept.value.id, deptForm.value)
    } else {
      res = await adminApi.createDepartment(deptForm.value)
    }
    if (res.code === 200) {
      ElMessage.success(editingDept.value ? '更新成功' : '创建成功')
      deptDialogVisible.value = false
      fetchDepartments()
    } else {
      ElMessage.error(res.message || '操作失败')
    }
  } catch (e) {
    ElMessage.error('操作失败: ' + (e.message || ''))
  } finally {
    submitting.value = false
  }
}

async function handleDeleteDept(deptId) {
  try {
    await ElMessageBox.confirm('确定要删除该部门吗？', '提示', { type: 'warning' })
    const res = await adminApi.deleteDepartment(deptId)
    if (res.code === 200) {
      ElMessage.success('删除成功')
      fetchDepartments()
    } else {
      ElMessage.error(res.message || '删除失败')
    }
  } catch (e) { /* cancelled */ }
}

async function showMembersDialog(dept) {
  selectedDept.value = dept
  addMemberUserId.value = null
  membersDialogVisible.value = true
  await fetchDeptMembers(dept.id)
}

async function fetchDeptMembers(deptId) {
  try {
    const res = await adminApi.listDepartmentMembers(deptId)
    if (res.code === 200) {
      deptMembers.value = res.data.members
    }
  } catch (e) { /* ignore */ }
}

async function handleAddMember() {
  if (!addMemberUserId.value || !selectedDept.value) {
    ElMessage.warning('请选择用户')
    return
  }
  try {
    const res = await adminApi.addDepartmentMember(selectedDept.value.id, addMemberUserId.value)
    if (res.code === 200) {
      ElMessage.success('添加成功')
      addMemberUserId.value = null
      await fetchDeptMembers(selectedDept.value.id)
    }
  } catch (e) {
    ElMessage.error('添加失败: ' + (e.message || ''))
  }
}

async function handleRemoveMember(userId) {
  try {
    const res = await adminApi.removeDepartmentMember(selectedDept.value.id, userId)
    if (res.code === 200) {
      ElMessage.success('移除成功')
      await fetchDeptMembers(selectedDept.value.id)
    }
  } catch (e) {
    ElMessage.error('移除失败: ' + (e.message || ''))
  }
}

async function fetchAdminKBs() {
  kbLoading.value = true
  try {
    const params = { page: kbPage.value, per_page: 20 }
    if (kbFilterLevel.value) params.access_level = kbFilterLevel.value
    if (kbFilterDept.value) params.department_id = kbFilterDept.value
    const res = await adminApi.listAllKnowledgeBases(params)
    if (res.code === 200) {
      adminKBs.value = res.data.knowledge_bases
      kbTotal.value = res.data.total
    }
  } catch (e) {
    ElMessage.error('加载知识库列表失败: ' + (e.message || ''))
  } finally {
    kbLoading.value = false
  }
}

async function showKBPermDialog(kb) {
  selectedKB.value = kb
  grantPermUserId.value = null
  grantPermType.value = 'viewer'
  kbPermDialogVisible.value = true
  await fetchKBPermissions(kb.id)
}

async function fetchKBPermissions(kbId) {
  try {
    const res = await kbApi.listPermissions(kbId)
    if (res.code === 200) {
      kbPermissions.value = res.data
    }
  } catch (e) { /* ignore */ }
}

async function handleGrantPerm() {
  if (!grantPermUserId.value || !selectedKB.value) {
    ElMessage.warning('请选择用户和权限类型')
    return
  }
  try {
    const res = await kbApi.grantPermission(selectedKB.value.id, {
      user_id: grantPermUserId.value,
      permission: grantPermType.value,
    })
    if (res.code === 200) {
      ElMessage.success('授权成功')
      grantPermUserId.value = null
      await fetchKBPermissions(selectedKB.value.id)
    } else {
      ElMessage.error(res.message || '授权失败')
    }
  } catch (e) {
    ElMessage.error('授权失败: ' + (e.message || ''))
  }
}

async function handleRevokePerm(userId) {
  try {
    const res = await kbApi.revokePermission(selectedKB.value.id, userId)
    if (res.code === 200) {
      ElMessage.success('权限已撤销')
      await fetchKBPermissions(selectedKB.value.id)
    }
  } catch (e) {
    ElMessage.error('撤销失败: ' + (e.message || ''))
  }
}

async function handleAdminDeleteKB(kbId) {
  try {
    await ElMessageBox.confirm('确定要删除该知识库吗？此操作不可恢复。', '警告', { type: 'error' })
    const res = await adminApi.adminDeleteKnowledgeBase(kbId)
    if (res.code === 200) {
      ElMessage.success('删除成功')
      fetchAdminKBs()
    }
  } catch (e) { /* cancelled */ }
}

async function fetchAuditLogs() {
  auditLoading.value = true
  try {
    const params = { page: auditPage.value, per_page: 20 }
    if (auditFilterAction.value) params.action = auditFilterAction.value
    if (auditFilterResource.value) params.resource_type = auditFilterResource.value
    const res = await adminApi.listAuditLogs(params)
    if (res.code === 200) {
      auditLogs.value = res.data.logs
      auditTotal.value = res.data.total
    }
  } catch (e) {
    ElMessage.error('加载审计日志失败: ' + (e.message || ''))
  } finally {
    auditLoading.value = false
  }
}

function accessLevelLabel(level) {
  return { company: '公司级', department: '部门级', personal: '个人级' }[level] || level
}

function accessLevelTagType(level) {
  return { company: 'success', department: 'warning', personal: 'info' }[level] || 'info'
}

function permLabel(perm) {
  return { viewer: '只读', editor: '编辑', admin: '管理' }[perm] || perm
}

function permTagType(perm) {
  return { viewer: 'info', editor: 'warning', admin: 'danger' }[perm] || 'info'
}

function actionLabel(action) {
  const map = {
    create: '创建', update: '更新', delete: '删除',
    grant_permission: '授权', revoke_permission: '撤销',
    login: '登录', upload: '上传', add_member: '添加成员',
    remove_member: '移除成员', admin_update: '管理更新', admin_delete: '管理删除',
  }
  return map[action] || action
}

function actionTagType(action) {
  if (action.includes('delete') || action.includes('revoke')) return 'danger'
  if (action.includes('create') || action.includes('grant') || action.includes('add')) return 'success'
  if (action.includes('update')) return 'warning'
  return 'info'
}

function resourceLabel(type) {
  return { knowledge_base: '知识库', document: '文档', department: '部门', user: '用户', auth: '认证' }[type] || type
}

function roleLabel(role) {
  return { super_admin: '超级管理员', admin: '管理员', user: '普通用户' }[role] || role
}

function roleTagType(role) {
  return { super_admin: 'danger', admin: 'warning', user: 'info' }[role] || 'info'
}

function formatDate(dateStr) {
  if (!dateStr) return '-'
  if (typeof dateStr === 'number') return new Date(dateStr * 1000).toLocaleString('zh-CN')
  return new Date(dateStr).toLocaleString('zh-CN')
}

const retentionPreview = ref(null)
const retentionLoading = ref(false)
const deletionUserId = ref('')
const deletionScope = ref('all')
const pendingDeletions = ref([])

async function previewRetention() {
  retentionLoading.value = true
  try {
    const res = await dataManagementApi.previewRetention()
    if (res.code === 200) {
      retentionPreview.value = res.data
    }
  } catch (e) {
    ElMessage.error('预览失败: ' + (e.message || ''))
  } finally {
    retentionLoading.value = false
  }
}

async function enforceRetention() {
  try {
    await ElMessageBox.confirm('确定要执行数据保留策略清理吗？此操作不可恢复。', '警告', { type: 'error' })
    retentionLoading.value = true
    const res = await dataManagementApi.enforceRetention()
    if (res.code === 200) {
      ElMessage.success(`清理完成，共删除 ${res.data.total_deleted} 条记录`)
      retentionPreview.value = null
    }
  } catch (e) {
    if (e !== 'cancel') ElMessage.error('执行失败: ' + (e.message || ''))
  } finally {
    retentionLoading.value = false
  }
}

async function requestDataDeletion() {
  if (!deletionUserId.value) {
    ElMessage.warning('请输入用户ID')
    return
  }
  try {
    const res = await dataManagementApi.requestDeletion(deletionUserId.value, deletionScope.value)
    if (res.code === 200) {
      ElMessage.success('删除请求已创建')
      await fetchPendingDeletions()
    }
  } catch (e) {
    ElMessage.error('创建请求失败: ' + (e.message || ''))
  }
}

async function fetchPendingDeletions() {
  if (!deletionUserId.value) return
  try {
    const res = await dataManagementApi.listPendingDeletions(deletionUserId.value)
    if (res.code === 200) {
      pendingDeletions.value = res.data.requests
    }
  } catch (e) { /* ignore */ }
}

async function executeDeletion(requestId) {
  try {
    await ElMessageBox.confirm('确定要执行此删除请求吗？此操作不可恢复。', '警告', { type: 'error' })
    const res = await dataManagementApi.executeDeletion(requestId)
    if (res.code === 200) {
      ElMessage.success(`删除完成，共删除 ${res.data.total_deleted} 条记录`)
      await fetchPendingDeletions()
    }
  } catch (e) {
    if (e !== 'cancel') ElMessage.error('执行失败: ' + (e.message || ''))
  }
}

async function cancelDeletion(requestId) {
  try {
    const res = await dataManagementApi.cancelDeletion(requestId)
    if (res.code === 200) {
      ElMessage.success('请求已取消')
      await fetchPendingDeletions()
    }
  } catch (e) {
    ElMessage.error('取消失败: ' + (e.message || ''))
  }
}

function dataTypeName(type) {
  const map = {
    user_queries: '用户查询', qa_conversations: '问答对话',
    llm_audit_logs: 'LLM审计日志', agent_traces: 'Agent追踪',
    user_feedback: '用户反馈', session_data: '会话数据',
  }
  return map[type] || type
}

function deletionStatusLabel(status) {
  const map = { requested: '待处理', completed: '已完成', cancelled: '已取消', failed: '失败' }
  return map[status] || status
}
</script>

<style scoped>
.admin-container {
  padding: 28px 32px;
  height: 100vh;
  overflow-y: auto;
  background: #f8f9fc;
}

.admin-tabs :deep(.el-tabs__header) {
  margin-bottom: 20px;
}

.admin-tabs :deep(.el-tabs__item) {
  font-size: 15px;
  font-weight: 500;
}

.tab-header {
  display: flex;
  align-items: center;
  margin-bottom: 20px;
  gap: 12px;
}

.tab-header :deep(.el-button--primary) {
  border-radius: 10px;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  border: none;
  font-weight: 500;
}

.admin-container :deep(.el-table) {
  border-radius: 12px;
  overflow: hidden;
}

.admin-container :deep(.el-table th.el-table__cell) {
  background: #f8f9fc;
  color: #606266;
  font-weight: 600;
}

.pagination-wrapper {
  margin-top: 20px;
  display: flex;
  justify-content: flex-end;
}
</style>
