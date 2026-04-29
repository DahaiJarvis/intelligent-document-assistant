import axios from 'axios'

function _getCsrfTokenFromCookie() {
  const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]*)/)
  if (!match) return ''
  const cookieValue = decodeURIComponent(match[1])
  return cookieValue.split('.')[0]
}

const api = axios.create({
  baseURL: '/api',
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
    return fetch('/api/qa/ask/stream', {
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

export const financialApi = {
  analyzeContract: (data) => api.post('/financial/contract/analyze', data),
  parseReport: (data) => api.post('/financial/report/parse', data),
  parseCreditReport: (data) => api.post('/financial/credit/parse', data),
  getOntology: (params) => api.get('/financial/ontology', { params }),
  getContractTypes: () => api.get('/financial/contract-types'),
  getRiskRules: (params) => api.get('/financial/risk-rules', { params }),
}

export const legalApi = {
  compareVersions: (data) => api.post('/legal/contract/compare', data),
  matchCases: (data) => api.post('/legal/case/match', data),
  annotateRisks: (data) => api.post('/legal/contract/annotate', data),
  getOntology: (params) => api.get('/legal/ontology', { params }),
  getContractTypes: () => api.get('/legal/contract-types'),
  getRiskRules: (params) => api.get('/legal/risk-rules', { params }),
  getCaseCauses: () => api.get('/legal/case-causes'),
  getCases: () => api.get('/legal/cases'),
}

export const complianceApi = {
  detectPii: (data) => api.post('/compliance/pii/detect', data),
  getPiiTypes: () => api.get('/compliance/pii/types'),
  maskPii: (data) => api.post('/compliance/pii/mask', data),
  getMaskStrategies: () => api.get('/compliance/mask/strategies'),
  getMaskScenarios: () => api.get('/compliance/mask/scenarios'),
  auditDocument: (data) => api.post('/compliance/audit', data),
  getRules: (params) => api.get('/compliance/rules', { params }),
  getRuleCategories: () => api.get('/compliance/rules/categories'),
  getRuleCount: () => api.get('/compliance/rules/count'),
  grantPermission: (data) => api.post('/compliance/permission/grant', data),
  revokePermission: (data) => api.post('/compliance/permission/revoke', data),
  checkPermission: (params) => api.get('/compliance/permission/check', { params }),
  getDocumentPermissions: (documentId, params) => api.get(`/compliance/permission/document/${documentId}`, { params }),
  getPermissionLogs: (params) => api.get('/compliance/permission/logs', { params }),
  generateDjcp2Report: (data) => api.post('/compliance/security-report/djcp2', data),
  getDjcp2Categories: () => api.get('/compliance/security-report/djcp2/categories'),
  getDjcp2Items: (params) => api.get('/compliance/security-report/djcp2/items', { params }),
}

export const collaborationApi = {
  integrateDocuments: (data) => api.post('/collaboration/integrate', data),
  extractFields: (data) => api.post('/collaboration/extract-fields', data),
  compareDocuments: (data) => api.post('/collaboration/compare', data),
  getTemplates: () => api.get('/collaboration/templates'),
  getTemplateFields: (templateType) => api.get(`/collaboration/templates/${templateType}/fields`),
  findRelatedDocs: (data) => api.post('/collaboration/related-docs', data),
  multiDocQuery: (data) => api.post('/collaboration/multi-doc-query', data),
  detectConflicts: (data) => api.post('/collaboration/conflicts', data),
  getEntityRelations: (params) => api.get('/collaboration/entity-relations', { params }),
  detectExpiry: (data) => api.post('/collaboration/expiry/detect', data),
  batchDetectExpiry: (data) => api.post('/collaboration/expiry/batch-detect', data),
  generateReminders: (data) => api.post('/collaboration/expiry/reminders', data),
  getExpiryDocTypes: () => api.get('/collaboration/expiry/doc-types'),
  createApprovalFlow: (data) => api.post('/collaboration/approval/flow/create', data),
  startApproval: (data) => api.post('/collaboration/approval/start', data),
  processApprovalAction: (data) => api.post('/collaboration/approval/action', data),
  getApprovalInstance: (instanceId) => api.get(`/collaboration/approval/instance/${instanceId}`),
  listApprovalInstances: (params) => api.get('/collaboration/approval/instances', { params }),
  getPendingApprovals: (params) => api.get('/collaboration/approval/pending', { params }),
  getApprovalFlows: () => api.get('/collaboration/approval/flows'),
  getApprovalFlow: (flowId) => api.get(`/collaboration/approval/flows/${flowId}`),
  cancelApproval: (data) => api.post('/collaboration/approval/cancel', data),
  checkApprovalTimeouts: () => api.post('/collaboration/approval/check-timeouts'),
}

export const platformApi = {
  // ---- API密钥管理 ----
  listApiKeys: (tenantId) => api.get('/platform/api-keys', { params: { tenant_id: tenantId } }),       // 获取租户的API密钥列表
  createApiKey: (data) => api.post('/platform/api-keys', data),                                         // 创建API密钥
  revokeApiKey: (keyId) => api.delete(`/platform/api-keys/${keyId}`),                                   // 吊销API密钥
  getApiEndpoints: () => api.get('/platform/api-endpoints'),                                            // 获取平台API端点列表
  getApiDocs: () => api.get('/platform/api-docs'),                                                      // 获取OpenAPI文档
  getApiStats: (tenantId) => api.get(`/platform/api-stats/${tenantId}`),                                // 获取租户API调用统计

  // ---- 插件市场 ----
  getMarketPlugins: (params) => api.get('/platform/plugins/market', { params }),                        // 获取市场插件列表（支持category/keyword筛选）
  submitPlugin: (data) => api.post('/platform/plugins', data),                                          // 提交新插件到市场
  reviewPlugin: (pluginId, data) => api.post(`/platform/plugins/${pluginId}/review`, data),             // 审核插件（通过/拒绝）
  publishPlugin: (pluginId) => api.post(`/platform/plugins/${pluginId}/publish`),                       // 发布插件到市场
  installPlugin: (data) => api.post('/platform/plugins/install', data),                                 // 为租户安装插件
  uninstallPlugin: (data) => api.post('/platform/plugins/uninstall', data),                             // 卸载租户已安装的插件
  ratePlugin: (pluginId, data) => api.post(`/platform/plugins/${pluginId}/rate`, data),                 // 为插件评分
  getTenantPlugins: (tenantId) => api.get(`/platform/plugins/tenant/${tenantId}`),                      // 获取租户已安装的插件列表

  // ---- 租户管理 ----
  listTenants: (params) => api.get('/platform/tenants', { params }),                                    // 获取租户列表
  createTenant: (data) => api.post('/platform/tenants', data),                                          // 创建租户
  getTenant: (tenantId) => api.get(`/platform/tenants/${tenantId}`),                                    // 获取租户详情
  updateTenant: (tenantId, data) => api.put(`/platform/tenants/${tenantId}`, data),                     // 更新租户信息
  suspendTenant: (tenantId) => api.post(`/platform/tenants/${tenantId}/suspend`),                       // 暂停租户
  resumeTenant: (tenantId) => api.post(`/platform/tenants/${tenantId}/resume`),                         // 恢复租户
  getTenantQuotas: (tenantId) => api.get(`/platform/tenants/${tenantId}/quotas`),                       // 获取租户配额详情
  generateBilling: (tenantId) => api.post(`/platform/tenants/${tenantId}/billing`),                     // 生成租户账单
  getBillingHistory: (tenantId, params) => api.get(`/platform/tenants/${tenantId}/billing-history`, { params }), // 获取账单历史
  getTierInfo: () => api.get('/platform/tiers'),                                                        // 获取租户层级定价信息

  // ---- 行业模块SDK ----
  listSdkModules: () => api.get('/platform/sdk/modules'),                                               // 获取已注册的行业模块列表
  getSdkModule: (name) => api.get(`/platform/sdk/modules/${name}`),                                     // 获取模块详情
  processWithSdkModule: (name, data) => api.post(`/platform/sdk/modules/${name}/process`, data),        // 使用模块处理数据
  healthCheckModules: () => api.get('/platform/sdk/modules/health'),                                    // 模块健康检查
}

export default api
