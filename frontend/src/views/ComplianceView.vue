<template>
  <div class="compliance-container">
    <div class="compliance-header">
      <div class="header-info">
        <h2>合规与安全</h2>
        <p class="header-desc">PII识别与脱敏、合规审计、权限管理</p>
      </div>
      <div class="compliance-toolbar">
        <el-radio-group v-model="activeTab" size="default" @change="onTabChange">
          <el-radio-button value="pii">PII识别与脱敏</el-radio-button>
          <el-radio-button value="audit">合规审计</el-radio-button>
          <el-radio-button value="permission">权限管理</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <div class="compliance-body">
      <div v-if="activeTab === 'pii'" class="tab-content">
        <div class="input-panel">
          <div class="panel-card">
            <div class="panel-title">
              <el-icon><Hide /></el-icon>
              <span>PII检测输入</span>
            </div>
            <el-form label-position="top">
              <el-form-item label="待检测文本">
                <el-input
                  v-model="piiForm.text"
                  type="textarea"
                  :rows="12"
                  placeholder="请输入待检测的文本内容，支持识别身份证/银行卡/手机号/邮箱等..."
                />
              </el-form-item>
              <el-row :gutter="16">
                <el-col :span="12">
                  <el-form-item label="检测模式">
                    <el-select v-model="piiForm.mode" style="width: 100%">
                      <el-option label="检测+脱敏" value="detect_and_mask" />
                      <el-option label="仅检测" value="detect_only" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item label="脱敏策略">
                    <el-select v-model="piiForm.maskStrategy" style="width: 100%" :disabled="piiForm.mode === 'detect_only'">
                      <el-option label="部分遮盖" value="partial" />
                      <el-option label="全部替换" value="full" />
                      <el-option label="哈希替换" value="hash" />
                    </el-select>
                  </el-form-item>
                </el-col>
              </el-row>
              <el-button type="primary" @click="detectPII" :loading="piiLoading" :disabled="!piiForm.text.trim()">
                开始检测
              </el-button>
            </el-form>
          </div>
        </div>

        <div v-if="piiResult" class="result-panel">
          <div class="pii-summary">
            <div class="summary-header">
              <h3>检测结果</h3>
              <el-tag :type="piiResult.pii_count > 0 ? 'danger' : 'success'" size="large" effect="dark">
                发现 {{ piiResult.pii_count }} 处敏感信息
              </el-tag>
            </div>
            <el-row :gutter="12" class="pii-type-stats">
              <el-col :span="4" v-for="(count, type) in piiResult.type_counts" :key="type">
                <div class="pii-type-card">
                  <div class="pii-type-value">{{ count }}</div>
                  <div class="pii-type-label">{{ piiTypeLabel(type) }}</div>
                </div>
              </el-col>
            </el-row>
          </div>

          <div v-if="piiResult.pii_count > 0" class="pii-list">
            <h3>敏感信息明细</h3>
            <el-table :data="piiResult.entities" stripe size="small" style="width: 100%">
              <el-table-column prop="type" label="类型" width="120">
                <template #default="{ row }">
                  <el-tag size="small" :type="piiTagType(row.type)">{{ piiTypeLabel(row.type) }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="text" label="原文" width="180" />
              <el-table-column prop="masked" label="脱敏后" width="180">
                <template #default="{ row }">
                  <span class="masked-text">{{ row.masked || row.text }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="start" label="位置" width="100">
                <template #default="{ row }">{{ row.start }}-{{ row.end }}</template>
              </el-table-column>
              <el-table-column prop="confidence" label="置信度" width="100">
                <template #default="{ row }">{{ (row.confidence * 100).toFixed(1) }}%</template>
              </el-table-column>
            </el-table>
          </div>

          <div v-if="piiResult.masked_text" class="masked-output">
            <h3>脱敏后文本</h3>
            <div class="masked-content">{{ piiResult.masked_text }}</div>
            <el-button size="small" @click="copyMaskedText" style="margin-top: 8px">复制脱敏文本</el-button>
          </div>
        </div>
      </div>

      <div v-if="activeTab === 'audit'" class="tab-content">
        <div class="input-panel">
          <div class="panel-card">
            <div class="panel-title">
              <el-icon><DocumentChecked /></el-icon>
              <span>合规审计输入</span>
            </div>
            <el-form label-position="top">
              <el-form-item label="文档文本">
                <el-input
                  v-model="auditForm.text"
                  type="textarea"
                  :rows="12"
                  placeholder="请输入待审计的文档文本内容..."
                />
              </el-form-item>
              <el-row :gutter="16">
                <el-col :span="12">
                  <el-form-item label="合规框架">
                    <el-select v-model="auditForm.framework" placeholder="全部框架" clearable style="width: 100%">
                      <el-option v-for="(label, key) in auditFrameworks" :key="key" :label="label" :value="key" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item label="文档类型">
                    <el-select v-model="auditForm.docType" placeholder="自动识别" clearable style="width: 100%">
                      <el-option v-for="(label, key) in auditDocTypes" :key="key" :label="label" :value="key" />
                    </el-select>
                  </el-form-item>
                </el-col>
              </el-row>
              <el-button type="primary" @click="runAudit" :loading="auditLoading" :disabled="!auditForm.text.trim()">
                开始审计
              </el-button>
            </el-form>
          </div>
        </div>

        <div v-if="auditResult" class="result-panel">
          <div class="audit-summary">
            <div class="summary-header">
              <h3>审计摘要</h3>
              <el-tag :type="complianceTagType(auditResult.summary.compliance_level)" size="large" effect="dark">
                {{ auditResult.summary.compliance_label }}
              </el-tag>
            </div>
            <el-row :gutter="12" class="summary-stats">
              <el-col :span="6">
                <div class="stat-card danger">
                  <div class="stat-value">{{ auditResult.summary.violation_count }}</div>
                  <div class="stat-label">违规项</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card warning">
                  <div class="stat-value">{{ auditResult.summary.warning_count }}</div>
                  <div class="stat-label">警告项</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card success">
                  <div class="stat-value">{{ auditResult.summary.passed_count }}</div>
                  <div class="stat-label">通过项</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card info">
                  <div class="stat-value">{{ (auditResult.summary.coverage_rate * 100).toFixed(1) }}%</div>
                  <div class="stat-label">覆盖率</div>
                </div>
              </el-col>
            </el-row>
          </div>

          <div v-if="auditResult.violations.length > 0" class="violation-list">
            <h3>违规项清单</h3>
            <div v-for="(v, index) in auditResult.violations" :key="index" class="violation-item">
              <div class="violation-header">
                <el-tag type="danger" size="small" effect="dark">违规</el-tag>
                <span class="violation-name">{{ v.rule_name }}</span>
                <el-tag v-if="v.framework" size="small" type="info">{{ v.framework }}</el-tag>
              </div>
              <div class="violation-detail">
                <p v-if="v.description"><strong>问题描述:</strong> {{ v.description }}</p>
                <p v-if="v.evidence"><strong>证据:</strong> {{ v.evidence }}</p>
                <p v-if="v.remediation"><strong>整改建议:</strong> {{ v.remediation }}</p>
              </div>
            </div>
          </div>

          <div v-if="auditResult.warnings.length > 0" class="warning-list">
            <h3>警告项</h3>
            <div v-for="(w, index) in auditResult.warnings" :key="index" class="warning-item">
              <el-icon color="var(--el-color-warning)"><WarningFilled /></el-icon>
              <span class="warning-name">{{ w.rule_name }}</span>
              <span class="warning-desc">{{ w.description }}</span>
            </div>
          </div>
        </div>
      </div>

      <div v-if="activeTab === 'permission'" class="tab-content permission-content">
        <div class="permission-panel">
          <div class="panel-card">
            <div class="panel-title">
              <el-icon><Lock /></el-icon>
              <span>文档权限管理</span>
            </div>
            <div class="permission-toolbar">
              <el-input v-model="permissionSearch" placeholder="搜索文档..." clearable style="width: 240px">
                <template #prefix><el-icon><Search /></el-icon></template>
              </el-input>
              <el-select v-model="permissionFilter" placeholder="权限筛选" clearable style="width: 160px">
                <el-option label="公开" value="public" />
                <el-option label="内部" value="internal" />
                <el-option label="机密" value="confidential" />
                <el-option label="绝密" value="secret" />
              </el-select>
            </div>
            <el-table :data="filteredPermissions" stripe size="small" style="width: 100%">
              <el-table-column prop="doc_name" label="文档名称" min-width="200" />
              <el-table-column prop="classification" label="密级" width="100">
                <template #default="{ row }">
                  <el-tag :type="classificationTagType(row.classification)" size="small">{{ classificationLabel(row.classification) }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="owner" label="负责人" width="100" />
              <el-table-column prop="access_groups" label="访问组" width="200">
                <template #default="{ row }">
                  <el-tag v-for="g in (row.access_groups || []).slice(0, 3)" :key="g" size="small" type="info" style="margin-right: 4px">{{ g }}</el-tag>
                  <el-tag v-if="(row.access_groups || []).length > 3" size="small" type="info">+{{ row.access_groups.length - 3 }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="updated_at" label="更新时间" width="160" />
              <el-table-column label="操作" width="120" fixed="right">
                <template #default="{ row }">
                  <el-button text size="small" @click="editPermission(row)">编辑</el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </div>

        <el-dialog v-model="permissionDialogVisible" title="编辑文档权限" width="500px">
          <el-form label-position="top" v-if="editingPermission">
            <el-form-item label="文档名称">
              <el-input :model-value="editingPermission.doc_name" disabled />
            </el-form-item>
            <el-form-item label="密级">
              <el-select v-model="editingPermission.classification" style="width: 100%">
                <el-option label="公开" value="public" />
                <el-option label="内部" value="internal" />
                <el-option label="机密" value="confidential" />
                <el-option label="绝密" value="secret" />
              </el-select>
            </el-form-item>
            <el-form-item label="访问组">
              <el-select v-model="editingPermission.access_groups" multiple style="width: 100%" placeholder="选择可访问的组">
                <el-option v-for="g in availableGroups" :key="g" :label="g" :value="g" />
              </el-select>
            </el-form-item>
          </el-form>
          <template #footer>
            <el-button @click="permissionDialogVisible = false">取消</el-button>
            <el-button type="primary" @click="savePermission">保存</el-button>
          </template>
        </el-dialog>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { Hide, DocumentChecked, Lock, Search, WarningFilled } from '@element-plus/icons-vue'
import api from '../api'

const activeTab = ref('pii')

const piiForm = reactive({ text: '', mode: 'detect_and_mask', maskStrategy: 'partial' })
const piiLoading = ref(false)
const piiResult = ref(null)

const auditForm = reactive({ text: '', framework: null, docType: null })
const auditLoading = ref(false)
const auditResult = ref(null)
const auditFrameworks = ref({})
const auditDocTypes = ref({})

const permissionSearch = ref('')
const permissionFilter = ref(null)
const permissions = ref([])
const permissionDialogVisible = ref(false)
const editingPermission = ref(null)
const availableGroups = ref(['研发组', '产品组', '运营组', '法务组', '财务组', '管理层'])

onMounted(() => {
  loadMetadata()
  loadPermissions()
})

async function loadMetadata() {
  try {
    const [fwRes, dtRes] = await Promise.all([
      api.get('/compliance/audit/frameworks'),
      api.get('/compliance/audit/doc-types'),
    ])
    if (fwRes.code === 200) auditFrameworks.value = fwRes.data
    if (dtRes.code === 200) auditDocTypes.value = dtRes.data
  } catch (e) {
    console.error('Failed to load metadata:', e)
  }
}

async function loadPermissions() {
  try {
    const res = await api.get('/compliance/permissions')
    if (res.code === 200) {
      permissions.value = res.data.items || []
    }
  } catch (e) {
    console.error('Failed to load permissions:', e)
  }
}

const filteredPermissions = computed(() => {
  let list = permissions.value
  if (permissionSearch.value) {
    const q = permissionSearch.value.toLowerCase()
    list = list.filter(p => p.doc_name.toLowerCase().includes(q))
  }
  if (permissionFilter.value) {
    list = list.filter(p => p.classification === permissionFilter.value)
  }
  return list
})

function onTabChange() {}

async function detectPII() {
  piiLoading.value = true
  piiResult.value = null
  try {
    const res = await api.post('/compliance/pii/detect', {
      text: piiForm.text,
      mode: piiForm.mode,
      mask_strategy: piiForm.maskStrategy,
    })
    if (res.code === 200) {
      piiResult.value = res.data
      ElMessage.success('PII检测完成')
    } else {
      ElMessage.error(res.message || '检测失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '检测请求失败')
  } finally {
    piiLoading.value = false
  }
}

async function runAudit() {
  auditLoading.value = true
  auditResult.value = null
  try {
    const res = await api.post('/compliance/audit/check', {
      text: auditForm.text,
      framework: auditForm.framework || undefined,
      doc_type: auditForm.docType || undefined,
    })
    if (res.code === 200) {
      auditResult.value = res.data
      ElMessage.success('合规审计完成')
    } else {
      ElMessage.error(res.message || '审计失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '审计请求失败')
  } finally {
    auditLoading.value = false
  }
}

function editPermission(row) {
  editingPermission.value = { ...row, access_groups: [...(row.access_groups || [])] }
  permissionDialogVisible.value = true
}

async function savePermission() {
  if (!editingPermission.value) return
  try {
    const res = await api.put(`/compliance/permissions/${editingPermission.value.id}`, {
      classification: editingPermission.value.classification,
      access_groups: editingPermission.value.access_groups,
    })
    if (res.code === 200) {
      ElMessage.success('权限更新成功')
      permissionDialogVisible.value = false
      loadPermissions()
    } else {
      ElMessage.error(res.message || '更新失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '更新请求失败')
  }
}

function copyMaskedText() {
  if (piiResult.value?.masked_text) {
    navigator.clipboard.writeText(piiResult.value.masked_text).then(() => {
      ElMessage.success('已复制到剪贴板')
    }).catch(() => {
      ElMessage.error('复制失败')
    })
  }
}

function piiTypeLabel(type) {
  const map = {
    id_card: '身份证', phone: '手机号', email: '邮箱', bank_card: '银行卡',
    name: '姓名', address: '地址', passport: '护照', plate: '车牌号',
  }
  return map[type] || type
}

function piiTagType(type) {
  const map = {
    id_card: 'danger', bank_card: 'danger', phone: 'warning',
    email: 'warning', name: '', address: 'info', passport: 'danger', plate: 'info',
  }
  return map[type] || 'info'
}

function complianceTagType(level) {
  const map = { compliant: 'success', mostly_compliant: '', partially_compliant: 'warning', non_compliant: 'danger' }
  return map[level] || 'info'
}

function classificationTagType(cls) {
  const map = { public: 'success', internal: '', confidential: 'warning', secret: 'danger' }
  return map[cls] || 'info'
}

function classificationLabel(cls) {
  const map = { public: '公开', internal: '内部', confidential: '机密', secret: '绝密' }
  return map[cls] || cls
}
</script>

<style scoped>
.compliance-container {
  padding: 20px;
  height: 100%;
  display: flex;
  flex-direction: column;
}

.compliance-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 20px;
}

.header-info h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.header-desc {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.compliance-body {
  flex: 1;
  overflow-y: auto;
}

.tab-content {
  display: flex;
  gap: 20px;
}

.input-panel {
  width: 42%;
  min-width: 380px;
  flex-shrink: 0;
}

.panel-card {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
  padding: 20px;
}

.panel-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  font-weight: 600;
  color: var(--el-text-color-primary);
  margin-bottom: 16px;
}

.panel-title .el-icon {
  color: var(--el-color-primary);
}

.result-panel {
  flex: 1;
  min-width: 0;
}

.pii-summary,
.audit-summary {
  background: var(--el-fill-color-light);
  border-radius: 10px;
  padding: 16px;
  margin-bottom: 16px;
}

.summary-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}

.summary-header h3,
.pii-list h3,
.masked-output h3,
.violation-list h3,
.warning-list h3 {
  margin: 0 0 12px 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.summary-stats {
  margin-bottom: 12px;
}

.stat-card {
  text-align: center;
  padding: 12px;
  border-radius: 8px;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
}

.stat-card .stat-value {
  font-size: 24px;
  font-weight: bold;
}

.stat-card .stat-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-top: 4px;
}

.stat-card.danger .stat-value { color: var(--el-color-danger); }
.stat-card.warning .stat-value { color: var(--el-color-warning); }
.stat-card.success .stat-value { color: var(--el-color-success); }
.stat-card.info .stat-value { color: var(--el-text-color-secondary); }

.pii-type-stats {
  margin-top: 8px;
}

.pii-type-card {
  text-align: center;
  padding: 8px;
  border-radius: 6px;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
}

.pii-type-value {
  font-size: 18px;
  font-weight: bold;
  color: var(--el-color-danger);
}

.pii-type-label {
  font-size: 11px;
  color: var(--el-text-color-secondary);
  margin-top: 2px;
}

.masked-text {
  color: var(--el-color-primary);
  font-family: monospace;
}

.masked-output {
  margin-top: 16px;
}

.masked-content {
  background: var(--el-fill-color-lighter);
  padding: 12px;
  border-radius: 8px;
  font-size: 13px;
  color: var(--el-text-color-regular);
  line-height: 1.8;
  white-space: pre-wrap;
  word-break: break-all;
}

.violation-item {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-left: 3px solid var(--el-color-danger);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 8px;
}

.violation-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.violation-name {
  font-weight: 500;
  color: var(--el-text-color-primary);
}

.violation-detail p {
  margin: 4px 0;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.warning-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: var(--el-color-warning-light-9);
  border-radius: 6px;
  margin-bottom: 6px;
  font-size: 13px;
}

.warning-name {
  font-weight: 500;
  color: var(--el-text-color-primary);
}

.warning-desc {
  color: var(--el-text-color-secondary);
}

.permission-content {
  display: block;
}

.permission-panel {
  width: 100%;
}

.permission-toolbar {
  display: flex;
  gap: 12px;
  margin-bottom: 16px;
}
</style>
