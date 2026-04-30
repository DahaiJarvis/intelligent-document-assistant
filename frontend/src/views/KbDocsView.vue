<template>
  <div class="kb-docs-container">
    <div class="page-header">
      <div class="header-left">
        <el-button text @click="router.push({ name: 'Knowledge' })">
          <el-icon><ArrowLeft /></el-icon>
          返回知识库
        </el-button>
        <h2>{{ kbName }}</h2>
      </div>
      <div class="header-right">
        <template v-if="checkedCount > 0">
          <el-button type="danger" @click="batchDelete" :loading="batchDeleting">
            批量删除 ({{ checkedCount }})
          </el-button>
          <el-button @click="clearSelection">取消选择</el-button>
        </template>
        <el-button type="primary" @click="showUploadDialog = true">
          <el-icon><UploadFilled /></el-icon>
          上传文档
        </el-button>
        <el-button @click="handleRebuildIndex" :loading="rebuilding">重建索引</el-button>
      </div>
    </div>

    <div class="docs-toolbar" v-if="docTreeData.length > 0">
      <div class="toolbar-left">
        <el-input
          v-model="filterText"
          placeholder="搜索文档名称..."
          clearable
          prefix-icon="Search"
          class="filter-input"
        />
        <el-select
          v-model="statusFilter"
          placeholder="文档状态"
          clearable
          class="status-filter"
        >
          <el-option label="已完成" value="completed" />
          <el-option label="处理中" value="processing" />
          <el-option label="待处理" value="pending" />
          <el-option label="处理失败" value="failed" />
        </el-select>
      </div>
      <div class="toolbar-actions">
        <el-button text size="small" @click="expandAll">全部展开</el-button>
        <el-button text size="small" @click="collapseAll">全部折叠</el-button>
      </div>
    </div>

    <div class="docs-stats-bar" v-if="docTreeData.length > 0">
      <div class="stat-item">
        <span class="stat-value">{{ totalDocCount }}</span>
        <span class="stat-label">文档总数</span>
      </div>
      <div class="stat-item stat-success">
        <span class="stat-value">{{ completedCount }}</span>
        <span class="stat-label">已处理</span>
      </div>
      <div class="stat-item stat-warning">
        <span class="stat-value">{{ processingCount }}</span>
        <span class="stat-label">处理中</span>
      </div>
      <div class="stat-item stat-danger">
        <span class="stat-value">{{ failedCount }}</span>
        <span class="stat-label">处理失败</span>
      </div>
      <div class="stat-item stat-info">
        <span class="stat-value">{{ pendingCount }}</span>
        <span class="stat-label">待处理</span>
      </div>
      <div class="stat-divider"></div>
      <div class="stat-item">
        <span class="stat-value">{{ totalChunkCount }}</span>
        <span class="stat-label">总切片数</span>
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
        :props="treeProps"
        node-key="id"
        :default-expanded-keys="defaultExpandedKeys"
        :expand-on-click-node="false"
        :filter-node-method="filterNode"
        show-checkbox
        @check="handleTreeCheck"
        @node-click="handleNodeClick"
        @node-contextmenu="handleContextMenu"
        highlight-current
        class="doc-tree"
        :indent="16"
      >
        <template #default="{ node, data }">
          <div
            class="doc-tree-node"
            :class="{
              'is-folder': data.is_folder,
              'is-file': !data.is_folder,
              [`status-${data.status}`]: !data.is_folder && data.status,
            }"
          >
            <div class="node-left">
              <div v-if="data.is_folder" class="node-icon-wrapper folder-icon-wrapper" :class="{ 'is-expanded': node.expanded }">
                <el-icon :size="16"><Folder /></el-icon>
              </div>
              <div v-else class="node-icon-wrapper" :class="fileIconWrapperClass(data.file_type)">
                <el-icon :size="14"><component :is="fileIconComponent(data.file_type)" /></el-icon>
              </div>
              <span class="node-label" :title="data.label">{{ data.short_name || data.label }}</span>
              <el-tag v-if="data.is_folder" size="small" type="info" class="folder-count" round>
                {{ countFolderDocs(data) }}
              </el-tag>
            </div>
            <div v-if="!data.is_folder" class="node-right">
              <el-tag
                :type="statusTagType(data.status)"
                size="small"
                class="status-tag"
                effect="plain"
                round
              >
                {{ statusLabel(data.status) }}
              </el-tag>
              <span class="node-meta">{{ formatFileSize(data.file_size) }}</span>
              <span class="node-meta">{{ data.chunk_count || 0 }} 切片</span>
              <span class="node-meta">{{ formatTime(data.created_at) }}</span>
              <div class="node-actions">
                <el-tooltip content="切片详情" placement="top" :show-after="500">
                  <el-button text size="small" @click.stop="viewChunks(data)">
                    <el-icon><View /></el-icon>
                  </el-button>
                </el-tooltip>
                <el-tooltip content="重新处理" placement="top" :show-after="500">
                  <el-button text size="small" @click.stop="reprocessDoc(data)">
                    <el-icon><RefreshRight /></el-icon>
                  </el-button>
                </el-tooltip>
                <el-tooltip content="删除" placement="top" :show-after="500">
                  <el-button text size="small" type="danger" @click.stop="deleteDoc(data)">
                    <el-icon><Delete /></el-icon>
                  </el-button>
                </el-tooltip>
              </div>
            </div>
            <div v-else class="node-right folder-right">
              <span class="node-meta">{{ formatTime(data.created_at) }}</span>
              <div class="node-actions">
                <el-tooltip content="删除文件夹" placement="top" :show-after="500">
                  <el-button text size="small" type="danger" @click.stop="deleteFolder(data)">
                    <el-icon><Delete /></el-icon>
                  </el-button>
                </el-tooltip>
              </div>
            </div>
          </div>
        </template>
      </el-tree>
    </div>

    <teleport to="body">
      <div
        v-if="contextMenu.visible"
        class="context-menu"
        :style="{ left: contextMenu.x + 'px', top: contextMenu.y + 'px' }"
        @click="contextMenu.visible = false"
      >
        <template v-if="contextMenu.data?.is_folder">
          <div class="context-menu-item" @click="expandFolder(contextMenu.data)">
            <el-icon><FolderOpened /></el-icon>
            <span>展开文件夹</span>
          </div>
          <div class="context-menu-item danger" @click="deleteFolder(contextMenu.data)">
            <el-icon><Delete /></el-icon>
            <span>删除文件夹</span>
          </div>
        </template>
        <template v-else-if="contextMenu.data">
          <div class="context-menu-item" @click="viewChunks(contextMenu.data)">
            <el-icon><View /></el-icon>
            <span>查看切片</span>
          </div>
          <div class="context-menu-item" @click="reprocessDoc(contextMenu.data)">
            <el-icon><RefreshRight /></el-icon>
            <span>重新处理</span>
          </div>
          <div class="context-menu-divider"></div>
          <div class="context-menu-item danger" @click="deleteDoc(contextMenu.data)">
            <el-icon><Delete /></el-icon>
            <span>删除文档</span>
          </div>
        </template>
      </div>
    </teleport>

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
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { kbApi } from '../api'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  ArrowLeft, Folder, FolderOpened, Document, Close, UploadFilled, Loading,
  View, Delete, RefreshRight, Search,
} from '@element-plus/icons-vue'

const route = useRoute()
const router = useRouter()
const kbId = route.params.id

const kbName = ref('')
const docTreeData = ref([])
const loading = ref(false)
const rebuilding = ref(false)
const selectedDocIds = ref([])
const selectedFolderIds = ref([])
const batchDeleting = ref(false)
const treeRef = ref(null)
const filterText = ref('')
const statusFilter = ref('')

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

const contextMenu = ref({
  visible: false,
  x: 0,
  y: 0,
  data: null,
})

const treeProps = {
  children: 'children',
  label: 'label',
  isLeaf: (data) => !data.is_folder,
}

const defaultExpandedKeys = computed(() => {
  const keys = []
  function collectFolderKeys(nodes) {
    for (const node of nodes) {
      if (node.is_folder) {
        keys.push(node.id)
        if (node.children) collectFolderKeys(node.children)
      }
    }
  }
  collectFolderKeys(docTreeData.value)
  return keys.slice(0, 3)
})

const totalDocCount = computed(() => {
  let count = 0
  function countDocs(nodes) {
    for (const node of nodes) {
      if (!node.is_folder) count++
      if (node.children) countDocs(node.children)
    }
  }
  countDocs(docTreeData.value)
  return count
})

const totalFolderCount = computed(() => {
  let count = 0
  function countFolders(nodes) {
    for (const node of nodes) {
      if (node.is_folder) count++
      if (node.children) countFolders(node.children)
    }
  }
  countFolders(docTreeData.value)
  return count
})

const checkedCount = computed(() => selectedDocIds.value.length + selectedFolderIds.value.length)

const completedCount = computed(() => {
  let count = 0
  function walk(nodes) {
    for (const n of nodes) {
      if (!n.is_folder && n.status === 'completed') count++
      if (n.children) walk(n.children)
    }
  }
  walk(docTreeData.value)
  return count
})

const processingCount = computed(() => {
  let count = 0
  function walk(nodes) {
    for (const n of nodes) {
      if (!n.is_folder && n.status === 'processing') count++
      if (n.children) walk(n.children)
    }
  }
  walk(docTreeData.value)
  return count
})

const failedCount = computed(() => {
  let count = 0
  function walk(nodes) {
    for (const n of nodes) {
      if (!n.is_folder && n.status === 'failed') count++
      if (n.children) walk(n.children)
    }
  }
  walk(docTreeData.value)
  return count
})

const pendingCount = computed(() => {
  let count = 0
  function walk(nodes) {
    for (const n of nodes) {
      if (!n.is_folder && n.status === 'pending') count++
      if (n.children) walk(n.children)
    }
  }
  walk(docTreeData.value)
  return count
})

const totalChunkCount = computed(() => {
  let count = 0
  function walk(nodes) {
    for (const n of nodes) {
      if (!n.is_folder) count += (n.chunk_count || 0)
      if (n.children) walk(n.children)
    }
  }
  walk(docTreeData.value)
  return count
})

watch(filterText, () => {
  treeRef.value?.filter('')
})

watch(statusFilter, () => {
  treeRef.value?.filter('')
})

onMounted(async () => {
  await loadKbInfo()
  await loadDocs()
  document.addEventListener('click', hideContextMenu)
  document.addEventListener('contextmenu', hideContextMenuOnOthers)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', hideContextMenu)
  document.removeEventListener('contextmenu', hideContextMenuOnOthers)
})

function hideContextMenu() {
  contextMenu.value.visible = false
}

function hideContextMenuOnOthers() {
  if (contextMenu.value.visible) {
    contextMenu.value.visible = false
  }
}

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

function filterNode(value, data) {
  if (data.is_folder) return true
  const statusMatch = !statusFilter.value || data.status === statusFilter.value
  if (!filterText.value) return statusMatch
  const keyword = filterText.value.toLowerCase()
  const textMatch = (data.label?.toLowerCase().includes(keyword)) || (data.short_name?.toLowerCase().includes(keyword))
  return textMatch && statusMatch
}

function expandAll() {
  const tree = treeRef.value
  if (!tree) return
  const nodes = tree.store._getAllNodes()
  nodes.forEach(node => { node.expanded = true })
}

function collapseAll() {
  const tree = treeRef.value
  if (!tree) return
  const nodes = tree.store._getAllNodes()
  nodes.forEach(node => { node.expanded = false })
}

function handleNodeClick(data) {
  if (!data.is_folder) {
    treeRef.value?.setCurrentKey(data.id)
  }
}

function handleContextMenu(event, data) {
  event.preventDefault()
  contextMenu.value = {
    visible: true,
    x: event.clientX,
    y: event.clientY,
    data,
  }
}

function expandFolder(data) {
  const tree = treeRef.value
  if (!tree) return
  const node = tree.getNode(data.id)
  if (node) node.expanded = true
}

function countFolderDocs(data) {
  if (!data.children) return 0
  let count = 0
  function walk(nodes) {
    for (const n of nodes) {
      if (!n.is_folder) count++
      if (n.children) walk(n.children)
    }
  }
  walk(data.children)
  return count
}

function collectDocIdsFromFolder(data) {
  const docIds = []
  function walk(nodes) {
    for (const n of nodes) {
      if (!n.is_folder) docIds.push(n.id)
      if (n.children) walk(n.children)
    }
  }
  walk(data.children || [])
  return docIds
}

function fileIconWrapperClass(fileType) {
  const typeMap = {
    pdf: 'file-pdf',
    docx: 'file-word', doc: 'file-word',
    xlsx: 'file-excel', xls: 'file-excel',
    pptx: 'file-ppt', ppt: 'file-ppt',
    txt: 'file-text', md: 'file-text', csv: 'file-text',
  }
  return typeMap[fileType] || 'file-default'
}

function fileIconComponent() {
  return Document
}

function statusTagType(status) {
  const map = { completed: 'success', processing: 'warning', pending: 'info', failed: 'danger' }
  return map[status] || 'info'
}

function statusLabel(status) {
  const map = { completed: '已完成', processing: '处理中', pending: '待处理', failed: '失败' }
  return map[status] || status
}

function formatFileSize(bytes) {
  if (!bytes || bytes <= 0) return ''
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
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

async function deleteFolder(data) {
  const docIds = collectDocIdsFromFolder(data)
  if (docIds.length === 0) {
    ElMessage.info('该文件夹下没有文档')
    return
  }
  try {
    await ElMessageBox.confirm(
      `将删除文件夹"${data.label}"下的所有 ${docIds.length} 个文档，是否继续？`,
      '删除文件夹',
      { type: 'warning' }
    )
    const res = await kbApi.batchDeleteDocuments(kbId, docIds)
    if (res.code === 200) {
      const d = res.data
      ElMessage.success(`删除完成：成功${d.success_count}个${d.fail_count > 0 ? '，失败' + d.fail_count + '个' : ''}`)
      await loadDocs()
    }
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
  selectedFolderIds.value = checkedNodes.filter(n => n.is_folder).map(n => n.id)
}

function clearSelection() {
  treeRef.value?.setCheckedKeys([])
  selectedDocIds.value = []
  selectedFolderIds.value = []
}

async function batchDelete() {
  const allDocIds = [...selectedDocIds.value]
  const folderNames = []

  for (const folderId of selectedFolderIds.value) {
    const folderNode = findNodeById(docTreeData.value, folderId)
    if (folderNode) {
      folderNames.push(folderNode.label)
      const folderDocIds = collectDocIdsFromFolder(folderNode)
      for (const id of folderDocIds) {
        if (!allDocIds.includes(id)) {
          allDocIds.push(id)
        }
      }
    }
  }

  if (allDocIds.length === 0) {
    ElMessage.info('没有可删除的文档')
    return
  }

  const msgParts = []
  if (selectedDocIds.value.length > 0) {
    msgParts.push(`${selectedDocIds.value.length} 个文档`)
  }
  if (selectedFolderIds.value.length > 0) {
    msgParts.push(`${selectedFolderIds.value.length} 个文件夹（含 ${allDocIds.length - selectedDocIds.value.length} 个文档）`)
  }

  try {
    await ElMessageBox.confirm(
      `确定删除选中的 ${msgParts.join(' 和 ')}？共计 ${allDocIds.length} 个文档将被删除。`,
      '批量删除确认',
      { type: 'warning' }
    )
    batchDeleting.value = true
    const res = await kbApi.batchDeleteDocuments(kbId, allDocIds)
    if (res.code === 200) {
      const data = res.data
      ElMessage.success(`删除完成：成功${data.success_count}个${data.fail_count > 0 ? '，失败' + data.fail_count + '个' : ''}`)
      clearSelection()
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

function findNodeById(nodes, id) {
  for (const node of nodes) {
    if (node.id === id) return node
    if (node.children) {
      const found = findNodeById(node.children, id)
      if (found) return found
    }
  }
  return null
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
  padding: 20px;
  height: 100%;
  display: flex;
  flex-direction: column;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
  flex-shrink: 0;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.header-left h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.header-right {
  display: flex;
  gap: 8px;
  align-items: center;
}

.docs-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
  flex-shrink: 0;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.filter-input {
  width: 240px;
}

.status-filter {
  width: 130px;
}

.docs-stats-bar {
  display: flex;
  align-items: center;
  gap: 20px;
  padding: 12px 16px;
  margin-bottom: 12px;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
  flex-shrink: 0;
}

.stat-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
}

.stat-item .stat-value {
  font-size: 20px;
  font-weight: 700;
  color: var(--el-text-color-primary);
  line-height: 1.2;
}

.stat-item .stat-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.stat-item.stat-success .stat-value {
  color: var(--el-color-success);
}

.stat-item.stat-warning .stat-value {
  color: var(--el-color-warning);
}

.stat-item.stat-danger .stat-value {
  color: var(--el-color-danger);
}

.stat-item.stat-info .stat-value {
  color: var(--el-color-info);
}

.stat-divider {
  width: 1px;
  height: 32px;
  background: var(--el-border-color-lighter);
}

.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}

.docs-content {
  flex: 1;
  overflow-y: auto;
  background: var(--el-bg-color);
  border-radius: 10px;
  border: 1px solid var(--el-border-color-lighter);
  padding: 12px;
}

.loading-state {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 40px;
  color: var(--el-text-color-secondary);
}

.empty-state {
  padding: 60px 0;
}

.doc-tree {
  width: 100%;
  --el-tree-node-content-height: 36px;
}

.doc-tree :deep(.el-tree-node__content) {
  height: auto;
  min-height: 40px;
  padding: 4px 0;
  border-radius: 6px;
  transition: background-color 0.15s ease;
}

.doc-tree :deep(.el-tree-node__content:hover) {
  background-color: var(--el-fill-color-light);
}

.doc-tree :deep(.el-tree-node.is-current > .el-tree-node__content) {
  background-color: var(--el-color-primary-light-9);
}

.doc-tree :deep(.el-tree-node__expand-icon) {
  transition: transform 0.2s ease-in-out;
  color: var(--el-text-color-placeholder);
}

.doc-tree :deep(.el-checkbox) {
  margin-right: 4px;
}

.doc-tree-node {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 2px 0;
  gap: 8px;
}

.doc-tree-node.is-folder {
  font-weight: 500;
}

.doc-tree-node.is-file {
  font-weight: 400;
}

.node-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex-shrink: 1;
}

.node-icon-wrapper {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  transition: all 0.2s ease;
}

.folder-icon-wrapper {
  background: var(--el-color-warning-light-8);
  color: var(--el-color-warning-dark-2);
}

.folder-icon-wrapper.is-expanded {
  background: var(--el-color-warning-light-7);
  transform: scale(1.05);
}

.file-pdf {
  background: var(--el-color-danger-light-8);
  color: var(--el-color-danger-dark-2);
}

.file-word {
  background: var(--el-color-primary-light-8);
  color: var(--el-color-primary-dark-2);
}

.file-excel {
  background: var(--el-color-success-light-8);
  color: var(--el-color-success-dark-2);
}

.file-ppt {
  background: var(--el-color-warning-light-8);
  color: var(--el-color-warning-dark-2);
}

.file-text {
  background: var(--el-fill-color);
  color: var(--el-text-color-secondary);
}

.file-default {
  background: var(--el-color-primary-light-8);
  color: var(--el-color-primary-dark-2);
}

.node-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 320px;
  font-size: 14px;
  color: var(--el-text-color-primary);
}

.folder-count {
  margin-left: 2px;
  font-size: 11px;
  padding: 0 6px;
  height: 18px;
  line-height: 18px;
}

.node-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.folder-right {
}

.status-tag {
  min-width: 52px;
  text-align: center;
  font-size: 12px;
}

.node-meta {
  font-size: 12px;
  color: var(--el-text-color-placeholder);
  white-space: nowrap;
}

.node-actions {
  display: flex;
  align-items: center;
  gap: 2px;
}

.context-menu {
  position: fixed;
  z-index: 9999;
  background: var(--el-bg-color-overlay);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  box-shadow: var(--el-box-shadow-light);
  padding: 4px 0;
  min-width: 160px;
}

.context-menu-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 16px;
  font-size: 13px;
  color: var(--el-text-color-regular);
  cursor: pointer;
  transition: background-color 0.15s ease;
}

.context-menu-item:hover {
  background-color: var(--el-fill-color-light);
}

.context-menu-item.danger {
  color: var(--el-color-danger);
}

.context-menu-item.danger:hover {
  background-color: var(--el-color-danger-light-9);
}

.context-menu-divider {
  height: 1px;
  background: var(--el-border-color-lighter);
  margin: 4px 0;
}

.upload-file-list {
  margin-top: 12px;
  max-height: 200px;
  overflow-y: auto;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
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
  color: var(--el-text-color-primary);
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
  color: var(--el-text-color-secondary);
}

.chunks-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 480px;
  overflow-y: auto;
}

.chunk-item {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 10px 12px;
  transition: border-color 0.2s ease;
}

.chunk-item:hover {
  border-color: var(--el-border-color);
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
  color: var(--el-text-color-primary);
}

.chunk-hash {
  font-size: 11px;
  color: var(--el-text-color-placeholder);
  font-family: monospace;
}

.chunk-content {
  font-size: 13px;
  color: var(--el-text-color-regular);
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 120px;
  overflow-y: auto;
  background: var(--el-fill-color-lighter);
  padding: 8px;
  border-radius: 6px;
}

.doc-tree-node.status-failed .node-label {
  color: var(--el-color-danger);
}

.doc-tree-node.status-processing .node-label {
  color: var(--el-color-warning);
}
</style>
