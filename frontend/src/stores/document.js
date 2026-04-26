import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { kbApi } from '../api'

export const useDocumentStore = defineStore('document', () => {
  const documents = ref([])
  const documentTree = ref([])
  const total = ref(0)
  const page = ref(1)
  const perPage = ref(20)
  const isLoading = ref(false)
  const isUploading = ref(false)
  const uploadProgress = ref(0)
  const error = ref(null)
  const currentKbId = ref(null)

  const hasMore = computed(() => documents.value.length < total.value)

  const TASK_STATUS_POLLING_INTERVAL = 2000
  const TASK_STATUS_MAX_POLLS = 60

  async function fetchDocuments(kbId, options = {}) {
    currentKbId.value = kbId
    const targetPage = options.page || page.value
    const targetPerPage = options.perPage || perPage.value
    const resetList = options.reset !== undefined ? options.reset : targetPage === 1

    isLoading.value = true
    error.value = null

    try {
      const res = await kbApi.listDocuments(kbId, targetPage, targetPerPage)
      if (res.code === 200) {
        const data = res.data
        if (resetList) {
          documents.value = data.documents || []
        } else {
          documents.value.push(...(data.documents || []))
        }
        total.value = data.total || 0
        page.value = targetPage
        perPage.value = targetPerPage
      }
    } catch (e) {
      error.value = e.message || '获取文档列表失败'
      console.error('Failed to fetch documents:', e)
    } finally {
      isLoading.value = false
    }
  }

  async function fetchDocumentTree(kbId) {
    currentKbId.value = kbId
    isLoading.value = true
    error.value = null

    try {
      const res = await kbApi.listDocumentsTree(kbId)
      if (res.code === 200) {
        documentTree.value = res.data || []
      }
    } catch (e) {
      error.value = e.message || '获取文档树失败'
      console.error('Failed to fetch document tree:', e)
    } finally {
      isLoading.value = false
    }
  }

  async function uploadDocument(kbId, file, folderPath = '') {
    isUploading.value = true
    uploadProgress.value = 0
    error.value = null

    try {
      const res = await kbApi.uploadDocument(kbId, file, folderPath)
      if (res.code === 200) {
        const docData = res.data

        if (docData.status === 'duplicate') {
          return { success: true, duplicate: true, message: docData.message }
        }

        if (docData.status === 'processing') {
          pollDocumentStatus(kbId, docData.id)
        }

        await fetchDocuments(kbId, { reset: true })
        return { success: true, data: docData }
      }
      error.value = res.message || '上传文档失败'
      return { success: false, message: error.value }
    } catch (e) {
      error.value = e.message || '上传文档失败'
      console.error('Failed to upload document:', e)
      return { success: false, message: error.value }
    } finally {
      isUploading.value = false
      uploadProgress.value = 100
    }
  }

  async function batchUploadDocuments(kbId, files, folderPaths = {}) {
    isUploading.value = true
    uploadProgress.value = 0
    error.value = null

    try {
      const res = await kbApi.batchUploadDocuments(kbId, files, folderPaths)
      if (res.code === 200) {
        await fetchDocuments(kbId, { reset: true })
        await fetchDocumentTree(kbId)
        return { success: true, data: res.data }
      }
      error.value = res.message || '批量上传失败'
      return { success: false, message: error.value }
    } catch (e) {
      error.value = e.message || '批量上传失败'
      console.error('Failed to batch upload documents:', e)
      return { success: false, message: error.value }
    } finally {
      isUploading.value = false
      uploadProgress.value = 100
    }
  }

  async function deleteDocument(kbId, docId) {
    error.value = null

    try {
      const res = await kbApi.deleteDocument(kbId, docId)
      if (res.code === 200) {
        documents.value = documents.value.filter(d => d.id !== docId)
        total.value = Math.max(0, total.value - 1)
        return true
      }
      error.value = res.message || '删除文档失败'
    } catch (e) {
      error.value = e.message || '删除文档失败'
      console.error('Failed to delete document:', e)
    }
    return false
  }

  async function batchDeleteDocuments(kbId, docIds) {
    error.value = null

    try {
      const res = await kbApi.batchDeleteDocuments(kbId, docIds)
      if (res.code === 200) {
        const deletedSet = new Set(docIds)
        documents.value = documents.value.filter(d => !deletedSet.has(d.id))
        total.value = Math.max(0, total.value - docIds.length)
        return true
      }
      error.value = res.message || '批量删除失败'
    } catch (e) {
      error.value = e.message || '批量删除失败'
      console.error('Failed to batch delete documents:', e)
    }
    return false
  }

  async function reprocessDocument(kbId, docId) {
    error.value = null

    try {
      const res = await kbApi.reprocessDocument(kbId, docId)
      if (res.code === 200) {
        await fetchDocuments(kbId, { reset: true })
        return true
      }
      error.value = res.message || '重新处理文档失败'
    } catch (e) {
      error.value = e.message || '重新处理文档失败'
      console.error('Failed to reprocess document:', e)
    }
    return false
  }

  async function pollDocumentStatus(kbId, docId) {
    let pollCount = 0

    const poll = async () => {
      if (pollCount >= TASK_STATUS_MAX_POLLS) return

      try {
        await fetchDocuments(kbId, { reset: true })
        const doc = documents.value.find(d => d.id === docId)

        if (doc && (doc.status === 'completed' || doc.status === 'failed')) {
          return
        }

        pollCount++
        setTimeout(poll, TASK_STATUS_POLLING_INTERVAL)
      } catch {
        pollCount++
        setTimeout(poll, TASK_STATUS_POLLING_INTERVAL)
      }
    }

    setTimeout(poll, TASK_STATUS_POLLING_INTERVAL)
  }

  async function pollTaskStatus(taskId) {
    const { monitoringApi } = await import('../api')
    let pollCount = 0

    const poll = async () => {
      if (pollCount >= TASK_STATUS_MAX_POLLS) return

      try {
        const res = await monitoringApi.taskStatus(taskId)
        if (res.code === 200) {
          const { state } = res.data
          if (state === 'SUCCESS' || state === 'FAILURE') {
            if (currentKbId.value) {
              await fetchDocuments(currentKbId.value, { reset: true })
            }
            return
          }
        }
      } catch {
        // continue polling
      }

      pollCount++
      setTimeout(poll, TASK_STATUS_POLLING_INTERVAL)
    }

    setTimeout(poll, TASK_STATUS_POLLING_INTERVAL)
  }

  function clearDocuments() {
    documents.value = []
    documentTree.value = []
    total.value = 0
    page.value = 1
    currentKbId.value = null
  }

  function clearError() {
    error.value = null
  }

  return {
    documents,
    documentTree,
    total,
    page,
    perPage,
    isLoading,
    isUploading,
    uploadProgress,
    error,
    currentKbId,
    hasMore,
    fetchDocuments,
    fetchDocumentTree,
    uploadDocument,
    batchUploadDocuments,
    deleteDocument,
    batchDeleteDocuments,
    reprocessDocument,
    pollDocumentStatus,
    pollTaskStatus,
    clearDocuments,
    clearError,
  }
})
