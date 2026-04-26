import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { kbApi } from '../api'

export const useKnowledgeBaseStore = defineStore('knowledgeBase', () => {
  const knowledgeBases = ref([])
  const currentKb = ref(null)
  const total = ref(0)
  const page = ref(1)
  const perPage = ref(20)
  const isLoading = ref(false)
  const error = ref(null)

  const hasMore = computed(() => knowledgeBases.value.length < total.value)

  async function fetchKnowledgeBases(options = {}) {
    const targetPage = options.page || page.value
    const targetPerPage = options.perPage || perPage.value
    const resetList = options.reset !== undefined ? options.reset : targetPage === 1

    isLoading.value = true
    error.value = null

    try {
      const res = await kbApi.list(targetPage, targetPerPage)
      if (res.code === 200) {
        const data = res.data
        if (resetList) {
          knowledgeBases.value = data.knowledge_bases || []
        } else {
          knowledgeBases.value.push(...(data.knowledge_bases || []))
        }
        total.value = data.total || 0
        page.value = targetPage
        perPage.value = targetPerPage
      }
    } catch (e) {
      error.value = e.message || '获取知识库列表失败'
      console.error('Failed to fetch knowledge bases:', e)
    } finally {
      isLoading.value = false
    }
  }

  async function fetchKnowledgeBaseById(kbId) {
    isLoading.value = true
    error.value = null

    try {
      const res = await kbApi.get(kbId)
      if (res.code === 200) {
        currentKb.value = res.data
        return res.data
      }
    } catch (e) {
      error.value = e.message || '获取知识库详情失败'
      console.error('Failed to fetch knowledge base:', e)
    } finally {
      isLoading.value = false
    }
    return null
  }

  async function createKnowledgeBase(data) {
    isLoading.value = true
    error.value = null

    try {
      const res = await kbApi.create(data)
      if (res.code === 200) {
        await fetchKnowledgeBases({ reset: true })
        return res.data
      }
      error.value = res.message || '创建知识库失败'
    } catch (e) {
      error.value = e.message || '创建知识库失败'
      console.error('Failed to create knowledge base:', e)
    } finally {
      isLoading.value = false
    }
    return null
  }

  async function updateKnowledgeBase(kbId, data) {
    isLoading.value = true
    error.value = null

    try {
      const res = await kbApi.update(kbId, data)
      if (res.code === 200) {
        if (currentKb.value?.id === kbId) {
          currentKb.value = res.data
        }
        const idx = knowledgeBases.value.findIndex(kb => kb.id === kbId)
        if (idx !== -1) {
          knowledgeBases.value[idx] = res.data
        }
        return res.data
      }
      error.value = res.message || '更新知识库失败'
    } catch (e) {
      error.value = e.message || '更新知识库失败'
      console.error('Failed to update knowledge base:', e)
    } finally {
      isLoading.value = false
    }
    return null
  }

  async function deleteKnowledgeBase(kbId) {
    isLoading.value = true
    error.value = null

    try {
      const res = await kbApi.delete(kbId)
      if (res.code === 200) {
        knowledgeBases.value = knowledgeBases.value.filter(kb => kb.id !== kbId)
        total.value = Math.max(0, total.value - 1)
        if (currentKb.value?.id === kbId) {
          currentKb.value = null
        }
        return true
      }
      error.value = res.message || '删除知识库失败'
    } catch (e) {
      error.value = e.message || '删除知识库失败'
      console.error('Failed to delete knowledge base:', e)
    } finally {
      isLoading.value = false
    }
    return false
  }

  async function rebuildIndex(kbId) {
    error.value = null

    try {
      const res = await kbApi.rebuildIndex(kbId)
      if (res.code === 200) {
        return res.data
      }
      error.value = res.message || '重建索引失败'
    } catch (e) {
      error.value = e.message || '重建索引失败'
      console.error('Failed to rebuild index:', e)
    }
    return null
  }

  function clearCurrentKb() {
    currentKb.value = null
  }

  function clearError() {
    error.value = null
  }

  return {
    knowledgeBases,
    currentKb,
    total,
    page,
    perPage,
    isLoading,
    error,
    hasMore,
    fetchKnowledgeBases,
    fetchKnowledgeBaseById,
    createKnowledgeBase,
    updateKnowledgeBase,
    deleteKnowledgeBase,
    rebuildIndex,
    clearCurrentKb,
    clearError,
  }
})
