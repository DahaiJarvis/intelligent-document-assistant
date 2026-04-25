import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
  },
})

api.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('access_token')
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
    return config
  },
  (error) => Promise.reject(error)
)

api.interceptors.response.use(
  (response) => response.data,
  (error) => {
    if (error.response && error.response.status === 401) {
      localStorage.removeItem('access_token')
      localStorage.removeItem('refresh_token')
      if (window.location.pathname !== '/login') {
        window.location.href = '/login'
      }
    }
    const msg = error.response?.data?.message || error.response?.data?.msg || error.message || '请求失败'
    return Promise.reject(new Error(msg))
  }
)

export const authApi = {
  register: (data) => api.post('/auth/register', data),
  login: (data) => api.post('/auth/login', data),
  refresh: (refreshToken) => api.post('/auth/refresh', { refresh_token: refreshToken }),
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
    const token = localStorage.getItem('access_token')
    return fetch('/api/qa/ask/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${token}`,
      },
      body: JSON.stringify(data),
    })
  },
  listSessions: (page = 1, perPage = 20) => api.get('/qa/sessions', { params: { page, per_page: perPage } }),
  createSession: (data) => api.post('/qa/sessions', data),
  getSession: (id) => api.get(`/qa/sessions/${id}`),
  getMessages: (id) => api.get(`/qa/sessions/${id}/messages`),
  deleteSession: (id) => api.delete(`/qa/sessions/${id}`),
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
}

export default api
