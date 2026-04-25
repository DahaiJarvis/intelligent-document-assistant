<template>
  <div class="kb-docs-container">
    <div class="page-header">
      <div class="header-left">
        <el-button text @click="router.push({ name: 'Knowledge' })">
          <el-icon><ArrowLeft /></el-icon>
          返回知识库
        </el-button>
        <h2>{{ kbName }} - 文档管理</h2>
      </div>
      <div class="header-right">
        <el-button v-if="selectedDocIds.length > 0" type="danger" @click="batchDelete" :loading="batchDeleting">
          批量删除 ({{ selectedDocIds.length }})
        </el-button>
        <el-button type="primary" @click="showUploadDialog = true">上传文档</el-button>
        <el-button @click="handleRebuildIndex" :loading="rebuilding">重建索引</el-button>
      </div>
    </div>

    <div class="docs-content">
      <div v-if="loading" class="loading-state">
        <el-icon class="is-loading" :size="24"><Loading /></el-icon>
        <span>加载中...</span>
      </div>

      <div v-else-if="docTreeData.length === 0" class="empty-state">
        <el-empty description="暂无文档，点击上方按钮上传" />
      </div>

      <el-tree
        ref="treeRef"
        v-else
        :data="docTreeData"
        :props="{ children: 'children', label: 'label' }"
        node-key="id"
        default-expand-all
        :expand-on-click-node="false"
        show-checkbox
        :check-strictly="true"
        @check="handleTreeCheck"
        class="doc-tree"
      >
        <template #default="{ node, data }">
          <div class="doc-tree-node" :class="{ 'is-folder': data.is_folder }">
            <div class="node-left">
              <el-icon v-if="data.is_folder" class="folder-icon"><Folder /></el-icon>
              <el-icon v-else class="file-icon"><Document /></el-icon>
              <span class="node-label" :title="data.label">{{ data.short_name || data.label }}</span>
            </div>
            <div v-if="!data.is_folder" class="node-right">
              <el-tag
                :type="statusTagType(data.status)"
                size="small"
                class="status-tag"
              >
                {{ statusLabel(data.status) }}
              </el-tag>
              <span class="node-meta">{{ data.chunk_count || 0 }} 切片</span>
              <span class="node-meta">{{ formatTime(data.created_at) }}</span>
              <el-button text size="small" type="primary" @click.stop="viewChunks(data)">切片详情</el-button>
              <el-button text size="small" type="warning" @click.stop="reprocessDoc(data)">处理</el-button>
              <el-button text size="small" type="danger" @click.stop="deleteDoc(data)">删除</el-button>
            </div>
          </div>
        </template>
      </el-tree>
    </div>

    <el-dialog v-model="showUploadDialog" title="上传文档" width="520px" @close="resetUpload">
      <el-radio-group v-model="uploadMode" style="margin-bottom: 16px">
        <el-radio value="file">选择文件</el-radio>
        <el-radio value="folder">选择文件夹</el-radio>
      </el-radio-group>
      <div v-if="uploadMode === 'file'">
        <el-upload
          :auto-upload="false"
          :show-file-list="false"
          :multiple="true"
          :on-change="handleFileChange"
          drag
        >
          <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
          <div>拖拽文件到此处，或<em>点击选择</em></div>
        </el-upload>
      </div>
      <div v-else>
        <input type="file" webkitdirectory ref="folderInputRef" @change="handleFolderSelect" style="display:none" />
        <el-button @click="folderInputRef?.click()">选择文件夹</el-button>
      </div>
      <div v-if="uploadFiles.length > 0" class="upload-file-list">
        <div v-for="(f, i) in uploadFiles" :key="i" class="upload-file-item">
          <span class="upload-file-name">{{ f.relativePath ? f.relativePath + '/' : '' }}{{ f.name }}</span>
          <el-button text size="small" type="danger" @click="uploadFiles.splice(i, 1)">
            <el-icon><Close /></el-icon>
          </el-button>
        </div>
      </div>
      <template #footer>
        <el-button @click="showUploadDialog = false">取消</el-button>
        <el-button type="primary" :loading="uploading" @click="handleUpload">上传</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showChunksDialog" :title="`${chunksDocShortName} - 切片详情`" width="720px" destroy-on-close>
      <div v-if="chunksLoading" style="text-align:center;padding:20px">
        <el-icon class="is-loading" :size="20"><Loading /></el-icon>
      </div>
      <div v-else>
        <div class="chunks-header">
          <span>共 {{ chunksTotal }} 个切片</span>
          <el-pagination
            v-if="chunksTotal > chunksPerPage"
            :current-page="chunksPage"
            :page-size="chunksPerPage"
            :total="chunksTotal"
            layout="prev, pager, next"
            @current-change="loadChunks(chunksDocId, $event)"
            small
          />
        </div>
        <div class="chunks-list">
          <div v-for="chunk in chunksList" :key="chunk.id" class="chunk-item">
            <div class="chunk-header">
              <span class="chunk-index">切片 #{{ chunk.chunk_index }}</span>
              <el-tag :type="chunk.index_status === 'indexed' ? 'success' : chunk.index_status === 'error' ? 'danger' : 'warning'" size="small">
                {{ chunk.index_status }}
              </el-tag>
              <span class="chunk-hash" v-if="chunk.content_hash">hash: {{ chunk.content_hash }}</span>
            </div>
            <div class="chunk-content">{{ chunk.content || '(无内容)' }}</div>
          </div>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { kbApi } from '../api'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft, Folder, Document, Close, UploadFilled, Loading } from '@element-plus/icons-vue'

const route = useRoute()
const router = useRouter()
const kbId = route.params.id

const kbName = ref('')
const docTreeData = ref([])
const loading = ref(false)
const rebuilding = ref(false)
const selectedDocIds = ref([])
const batchDeleting = ref(false)
const treeRef = ref(null)

const showUploadDialog = ref(false)
const uploading = ref(false)
const uploadFiles = ref([])
const uploadMode = ref('file')
const folderInputRef = ref(null)

const showChunksDialog = ref(false)
const chunksLoading = ref(false)
const chunksDocId = ref('')
const chunksDocName = ref('')
const chunksDocShortName = ref('')
const chunksList = ref([])
const chunksTotal = ref(0)
const chunksPage = ref(1)
const chunksPerPage = 20

onMounted(async () => {
  await loadKbInfo()
  await loadDocs()
})

async function loadKbInfo() {
  try {
    const res = await kbApi.list()
    if (res.code === 200) {
      const kb = (res.data?.knowledge_bases || res.data || []).find(k => k.id === kbId)
      if (kb) kbName.value = kb.name
    }
  } catch (_) {}
}

async function loadDocs() {
  loading.value = true
  try {
    const res = await kbApi.listDocumentsTree(kbId)
    if (res.code === 200) {
      docTreeData.value = res.data || []
    }
  } catch (e) {
    ElMessage.error('加载文档列表失败: ' + (e.message || ''))
  } finally {
    loading.value = false
  }
}

function statusTagType(status) {
  const map = { completed: 'success', processing: 'warning', pending: 'info', failed: 'danger' }
  return map[status] || 'info'
}

function statusLabel(status) {
  const map = { completed: '已完成', processing: '处理中', pending: '待处理', failed: '失败' }
  return map[status] || status
}

function formatTime(isoStr) {
  if (!isoStr) return ''
  const d = new Date(isoStr)
  const pad = n => String(n).padStart(2, '0')
  return `${pad(d.getMonth()+1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

async function deleteDoc(data) {
  try {
    await ElMessageBox.confirm(`确定删除文档"${data.short_name || data.label}"？`, '删除确认', { type: 'warning' })
    await kbApi.deleteDocument(kbId, data.id)
    ElMessage.success('删除成功')
    await loadDocs()
  } catch (e) {
    if (e !== 'cancel') {
      ElMessage.error('删除失败: ' + (e.message || ''))
    }
  }
}

function handleTreeCheck() {
  if (!treeRef.value) return
  const checkedNodes = treeRef.value.getCheckedNodes()
  selectedDocIds.value = checkedNodes.filter(n => !n.is_folder).map(n => n.id)
}

async function batchDelete() {
  if (selectedDocIds.value.length === 0) return
  try {
    await ElMessageBox.confirm(`确定删除选中的 ${selectedDocIds.value.length} 个文档？`, '批量删除确认', { type: 'warning' })
    batchDeleting.value = true
    const res = await kbApi.batchDeleteDocuments(kbId, selectedDocIds.value)
    if (res.code === 200) {
      const data = res.data
      ElMessage.success(`删除完成：成功${data.success_count}个${data.fail_count > 0 ? '，失败' + data.fail_count + '个' : ''}`)
      selectedDocIds.value = []
      await loadDocs()
    }
  } catch (e) {
    if (e !== 'cancel') {
      ElMessage.error('批量删除失败: ' + (e.message || ''))
    }
  } finally {
    batchDeleting.value = false
  }
}

async function reprocessDoc(data) {
  try {
    await kbApi.reprocessDocument(kbId, data.id)
    ElMessage.success('已提交重新处理')
    await loadDocs()
  } catch (e) {
    ElMessage.error('重新处理失败: ' + (e.message || ''))
  }
}

async function handleRebuildIndex() {
  try {
    await ElMessageBox.confirm('确定重建索引？此操作可能需要较长时间。', '重建索引', { type: 'warning' })
    rebuilding.value = true
    await kbApi.rebuildIndex(kbId)
    ElMessage.success('索引重建已提交')
    await loadDocs()
  } catch (e) {
    if (e !== 'cancel') {
      ElMessage.error('重建索引失败: ' + (e.message || ''))
    }
  } finally {
    rebuilding.value = false
  }
}

async function viewChunks(data) {
  chunksDocId.value = data.id
  chunksDocName.value = data.label
  chunksDocShortName.value = data.short_name || data.label
  showChunksDialog.value = true
  await loadChunks(data.id, 1)
}

async function loadChunks(docId, page) {
  chunksLoading.value = true
  chunksPage.value = page
  try {
    const res = await kbApi.getDocumentChunks(kbId, docId, page, chunksPerPage)
    if (res.code === 200) {
      chunksList.value = res.data.chunks || []
      chunksTotal.value = res.data.total || 0
    }
  } catch (e) {
    ElMessage.error('加载切片失败: ' + (e.message || ''))
  } finally {
    chunksLoading.value = false
  }
}

function handleFileChange(file) {
  if (!file?.raw) return
  const key = file.name
  if (uploadFiles.value.some(f => f.name === key && !f.relativePath)) {
    ElMessage.warning(`文件"${file.name}"已在列表中，已跳过`)
    return
  }
  uploadFiles.value.push({ raw: file.raw, name: file.name, relativePath: '' })
}

function handleFolderSelect(event) {
  const files = event.target.files
  if (!files || files.length === 0) return
  let rootFolder = ''
  const existingKeys = new Set(uploadFiles.value.map(f => (f.relativePath ? f.relativePath + '/' : '') + f.name))
  let dupCount = 0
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
    const key = (folderPath ? folderPath + '/' : '') + file.name
    if (existingKeys.has(key)) {
      dupCount++
      continue
    }
    existingKeys.add(key)
    uploadFiles.value.push({ raw: file, name: file.name, relativePath: folderPath })
  }
  if (dupCount > 0) {
    ElMessage.info(`已跳过 ${dupCount} 个重复文件`)
  }
  if (uploadFiles.value.length === 0) {
    ElMessage.warning('文件夹中没有找到支持的文档文件')
  }
}

function isSupportedFile(name) {
  const ext = name.split('.').pop().toLowerCase()
  return ['pdf', 'docx', 'doc', 'xlsx', 'xls', 'pptx', 'txt', 'md', 'csv'].includes(ext)
}

function resetUpload() {
  uploadFiles.value = []
  uploadMode.value = 'file'
}

async function handleUpload() {
  if (uploadFiles.value.length === 0) {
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
    const res = await kbApi.batchUploadDocuments(kbId, rawFiles, folderPaths)
    if (res.code === 200) {
      const data = res.data
      const parts = []
      if (data.success_count > 0) parts.push(`成功${data.success_count}个`)
      if (data.skipped_count > 0) parts.push(`跳过${data.skipped_count}个(内容未变化)`)
      if (data.error_count > 0) parts.push(`失败${data.error_count}个`)
      if (data.error_count > 0) {
        const errMsgs = data.errors.map(e => `${e.filename}: ${e.error}`).join('\n')
        ElMessage.warning(`上传完成：${parts.join('，')}\n${errMsgs}`)
      } else {
        ElMessage.success(`上传完成：${parts.join('，')}`)
      }
    }
    showUploadDialog.value = false
    uploadFiles.value = []
    await loadDocs()
  } catch (e) {
    ElMessage.error('上传失败: ' + (e.message || ''))
  } finally {
    uploading.value = false
  }
}
</script>

<style scoped>
.kb-docs-container {
  padding: 24px;
  height: 100%;
  display: flex;
  flex-direction: column;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
  flex-shrink: 0;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.header-left h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: #1f2937;
}

.header-right {
  display: flex;
  gap: 8px;
}

.docs-content {
  flex: 1;
  overflow-y: auto;
  background: #fff;
  border-radius: 8px;
  border: 1px solid #e5e7eb;
  padding: 16px;
}

.loading-state {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 40px;
  color: #6b7280;
}

.empty-state {
  padding: 60px 0;
}

.doc-tree {
  width: 100%;
}

.doc-tree-node {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 4px 0;
  gap: 8px;
}

.doc-tree-node.is-folder {
  font-weight: 500;
}

.node-left {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex-shrink: 1;
}

.folder-icon {
  color: #e6a23c;
  flex-shrink: 0;
}

.file-icon {
  color: #409eff;
  flex-shrink: 0;
}

.node-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 280px;
}

.node-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.status-tag {
  min-width: 56px;
  text-align: center;
}

.node-meta {
  font-size: 12px;
  color: #9ca3af;
  white-space: nowrap;
}

.upload-file-list {
  margin-top: 12px;
  max-height: 200px;
  overflow-y: auto;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  padding: 8px;
}

.upload-file-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 4px 0;
  font-size: 13px;
}

.upload-file-name {
  color: #374151;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chunks-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
  font-size: 13px;
  color: #6b7280;
}

.chunks-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 480px;
  overflow-y: auto;
}

.chunk-item {
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  padding: 10px 12px;
}

.chunk-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.chunk-index {
  font-weight: 600;
  font-size: 13px;
  color: #374151;
}

.chunk-hash {
  font-size: 11px;
  color: #9ca3af;
  font-family: monospace;
}

.chunk-content {
  font-size: 13px;
  color: #4b5563;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 120px;
  overflow-y: auto;
  background: #f9fafb;
  padding: 8px;
  border-radius: 4px;
}
</style>
