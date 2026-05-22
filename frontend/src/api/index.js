import axios from 'axios'

function _getCsrfTokenFromCookie() {
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/)
  if (!match) return ''
  const cookieValue = decodeURIComponent(match[1])
  return cookieValue.split('.')[0]
}

const api = axios.create({
  baseURL: '/api/v1',
  timeout: 60000,
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
})

api.interceptors.request.use(
  (config) => {
    const csrfToken = _getCsrfTokenFromCookie()
    if (csrfToken && ['post', 'put', 'delete', 'patch'].includes(config.method?.toLowerCase())) {
      config.headers['X-CSRF-Token'] = csrfToken
    }
    return config
  },
  (error) => Promise.reject(error)
)

let _isRefreshing = false
let _refreshSubscribers = []

function _onTokenRefreshed() {
  _refreshSubscribers.forEach((cb) => cb())
  _refreshSubscribers = []
}

function _addRefreshSubscriber(cb) {
  _refreshSubscribers.push(cb)
}

api.interceptors.response.use(
  (response) => response.data,
  async (error) => {
    const originalRequest = error.config

    if (error.response?.status === 401 && !originalRequest._retry) {
      if (originalRequest.url?.includes('/auth/refresh') || originalRequest.url?.includes('/auth/login')) {
        if (window.location.pathname !== '/login') {
          window.location.href = '/login'
        }
        return Promise.reject(error)
      }

      if (_isRefreshing) {
        return new Promise((resolve) => {
          _addRefreshSubscriber(() => {
            resolve(api(originalRequest))
          })
        })
      }

      originalRequest._retry = true
      _isRefreshing = true

      try {
        await api.post('/auth/refresh')
        _onTokenRefreshed()
        return api(originalRequest)
      } catch {
        if (window.location.pathname !== '/login') {
          window.location.href = '/login'
        }
        return Promise.reject(error)
      } finally {
        _isRefreshing = false
      }
    }

    const msg = error.response?.data?.message || error.response?.data?.msg || error.message || '请求失败'
    return Promise.reject(new Error(msg))
  }
)

export const authApi = {
  register: (data) => api.post('/auth/register', data),
  login: (data) => api.post('/auth/login', data),
  refresh: () => api.post('/auth/refresh'),
  logout: () => api.post('/auth/logout'),
  getMe: () => api.get('/auth/me'),
}

export const qaApi = {
  ask: (data) => api.post('/qa/ask', data),
  parseFiles: (files) => {
    const formData = new FormData()
    files.forEach(f => formData.append('files', f))
    return api.post('/qa/parse-files', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000,
    })
  },
  askStream: (data) => {
    const csrfToken = _getCsrfTokenFromCookie()
    const headers = {
      'Content-Type': 'application/json',
    }
    if (csrfToken) {
      headers['X-CSRF-Token'] = csrfToken
    }
    return fetch('/api/v1/qa/ask/stream', {
      method: 'POST',
      headers,
      credentials: 'include',
      body: JSON.stringify(data),
    })
  },
  listSessions: (page = 1, perPage = 20) => api.get('/qa/sessions', { params: { page, per_page: perPage } }),
  createSession: (data) => api.post('/qa/sessions', data),
  getSession: (id) => api.get(`/qa/sessions/${id}`),
  getMessages: (id) => api.get(`/qa/sessions/${id}/messages`),
  deleteSession: (id) => api.delete(`/qa/sessions/${id}`),
  submitFeedback: (data) => api.post('/qa/feedback', data),
}

export const kbApi = {
  list: (page = 1, perPage = 20) => api.get('/knowledge-bases', { params: { page, per_page: perPage } }),
  listAll: (page = 1, perPage = 100) => api.get('/knowledge-bases', { params: { page, per_page: perPage } }),
  create: (data) => api.post('/knowledge-bases', data),
  get: (id) => api.get(`/knowledge-bases/${id}`),
  update: (id, data) => api.put(`/knowledge-bases/${id}`, data),
  delete: (id) => api.delete(`/knowledge-bases/${id}`),
  listDocuments: (id, page = 1, perPage = 20) => api.get(`/knowledge-bases/${id}/documents`, { params: { page, per_page: perPage } }),
  listDocumentsTree: (id) => api.get(`/knowledge-bases/${id}/documents/tree`),
  listAllDocuments: (search = '', page = 1, perPage = 50) => api.get('/knowledge-bases/all-documents', { params: { search, page, per_page: perPage } }),
  uploadDocument: (id, file, folderPath = '') => {
    const formData = new FormData()
    formData.append('file', file)
    if (folderPath) {
      formData.append('folder_path', folderPath)
    }
    return api.post(`/knowledge-bases/${id}/documents`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
  batchUploadDocuments: (id, files, folderPaths = {}) => {
    const formData = new FormData()
    files.forEach(f => formData.append('files', f))
    if (Object.keys(folderPaths).length > 0) {
      formData.append('folder_paths', JSON.stringify(folderPaths))
    }
    return api.post(`/knowledge-bases/${id}/documents/batch`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 300000,
    })
  },
  deleteDocument: (kbId, docId) => api.delete(`/knowledge-bases/${kbId}/documents/${docId}`),
  batchDeleteDocuments: (kbId, docIds) => api.post(`/knowledge-bases/${kbId}/documents/batch-delete`, { doc_ids: docIds }),
  getDocumentChunks: (kbId, docId, page = 1, perPage = 20) => api.get(`/knowledge-bases/${kbId}/documents/${docId}/chunks`, { params: { page, per_page: perPage } }),
  reprocessDocument: (kbId, docId) => api.post(`/knowledge-bases/${kbId}/documents/${docId}/reprocess`),
  rebuildIndex: (id) => api.post(`/knowledge-bases/${id}/rebuild-index`),
  vectorEngine: () => api.get('/knowledge-bases/vector-engine'),
  cacheStats: (id) => api.get(`/knowledge-bases/${id}/cache`),
  invalidateCache: (id) => api.post(`/knowledge-bases/${id}/cache/invalidate`),
  longDocSummary: (kbId, docId) => api.get(`/knowledge-bases/${kbId}/documents/${docId}/long-doc-summary`),
  listPermissions: (id) => api.get(`/knowledge-bases/${id}/permissions`),
  grantPermission: (id, data) => api.post(`/knowledge-bases/${id}/permissions`, data),
  revokePermission: (id, userId) => api.delete(`/knowledge-bases/${id}/permissions/${userId}`),
}

export const userApi = {
  list: (page = 1, perPage = 20) => api.get('/users', { params: { page, per_page: perPage } }),
  create: (data) => api.post('/users', data),
  get: (id) => api.get(`/users/${id}`),
  update: (id, data) => api.put(`/users/${id}`, data),
  changePassword: (id, data) => api.post(`/users/${id}/change-password`, data),
  resetPassword: (id, data) => api.post(`/users/${id}/reset-password`, data),
  toggleActive: (id) => api.post(`/users/${id}/toggle-active`),
  getTokenUsage: (id, days = 30) => api.get(`/users/${id}/token-usage`, { params: { days } }),
}

export const adminApi = {
  listDepartments: (page = 1, perPage = 20, parentId = null) =>
    api.get('/admin/departments', { params: { page, per_page: perPage, parent_id: parentId } }),
  createDepartment: (data) => api.post('/admin/departments', data),
  getDepartment: (id) => api.get(`/admin/departments/${id}`),
  updateDepartment: (id, data) => api.put(`/admin/departments/${id}`, data),
  deleteDepartment: (id) => api.delete(`/admin/departments/${id}`),
  listDepartmentMembers: (id, page = 1, perPage = 20) =>
    api.get(`/admin/departments/${id}/members`, { params: { page, per_page: perPage } }),
  addDepartmentMember: (deptId, userId) => api.post(`/admin/departments/${deptId}/members`, { user_id: userId }),
  removeDepartmentMember: (deptId, userId) => api.delete(`/admin/departments/${deptId}/members/${userId}`),
  listAuditLogs: (params) => api.get('/admin/audit-logs', { params }),
  getAuditStats: (days = 7) => api.get('/admin/audit-stats', { params: { days } }),
  listAllKnowledgeBases: (params) => api.get('/admin/knowledge-bases', { params }),
  adminUpdateKnowledgeBase: (id, data) => api.put(`/admin/knowledge-bases/${id}`, data),
  adminDeleteKnowledgeBase: (id) => api.delete(`/admin/knowledge-bases/${id}`),
  getUserDepartments: (userId) => api.get(`/admin/user-departments/${userId}`),
  getUserPermissions: (userId) => api.get(`/admin/user-permissions/${userId}`),
}

export const monitoringApi = {
  health: () => api.get('/monitoring/health'),
  stats: () => api.get('/monitoring/stats'),
  auditLogs: (params) => api.get('/monitoring/audit-logs', { params }),
  auditStats: (params) => api.get('/monitoring/audit-stats', { params }),
  taskStatus: (taskId) => api.get(`/monitoring/task-status/${taskId}`),
  tokenReport: (params) => api.get('/monitoring/token-usage', { params }),
  qualityStats: (params) => api.get('/monitoring/quality-stats', { params }),
  feedbackList: (params) => api.get('/monitoring/feedback-list', { params }),
  qualityRecords: (params) => api.get('/monitoring/quality-records', { params }),
  qualityReevaluate: (data) => api.post('/monitoring/quality-reevaluate', data),
  alertRules: () => api.get('/monitoring/alerts/rules'),
  activeAlerts: () => api.get('/monitoring/alerts/active'),
  alertHistory: (limit = 50) => api.get('/monitoring/alerts/history', { params: { limit } }),
  evaluateAlerts: () => api.post('/monitoring/alerts/evaluate'),
  accuracySummary: () => api.get('/monitoring/accuracy/summary'),
  accuracyTrend: (params) => api.get('/monitoring/accuracy/trend', { params }),
  accuracyClaims: (params) => api.get('/monitoring/accuracy/claims', { params }),
  hallucinationHotspots: (params) => api.get('/monitoring/accuracy/hallucination-hotspots', { params }),
  accuracyFeedbackHistory: (params) => api.get('/monitoring/accuracy/feedback-history', { params }),
  adaptiveWeights: () => api.get('/qa/adaptive-weights'),
  resetAdaptiveWeights: () => api.post('/qa/adaptive-weights/reset'),
}

export const workflowApi = {
  list: (page = 1, perPage = 20) => api.get('/workflows', { params: { page, per_page: perPage } }),
  create: (data) => api.post('/workflows', data),
  get: (id) => api.get(`/workflows/${id}`),
  update: (id, data) => api.put(`/workflows/${id}`, data),
  delete: (id) => api.delete(`/workflows/${id}`),
  execute: (id, input = {}) => api.post(`/workflows/${id}/execute`, { input }),
  listExecutions: (id, page = 1, perPage = 20) => api.get(`/workflows/${id}/executions`, { params: { page, per_page: perPage } }),
  nodeTypes: () => api.get('/workflows/node-types'),
}

export const graphApi = {
  getGraph: (kbId, format = 'echarts', entityLimit = 500, relationLimit = 1000, community = false) =>
    api.get(`/graph/${kbId}`, { params: { format, entity_limit: entityLimit, relation_limit: relationLimit, community } }),
  search: (kbId, query, topK = 10, maxHops = 2) =>
    api.get(`/graph/${kbId}/search`, { params: { query, top_k: topK, max_hops: maxHops } }),
  stats: (kbId) => api.get(`/graph/${kbId}/stats`),
  entities: (kbId, type = null, namePrefix = null, limit = 100) =>
    api.get(`/graph/${kbId}/entities`, { params: { type, name_prefix: namePrefix, limit } }),
  relations: (kbId, source = null, target = null, type = null, limit = 100) =>
    api.get(`/graph/${kbId}/relations`, { params: { source, target, type, limit } }),
  build: (kbId, data) => api.post(`/graph/${kbId}/build`, data),
  expand: (kbId, entities, maxHops = 2, limit = 50) =>
    api.get(`/graph/${kbId}/expand`, { params: { entities, max_hops: maxHops, limit } }),
  engines: (kbId) => api.get(`/graph/${kbId}/engines`),
  configure: (kbId, data) => api.post(`/graph/${kbId}/configure`, data),
  delete: (kbId) => api.delete(`/graph/${kbId}`),
  getCommunities: (kbId) => api.get(`/graph/${kbId}/communities`),
  detectCommunities: (kbId, force = false) => api.post(`/graph/${kbId}/communities/detect`, { force }),
  getCommunityDetail: (kbId, communityId) => api.get(`/graph/${kbId}/communities/${communityId}`),
  searchCommunities: (kbId, query, topK = 5) => api.get(`/graph/${kbId}/communities/search`, { params: { query, top_k: topK } }),
}

export const multimodalApi = {
  analyzeImage: (formData) => api.post('/multimodal/analyze-image', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  }),
  transcribeAudio: (formData) => api.post('/multimodal/transcribe-audio', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 120000,
  }),
  supportedFormats: () => api.get('/multimodal/supported-formats'),
}

export const promptsApi = {
  list: () => api.get('/prompts'),
  get: (promptId, version = 'latest') => api.get(`/prompts/${promptId}`, { params: { version } }),
  render: (promptId, variables) => api.post(`/prompts/${promptId}/render`, { variables }),
  update: (promptId, template, changelog = '') => api.put(`/prompts/${promptId}`, { template, changelog }),
  rollback: (promptId, targetVersion) => api.post(`/prompts/${promptId}/rollback`, { target_version: targetVersion }),
  reload: () => api.post('/prompts/reload'),
  reloadOne: (promptId) => api.post(`/prompts/${promptId}/reload`),
}

export const dataManagementApi = {
  requestDeletion: (userId, scope = 'all') => api.post('/admin/data-deletion/request', { user_id: userId, scope }),
  getDeletionStatus: (requestId) => api.get(`/admin/data-deletion/${requestId}/status`),
  cancelDeletion: (requestId) => api.post(`/admin/data-deletion/${requestId}/cancel`),
  executeDeletion: (requestId) => api.post(`/admin/data-deletion/${requestId}/execute`),
  exportUserData: (userId) => api.get(`/admin/data-deletion/${userId}/export`),
  listPendingDeletions: (userId) => api.get(`/admin/data-deletion/${userId}/pending`),
  enforceRetention: () => api.post('/admin/data-retention/enforce'),
  previewRetention: () => api.get('/admin/data-retention/preview'),
}

export default api
