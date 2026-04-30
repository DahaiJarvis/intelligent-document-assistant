<template>
  <div class="knowledge-container">
    <div class="page-header">
      <h2>知识库管理</h2>
      <el-button type="primary" @click="showCreateDialog = true">创建知识库</el-button>
    </div>

    <div class="kb-grid">
      <el-card v-for="kb in knowledgeBases" :key="kb.id" class="kb-card" shadow="hover">
        <template #header>
          <div class="kb-card-header">
            <div class="kb-title-area">
              <span class="kb-name">{{ kb.name }}</span>
              <el-tag :type="accessLevelTagType(kb.access_level)" size="small" class="access-tag">
                {{ accessLevelLabel(kb.access_level) }}
              </el-tag>
            </div>
            <el-dropdown trigger="click">
              <el-button text size="small">···</el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item @click="openUploadDialog(kb)">上传文档</el-dropdown-item>
                  <el-dropdown-item v-if="kb.user_permission === 'admin'" @click="openPermDialog(kb)">权限管理</el-dropdown-item>
                  <el-dropdown-item @click="rebuildIndex(kb.id)">重建索引</el-dropdown-item>
                  <el-dropdown-item v-if="kb.user_permission === 'admin'" @click="deleteKB(kb.id)" divided>删除</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
        </template>
        <p class="kb-desc">{{ kb.description || '暂无描述' }}</p>
        <div v-if="kb.department_name" class="kb-dept-info">
          <el-icon :size="14"><OfficeBuilding /></el-icon>
          <span>{{ kb.department_name }}</span>
        </div>
        <div class="kb-stats">
          <span>文档数: {{ kb.document_count }}</span>
          <span>分块数: {{ kb.total_chunks }}</span>
        </div>
        <div class="kb-footer">
          <el-button text type="primary" @click="router.push({ name: 'KbDocs', params: { id: kb.id } })">查看文档</el-button>
          <span class="kb-perm-badge" :class="kb.user_permission">
            {{ permLabel(kb.user_permission) }}
          </span>
        </div>
      </el-card>
    </div>

    <el-dialog v-model="showCreateDialog" title="创建知识库" width="520px">
      <el-form :model="createForm" label-width="90px">
        <el-form-item label="名称">
          <el-input v-model="createForm.name" placeholder="请输入知识库名称" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="createForm.description" type="textarea" :rows="3" placeholder="请输入描述" />
        </el-form-item>
        <el-form-item label="访问级别">
          <el-radio-group v-model="createForm.access_level">
            <el-radio-button value="personal">个人</el-radio-button>
            <el-radio-button value="department">部门</el-radio-button>
            <el-radio-button value="company">公司</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="createForm.access_level === 'department'" label="所属部门">
          <el-select v-model="createForm.department_id" placeholder="请选择部门" style="width: 100%">
            <el-option v-for="d in departments" :key="d.id" :label="d.name" :value="d.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="分块策略">
          <el-select v-model="createForm.chunk_strategy" style="width: 100%">
            <el-option label="语义分块" value="by_semantic" />
            <el-option label="固定大小" value="by_size" />
            <el-option label="按段落" value="by_paragraph" />
          </el-select>
        </el-form-item>
        <el-form-item label="分块大小">
          <el-input-number v-model="createForm.chunk_size" :min="128" :max="2048" :step="64" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showCreateDialog = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="handleCreate">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showUploadDialog" title="上传文档" width="480px">
      <div style="margin-bottom: 12px; display: flex; gap: 10px;">
        <el-radio-group v-model="uploadMode" size="small">
          <el-radio-button value="file">上传文件</el-radio-button>
          <el-radio-button value="folder">上传文件夹</el-radio-button>
        </el-radio-group>
      </div>
      <div v-if="uploadMode === 'file'">
        <el-upload
          ref="uploadRef"
          drag
          :auto-upload="false"
          :limit="5"
          :on-change="handleFileChange"
          accept=".pdf,.docx,.doc,.txt,.md,.csv"
          multiple
        >
          <el-icon style="font-size: 48px; color: #c0c4cc"><UploadFilled /></el-icon>
          <div>拖拽文件到此处，或<em>点击上传</em></div>
          <template #tip>
            <div class="el-upload__tip">支持 PDF、Word、TXT、Markdown、CSV 格式</div>
          </template>
        </el-upload>
      </div>
      <div v-else class="folder-upload-area" @click="triggerFolderInput">
        <input
          ref="folderInputRef"
          type="file"
          webkitdirectory
          directory
          multiple
          style="display: none"
          @change="handleFolderSelect"
        />
        <el-icon style="font-size: 48px; color: #c0c4cc"><UploadFilled /></el-icon>
        <div>点击选择文件夹</div>
        <div class="el-upload__tip" style="margin-top: 8px;">将上传文件夹内所有支持的文档文件</div>
      </div>
      <div v-if="uploadFiles.length > 0" class="upload-file-list">
        <div class="upload-file-count">已选择 {{ uploadFiles.length }} 个文件</div>
        <div class="upload-file-items">
          <div v-for="(f, idx) in uploadFiles.slice(0, 20)" :key="idx" class="upload-file-item">
            <el-icon style="color: #4f46e5; margin-right: 4px;"><Document /></el-icon>
            <span :title="f.name">{{ f.name }}</span>
            <el-button text size="small" class="upload-file-del" @click="removeUploadFile(idx)">
              <el-icon><Close /></el-icon>
            </el-button>
          </div>
          <div v-if="uploadFiles.length > 20" class="upload-file-more">
            ...还有 {{ uploadFiles.length - 20 }} 个文件
          </div>
        </div>
      </div>
      <template #footer>
        <el-button @click="showUploadDialog = false">取消</el-button>
        <el-button type="primary" :loading="uploading" @click="handleUpload">上传</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showPermDialog" :title="`${permKB?.name || ''} - 权限管理`" width="600px" destroy-on-close>
      <div style="margin-bottom: 16px; display: flex; gap: 12px; align-items: center">
        <el-select v-model="grantUserId" placeholder="选择用户" filterable style="flex: 1">
          <el-option v-for="u in allUsers" :key="u.id" :label="`${u.username} (${u.email})`" :value="u.id" />
        </el-select>
        <el-select v-model="grantPermType" placeholder="权限类型" style="width: 120px">
          <el-option label="只读" value="viewer" />
          <el-option label="编辑" value="editor" />
          <el-option label="管理" value="admin" />
        </el-select>
        <el-button type="primary" @click="handleGrantPermission">授权</el-button>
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
            <el-button text size="small" type="danger" @click="handleRevokePermission(row.user_id)">撤销</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted, watch, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { kbApi, adminApi, userApi } from '../api'
import { ElMessage, ElMessageBox } from 'element-plus'
import { UploadFilled, OfficeBuilding, Folder, Document, Close } from '@element-plus/icons-vue'

const router = useRouter()

const knowledgeBases = ref([])
const documents = ref([])
const departments = ref([])
const allUsers = ref([])
const showCreateDialog = ref(false)
const showUploadDialog = ref(false)
const showPermDialog = ref(false)
const creating = ref(false)
const uploading = ref(false)
const uploadRef = ref(null)
const selectedKB = ref(null)
const permKB = ref(null)
const uploadFiles = ref([])
const uploadMode = ref('file')
const folderInputRef = ref(null)
const kbPermissions = ref([])
const grantUserId = ref(null)
const grantPermType = ref('viewer')

const createForm = ref({
  name: '',
  description: '',
  access_level: 'personal',
  department_id: null,
  chunk_strategy: 'by_semantic',
  chunk_size: 512,
})

onMounted(() => {
  loadKnowledgeBases()
  loadDepartments()
  loadAllUsers()
})

watch(uploadMode, () => {
  uploadFiles.value = []
  if (uploadRef.value) {
    uploadRef.value.clearFiles()
  }
  if (folderInputRef.value) {
    folderInputRef.value.value = ''
  }
})

async function loadKnowledgeBases() {
  try {
    const res = await kbApi.list()
    if (res.code === 200) {
      knowledgeBases.value = res.data.knowledge_bases
    }
  } catch (e) {
    ElMessage.error('加载知识库失败: ' + (e.message || ''))
  }
}

async function loadDepartments() {
  try {
    const res = await adminApi.listDepartments(1, 100)
    if (res.code === 200) {
      departments.value = res.data.departments
    }
  } catch (e) { /* ignore */ }
}

async function loadAllUsers() {
  try {
    const res = await userApi.list(1, 200)
    if (res.code === 200) {
      allUsers.value = res.data.users
    }
  } catch (e) { /* ignore */ }
}

async function handleCreate() {
  if (!createForm.value.name) {
    ElMessage.warning('请输入知识库名称')
    return
  }
  if (createForm.value.access_level === 'department' && !createForm.value.department_id) {
    ElMessage.warning('请选择所属部门')
    return
  }
  creating.value = true
  try {
    const res = await kbApi.create(createForm.value)
    if (res.code === 200) {
      ElMessage.success('创建成功')
      showCreateDialog.value = false
      createForm.value = {
        name: '', description: '', access_level: 'personal', department_id: null,
        chunk_strategy: 'by_semantic', chunk_size: 512,
      }
      await loadKnowledgeBases()
    } else {
      ElMessage.error(res.message || '创建失败')
    }
  } catch (e) {
    ElMessage.error('创建失败: ' + (e.message || ''))
  } finally {
    creating.value = false
  }
}

async function deleteKB(kbId) {
  try {
    await ElMessageBox.confirm('确定要删除该知识库吗？', '提示', { type: 'warning' })
    await kbApi.delete(kbId)
    ElMessage.success('删除成功')
    await loadKnowledgeBases()
  } catch (e) { /* cancelled */ }
}

function openUploadDialog(kb) {
  selectedKB.value = kb
  uploadFiles.value = []
  uploadMode.value = 'file'
  showUploadDialog.value = true
  nextTick(() => {
    if (uploadRef.value) {
      uploadRef.value.clearFiles()
    }
    if (folderInputRef.value) {
      folderInputRef.value.value = ''
    }
  })
}

function handleFileChange(file) {
  uploadFiles.value.push({
    raw: file.raw,
    name: file.name,
    relativePath: '',
  })
}

const SUPPORTED_EXTENSIONS = ['.pdf', '.docx', '.doc', '.txt', '.md', '.csv']

function isSupportedFile(filename) {
  const lower = filename.toLowerCase()
  return SUPPORTED_EXTENSIONS.some(ext => lower.endsWith(ext))
}

function triggerFolderInput() {
  folderInputRef.value?.click()
}

function handleFolderSelect(event) {
  const files = event.target.files
  if (!files || files.length === 0) return

  uploadFiles.value = []
  let rootFolder = ''
  for (let i = 0; i < files.length; i++) {
    const file = files[i]
    if (!isSupportedFile(file.name)) continue
    const relativePath = file.webkitRelativePath || ''
    if (!rootFolder && relativePath.includes('/')) {
      rootFolder = relativePath.split('/')[0]
    }
    let folderPath = ''
    if (relativePath.includes('/')) {
      const withoutRoot = relativePath.substring(relativePath.indexOf('/') + 1)
      folderPath = withoutRoot.includes('/') ? withoutRoot.substring(0, withoutRoot.lastIndexOf('/')) : ''
    }
    uploadFiles.value.push({
      raw: file,
      name: file.name,
      relativePath: folderPath,
    })
  }

  if (uploadFiles.value.length === 0) {
    ElMessage.warning('文件夹中没有找到支持的文档文件')
  }
}

function removeUploadFile(idx) {
  uploadFiles.value.splice(idx, 1)
}

async function handleUpload() {
  if (!selectedKB.value || uploadFiles.value.length === 0) {
    ElMessage.warning('请选择要上传的文件')
    return
  }
  uploading.value = true
  try {
    const rawFiles = []
    const folderPaths = {}
    for (let i = 0; i < uploadFiles.value.length; i++) {
      const file = uploadFiles.value[i]
      rawFiles.push(file.raw)
      if (uploadMode.value === 'folder' && file.relativePath) {
        folderPaths[i] = file.relativePath
      }
    }
    const res = await kbApi.batchUploadDocuments(selectedKB.value.id, rawFiles, folderPaths)
    if (res.code === 200) {
      const data = res.data
      if (data.error_count > 0) {
        const errMsgs = data.errors.map(e => `${e.filename}: ${e.error}`).join('\n')
        ElMessage.warning(`上传完成：成功${data.success_count}个，失败${data.error_count}个\n${errMsgs}`)
      } else {
        ElMessage.success(`上传成功，共${data.success_count}个文件`)
      }
    }
    showUploadDialog.value = false
    uploadFiles.value = []
    await loadKnowledgeBases()
  } catch (e) {
    ElMessage.error('上传失败: ' + (e.message || ''))
  } finally {
    uploading.value = false
  }
}

async function rebuildIndex(kbId) {
  try {
    await ElMessageBox.confirm('确定要重建索引吗？这可能需要一些时间。', '提示', { type: 'warning' })
    ElMessage.info('正在重建索引...')
    await kbApi.rebuildIndex(kbId)
    ElMessage.success('索引重建完成')
  } catch (e) { /* cancelled or error */ }
}

async function openPermDialog(kb) {
  permKB.value = kb
  grantUserId.value = null
  grantPermType.value = 'viewer'
  showPermDialog.value = true
  await loadKBPermissions(kb.id)
}

async function loadKBPermissions(kbId) {
  try {
    const res = await kbApi.listPermissions(kbId)
    if (res.code === 200) {
      kbPermissions.value = res.data
    }
  } catch (e) { /* ignore */ }
}

async function handleGrantPermission() {
  if (!grantUserId.value || !permKB.value) {
    ElMessage.warning('请选择用户和权限类型')
    return
  }
  try {
    const res = await kbApi.grantPermission(permKB.value.id, {
      user_id: grantUserId.value,
      permission: grantPermType.value,
    })
    if (res.code === 200) {
      ElMessage.success('授权成功')
      grantUserId.value = null
      await loadKBPermissions(permKB.value.id)
    } else {
      ElMessage.error(res.message || '授权失败')
    }
  } catch (e) {
    ElMessage.error('授权失败: ' + (e.message || ''))
  }
}

async function handleRevokePermission(userId) {
  try {
    const res = await kbApi.revokePermission(permKB.value.id, userId)
    if (res.code === 200) {
      ElMessage.success('权限已撤销')
      await loadKBPermissions(permKB.value.id)
    }
  } catch (e) {
    ElMessage.error('撤销失败: ' + (e.message || ''))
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

function formatDate(dateStr) {
  if (!dateStr) return '-'
  return new Date(dateStr).toLocaleString('zh-CN')
}
</script>

<style scoped>
.knowledge-container {
  padding: 28px 32px;
  height: 100vh;
  overflow-y: auto;
  background: #f8f9fc;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 28px;
}

.page-header h2 {
  margin: 0;
  color: #1a1a2e;
  font-size: 22px;
  font-weight: 600;
}

.page-header :deep(.el-button--primary) {
  border-radius: 10px;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  border: none;
  font-weight: 500;
}

.kb-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 18px;
}

.kb-card {
  border-radius: 14px;
  border: 1px solid #eef0f4;
  transition: all 0.2s;
}

.kb-card :deep(.el-card__header) {
  padding: 16px 20px;
  border-bottom: 1px solid #f0f1f5;
}

.kb-card :deep(.el-card__body) {
  padding: 16px 20px;
}

.kb-card:hover {
  box-shadow: 0 4px 20px rgba(0, 0, 0, 0.06);
  transform: translateY(-2px);
}

.kb-card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.kb-title-area {
  display: flex;
  align-items: center;
  gap: 8px;
}

.kb-name {
  font-weight: 600;
  font-size: 16px;
  color: #1a1a2e;
}

.access-tag {
  font-size: 11px;
}

.kb-desc {
  color: #909399;
  font-size: 13px;
  margin-bottom: 14px;
  line-height: 1.5;
}

.kb-dept-info {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: #7c3aed;
  margin-bottom: 10px;
}

.kb-stats {
  display: flex;
  gap: 20px;
  font-size: 13px;
  color: #606266;
  margin-bottom: 14px;
}

.kb-stats span {
  display: flex;
  align-items: center;
  gap: 4px;
}

.kb-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.kb-perm-badge {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 10px;
  font-weight: 500;
}

.kb-perm-badge.viewer {
  background: #ede8fd;
  color: #4f46e5;
}

.kb-perm-badge.editor {
  background: #fdf6ec;
  color: #e6a23c;
}

.kb-perm-badge.admin {
  background: #fef0f0;
  color: #f56c6c;
}

.folder-upload-area {
  border: 2px dashed #dcdfe6;
  border-radius: 8px;
  padding: 40px 20px;
  text-align: center;
  cursor: pointer;
  transition: border-color 0.3s;
}

.folder-upload-area:hover {
  border-color: #4f46e5;
}

.upload-file-list {
  margin-top: 12px;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  padding: 12px;
  max-height: 240px;
  overflow-y: auto;
}

.upload-file-count {
  font-size: 13px;
  color: #606266;
  margin-bottom: 8px;
  font-weight: 500;
}

.upload-file-items {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.upload-file-item {
  display: flex;
  align-items: center;
  font-size: 12px;
  color: #606266;
  padding: 4px 8px;
  border-radius: 4px;
}

.upload-file-item:hover {
  background: #f5f7fa;
}

.upload-file-item span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}

.upload-file-del {
  margin-left: auto;
  flex-shrink: 0;
}

.upload-file-more {
  font-size: 12px;
  color: #909399;
  text-align: center;
  padding: 4px;
}
</style>
