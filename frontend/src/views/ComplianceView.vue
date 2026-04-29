<template>
  <div class="compliance-container">
    <div class="compliance-header">
      <h2>合规与安全</h2>
      <div class="compliance-toolbar">
        <el-radio-group v-model="activeTab" size="default" @change="onTabChange">
          <el-radio-button label="pii">PII识别与脱敏</el-radio-button>
          <el-radio-button label="audit">合规审计</el-radio-button>
          <el-radio-button label="permission">权限管理</el-radio-button>
          <el-radio-button label="report">安全审计报告</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <div class="compliance-body">
      <!-- PII识别与脱敏 -->
      <div v-if="activeTab === 'pii'" class="tab-content">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-card shadow="never" class="input-card">
              <template #header>
                <div class="card-header">
                  <span>输入文本</span>
                  <el-tag type="info" size="small">支持识别身份证/银行卡/手机号/邮箱等</el-tag>
                </div>
              </template>
              <el-input
                v-model="piiForm.text"
                type="textarea"
                :rows="10"
                placeholder="请输入待检测的文本内容..."
              />
              <div class="form-actions">
                <el-select v-model="piiForm.scenario" placeholder="脱敏场景" style="width: 160px; margin-right: 12px">
                  <el-option label="展示(display)" value="display" />
                  <el-option label="存储(storage)" value="storage" />
                  <el-option label="分析(analysis)" value="analysis" />
                  <el-option label="严格(strict)" value="strict" />
                </el-select>
                <el-button type="primary" @click="detectPii" :loading="piiLoading" :disabled="!piiForm.text.trim()">
                  识别PII
                </el-button>
                <el-button @click="maskPii" :loading="maskLoading" :disabled="!piiForm.text.trim() || !piiResult">
                  脱敏处理
                </el-button>
              </div>
            </el-card>
          </el-col>

          <el-col :span="12">
            <el-card v-if="piiResult" shadow="never" class="result-card">
              <template #header>
                <div class="card-header">
                  <span>PII识别结果</span>
                  <el-tag :type="piiRiskTagType(piiResult.summary.overall_risk_level)" size="small">
                    {{ piiResult.summary.overall_risk_label }}
                  </el-tag>
                </div>
              </template>
              <div class="pii-summary">
                <el-row :gutter="8">
                  <el-col :span="6">
                    <div class="stat-item">
                      <div class="stat-value">{{ piiResult.summary.total_count }}</div>
                      <div class="stat-label">PII总数</div>
                    </div>
                  </el-col>
                  <el-col :span="6">
                    <div class="stat-item danger">
                      <div class="stat-value">{{ piiResult.summary.risk_counts.high || 0 }}</div>
                      <div class="stat-label">高风险</div>
                    </div>
                  </el-col>
                  <el-col :span="6">
                    <div class="stat-item warning">
                      <div class="stat-value">{{ piiResult.summary.risk_counts.medium || 0 }}</div>
                      <div class="stat-label">中风险</div>
                    </div>
                  </el-col>
                  <el-col :span="6">
                    <div class="stat-item success">
                      <div class="stat-value">{{ piiResult.summary.risk_counts.low || 0 }}</div>
                      <div class="stat-label">低风险</div>
                    </div>
                  </el-col>
                </el-row>
              </div>
              <el-table :data="piiResult.pii_items" stripe size="small" max-height="300">
                <el-table-column prop="pii_label" label="类型" width="90" />
                <el-table-column prop="value" label="内容" min-width="150">
                  <template #default="{ row }">
                    <span class="pii-value">{{ maskDisplay(row) }}</span>
                  </template>
                </el-table-column>
                <el-table-column prop="confidence" label="置信度" width="80">
                  <template #default="{ row }">
                    {{ (row.confidence * 100).toFixed(0) }}%
                  </template>
                </el-table-column>
                <el-table-column prop="risk_level" label="风险" width="70">
                  <template #default="{ row }">
                    <el-tag :type="riskTagType(row.risk_level)" size="small">{{ riskLabel(row.risk_level) }}</el-tag>
                  </template>
                </el-table-column>
              </el-table>
            </el-card>

            <el-card v-if="maskResult" shadow="never" class="result-card" style="margin-top: 12px">
              <template #header>
                <div class="card-header">
                  <span>脱敏结果</span>
                  <el-tag type="success" size="small">已脱敏 {{ maskResult.summary.total_masked }} 项</el-tag>
                </div>
              </template>
              <div class="masked-text">{{ maskResult.masked_text }}</div>
              <el-table v-if="maskResult.mask_items.length > 0" :data="maskResult.mask_items" stripe size="small" max-height="200">
                <el-table-column prop="pii_label" label="类型" width="90" />
                <el-table-column prop="strategy" label="策略" width="80">
                  <template #default="{ row }">
                    {{ strategyLabel(row.strategy) }}
                  </template>
                </el-table-column>
                <el-table-column label="脱敏前/后" min-width="200">
                  <template #default="{ row }">
                    <span class="pii-value">{{ row.original_value }}</span>
                    <span class="arrow"> -> </span>
                    <span class="masked-value">{{ row.masked_value }}</span>
                  </template>
                </el-table-column>
              </el-table>
            </el-card>

            <el-empty v-if="!piiResult && !maskResult" description="输入文本后点击识别PII" />
          </el-col>
        </el-row>
      </div>

      <!-- 合规审计 -->
      <div v-if="activeTab === 'audit'" class="tab-content">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-card shadow="never" class="input-card">
              <template #header>
                <div class="card-header">
                  <span>合规审计</span>
                </div>
              </template>
              <el-form label-position="top">
                <el-form-item label="文档内容">
                  <el-input
                    v-model="auditForm.text"
                    type="textarea"
                    :rows="8"
                    placeholder="请输入待审计的文档内容..."
                  />
                </el-form-item>
                <el-row :gutter="12">
                  <el-col :span="8">
                    <el-form-item label="行业">
                      <el-select v-model="auditForm.industry" style="width: 100%">
                        <el-option label="通用" value="general" />
                        <el-option label="金融" value="finance" />
                        <el-option label="法律" value="legal" />
                      </el-select>
                    </el-form-item>
                  </el-col>
                  <el-col :span="8">
                    <el-form-item label="文档类型">
                      <el-select v-model="auditForm.documentType" placeholder="可选" clearable style="width: 100%">
                        <el-option label="合同" value="contract" />
                        <el-option label="财务报告" value="financial_report" />
                        <el-option label="劳动合同" value="employment" />
                      </el-select>
                    </el-form-item>
                  </el-col>
                  <el-col :span="8">
                    <el-form-item label="操作">
                      <el-button type="primary" @click="auditDocument" :loading="auditLoading" :disabled="!auditForm.text.trim()" style="width: 100%">
                        开始审计
                      </el-button>
                    </el-form-item>
                  </el-col>
                </el-row>
              </el-form>
            </el-card>
          </el-col>

          <el-col :span="12">
            <el-card v-if="auditResult" shadow="never" class="result-card">
              <template #header>
                <div class="card-header">
                  <span>审计结果</span>
                  <el-tag :type="scoreTagType(auditResult.compliance_score)" size="large">
                    {{ auditResult.compliance_level }} ({{ auditResult.compliance_score }}分)
                  </el-tag>
                </div>
              </template>
              <div class="audit-score-ring">
                <el-progress type="circle" :percentage="auditResult.compliance_score" :width="100" :color="scoreColor(auditResult.compliance_score)">
                  <template #default>
                    <span class="score-text">{{ auditResult.compliance_score }}</span>
                  </template>
                </el-progress>
              </div>
              <div class="audit-summary-row">
                <div class="summary-item">
                  <span class="label">问题总数</span>
                  <span class="value">{{ auditResult.total_issues }}</span>
                </div>
                <div class="summary-item danger">
                  <span class="label">高风险</span>
                  <span class="value">{{ auditResult.issue_summary.severity_counts?.high || 0 }}</span>
                </div>
                <div class="summary-item warning">
                  <span class="label">中风险</span>
                  <span class="value">{{ auditResult.issue_summary.severity_counts?.medium || 0 }}</span>
                </div>
                <div class="summary-item success">
                  <span class="label">低风险</span>
                  <span class="value">{{ auditResult.issue_summary.severity_counts?.low || 0 }}</span>
                </div>
              </div>

              <el-divider content-position="left">合规建议</el-divider>
              <div class="recommendations">
                <div v-for="(rec, idx) in auditResult.recommendations" :key="idx" class="recommendation-item">
                  <el-tag :type="priorityTagType(rec.priority)" size="small">{{ rec.priority }}</el-tag>
                  <span class="rec-title">{{ rec.title }}</span>
                  <p class="rec-desc">{{ rec.description }}</p>
                </div>
              </div>
            </el-card>

            <el-empty v-if="!auditResult" description="输入文档内容后点击开始审计" />
          </el-col>
        </el-row>

        <el-card v-if="ruleCount" shadow="never" style="margin-top: 16px">
          <template #header>
            <div class="card-header">
              <span>合规规则库统计</span>
            </div>
          </template>
          <el-row :gutter="16">
            <el-col :span="6">
              <div class="rule-stat">
                <div class="rule-stat-value">{{ ruleCount.total }}</div>
                <div class="rule-stat-label">总规则数</div>
              </div>
            </el-col>
            <el-col :span="6">
              <div class="rule-stat finance">
                <div class="rule-stat-value">{{ ruleCount.finance }}</div>
                <div class="rule-stat-label">金融行业</div>
              </div>
            </el-col>
            <el-col :span="6">
              <div class="rule-stat legal">
                <div class="rule-stat-value">{{ ruleCount.legal }}</div>
                <div class="rule-stat-label">法律行业</div>
              </div>
            </el-col>
            <el-col :span="6">
              <div class="rule-stat general">
                <div class="rule-stat-value">{{ ruleCount.general }}</div>
                <div class="rule-stat-label">通用规则</div>
              </div>
            </el-col>
          </el-row>
        </el-card>
      </div>

      <!-- 权限管理 -->
      <div v-if="activeTab === 'permission'" class="tab-content">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-card shadow="never">
              <template #header>
                <div class="card-header">
                  <span>权限授予</span>
                </div>
              </template>
              <el-form label-position="top">
                <el-form-item label="文档ID">
                  <el-input v-model="permForm.documentId" placeholder="输入文档ID" />
                </el-form-item>
                <el-form-item label="用户ID">
                  <el-input v-model="permForm.userId" placeholder="输入被授权用户ID" />
                </el-form-item>
                <el-row :gutter="12">
                  <el-col :span="8">
                    <el-form-item label="权限级别">
                      <el-select v-model="permForm.permission" style="width: 100%">
                        <el-option label="禁止(deny)" value="deny" />
                        <el-option label="只读(read)" value="read" />
                        <el-option label="评论(comment)" value="comment" />
                        <el-option label="编辑(edit)" value="edit" />
                        <el-option label="管理(admin)" value="admin" />
                      </el-select>
                    </el-form-item>
                  </el-col>
                  <el-col :span="8">
                    <el-form-item label="权限范围">
                      <el-select v-model="permForm.scope" style="width: 100%">
                        <el-option label="文档级" value="document" />
                        <el-option label="内容级" value="content" />
                      </el-select>
                    </el-form-item>
                  </el-col>
                  <el-col :span="8">
                    <el-form-item label="临时授权(小时)">
                      <el-input-number v-model="permForm.durationHours" :min="0" :max="8760" placeholder="0为永久" style="width: 100%" />
                    </el-form-item>
                  </el-col>
                </el-row>
                <el-form-item v-if="permForm.scope === 'content'" label="内容选择器">
                  <el-input v-model="permForm.contentSelector" placeholder="如: section-1, page-3" />
                </el-form-item>
                <el-form-item label="授权原因">
                  <el-input v-model="permForm.reason" placeholder="可选" />
                </el-form-item>
                <el-button type="primary" @click="grantPermission" :loading="permLoading" :disabled="!permForm.documentId || !permForm.userId">
                  授予权限
                </el-button>
              </el-form>
            </el-card>
          </el-col>

          <el-col :span="12">
            <el-card shadow="never">
              <template #header>
                <div class="card-header">
                  <span>权限变更日志</span>
                  <el-button type="primary" size="small" @click="loadPermLogs" :loading="logLoading">刷新</el-button>
                </div>
              </template>
              <el-table :data="permLogs" stripe size="small" max-height="500">
                <el-table-column prop="change_type" label="类型" width="70">
                  <template #default="{ row }">
                    <el-tag :type="changeTypeTag(row.change_type)" size="small">{{ changeTypeLabel(row.change_type) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="document_id" label="文档ID" width="120" show-overflow-tooltip />
                <el-table-column prop="target_user_id" label="用户ID" width="120" show-overflow-tooltip />
                <el-table-column label="权限变更" min-width="140">
                  <template #default="{ row }">
                    <span v-if="row.old_permission">{{ row.old_permission }}</span>
                    <span v-if="row.old_permission" class="arrow"> -> </span>
                    <span>{{ row.new_permission }}</span>
                  </template>
                </el-table-column>
                <el-table-column prop="scope" label="范围" width="70" />
                <el-table-column prop="created_at" label="时间" width="160">
                  <template #default="{ row }">
                    {{ formatTime(row.created_at) }}
                  </template>
                </el-table-column>
              </el-table>
            </el-card>
          </el-col>
        </el-row>
      </div>

      <!-- 安全审计报告 -->
      <div v-if="activeTab === 'report'" class="tab-content">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-card shadow="never">
              <template #header>
                <div class="card-header">
                  <span>等保2.0合规审计报告</span>
                </div>
              </template>
              <el-form label-position="top">
                <el-form-item label="组织名称">
                  <el-input v-model="reportForm.organizationName" placeholder="输入被评估组织名称" />
                </el-form-item>
                <el-form-item label="系统名称">
                  <el-input v-model="reportForm.systemName" placeholder="输入被评估系统名称" />
                </el-form-item>
                <el-row :gutter="12">
                  <el-col :span="8">
                    <el-form-item label="等保级别">
                      <el-select v-model="reportForm.protectionLevel" style="width: 100%">
                        <el-option label="等保二级" :value="2" />
                        <el-option label="等保三级" :value="3" />
                      </el-select>
                    </el-form-item>
                  </el-col>
                  <el-col :span="8">
                    <el-form-item label="评估人员">
                      <el-input v-model="reportForm.assessor" placeholder="可选" />
                    </el-form-item>
                  </el-col>
                  <el-col :span="8">
                    <el-form-item label="操作">
                      <el-button type="primary" @click="generateReport" :loading="reportLoading" :disabled="!reportForm.organizationName || !reportForm.systemName" style="width: 100%">
                        生成报告
                      </el-button>
                    </el-form-item>
                  </el-col>
                </el-row>
              </el-form>
            </el-card>
          </el-col>

          <el-col :span="12">
            <el-card v-if="reportResult" shadow="never" class="result-card">
              <template #header>
                <div class="card-header">
                  <span>{{ reportResult.report_title }}</span>
                  <el-tag :type="scoreTagType(reportResult.overall_score)" size="large">
                    {{ reportResult.compliance_rating }} ({{ reportResult.overall_score }}分)
                  </el-tag>
                </div>
              </template>
              <div class="report-meta">
                <span>报告编号: {{ reportResult.report_id }}</span>
                <span>评估日期: {{ reportResult.assessment_info.assessment_date }}</span>
                <span>等保级别: {{ reportResult.assessment_info.protection_level_name }}</span>
              </div>

              <el-divider content-position="left">各类别评分</el-divider>
              <div class="category-scores">
                <div v-for="cat in reportResult.categories" :key="cat.category_key" class="category-score-item">
                  <div class="cat-name">{{ cat.category_name }}</div>
                  <el-progress :percentage="cat.score" :color="scoreColor(cat.score)" :stroke-width="12" style="flex: 1" />
                  <span class="cat-score">{{ cat.score }}</span>
                </div>
              </div>

              <el-divider content-position="left">整改建议</el-divider>
              <div class="recommendations">
                <div v-for="(rec, idx) in reportResult.recommendations" :key="idx" class="recommendation-item">
                  <el-tag :type="priorityTagType(rec.priority)" size="small">{{ rec.priority }}</el-tag>
                  <span class="rec-title">{{ rec.title }}</span>
                  <p class="rec-desc">{{ rec.description }}</p>
                </div>
              </div>
            </el-card>

            <el-empty v-if="!reportResult" description="填写信息后点击生成报告" />
          </el-col>
        </el-row>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { complianceApi } from '../api'

const activeTab = ref('pii')

const piiForm = ref({ text: '', scenario: 'display' })
const piiResult = ref(null)
const maskResult = ref(null)
const piiLoading = ref(false)
const maskLoading = ref(false)

const auditForm = ref({ text: '', industry: 'general', documentType: '' })
const auditResult = ref(null)
const auditLoading = ref(false)
const ruleCount = ref(null)

const permForm = ref({
  documentId: '', userId: '', permission: 'read',
  scope: 'document', contentSelector: '', durationHours: 0, reason: '',
})
const permLoading = ref(false)
const permLogs = ref([])
const logLoading = ref(false)

const reportForm = ref({ organizationName: '', systemName: '', protectionLevel: 2, assessor: '' })
const reportResult = ref(null)
const reportLoading = ref(false)

onMounted(() => {
  loadRuleCount()
})

function onTabChange() {
  if (activeTab.value === 'audit' && !ruleCount.value) {
    loadRuleCount()
  }
  if (activeTab.value === 'permission') {
    loadPermLogs()
  }
}

async function detectPii() {
  if (!piiForm.value.text.trim()) return
  piiLoading.value = true
  maskResult.value = null
  try {
    const res = await complianceApi.detectPii({ text: piiForm.value.text })
    if (res.code === 200) {
      piiResult.value = res.data
      ElMessage.success(`识别到 ${res.data.summary.total_count} 处PII信息`)
    }
  } catch (e) {
    ElMessage.error('PII识别失败: ' + e.message)
  } finally {
    piiLoading.value = false
  }
}

async function maskPii() {
  if (!piiForm.value.text.trim()) return
  maskLoading.value = true
  try {
    const res = await complianceApi.maskPii({
      text: piiForm.value.text,
      scenario: piiForm.value.scenario,
    })
    if (res.code === 200) {
      maskResult.value = res.data
      ElMessage.success(`脱敏完成，共处理 ${res.data.summary.total_masked} 项`)
    }
  } catch (e) {
    ElMessage.error('脱敏处理失败: ' + e.message)
  } finally {
    maskLoading.value = false
  }
}

async function auditDocument() {
  if (!auditForm.value.text.trim()) return
  auditLoading.value = true
  try {
    const res = await complianceApi.auditDocument({
      text: auditForm.value.text,
      industry: auditForm.value.industry,
      document_type: auditForm.value.documentType || undefined,
    })
    if (res.code === 200) {
      auditResult.value = res.data
      ElMessage.success(`审计完成，合规评分 ${res.data.compliance_score} 分`)
    }
  } catch (e) {
    ElMessage.error('合规审计失败: ' + e.message)
  } finally {
    auditLoading.value = false
  }
}

async function loadRuleCount() {
  try {
    const res = await complianceApi.getRuleCount()
    if (res.code === 200) {
      ruleCount.value = res.data
    }
  } catch (e) {
    // 静默失败
  }
}

async function grantPermission() {
  if (!permForm.value.documentId || !permForm.value.userId) return
  permLoading.value = true
  try {
    const data = {
      document_id: permForm.value.documentId,
      user_id: permForm.value.userId,
      permission: permForm.value.permission,
      scope: permForm.value.scope,
      reason: permForm.value.reason || undefined,
    }
    if (permForm.value.scope === 'content' && permForm.value.contentSelector) {
      data.content_selector = permForm.value.contentSelector
    }
    if (permForm.value.durationHours > 0) {
      data.duration_hours = permForm.value.durationHours
    }
    const res = await complianceApi.grantPermission(data)
    if (res.code === 200) {
      ElMessage.success('权限授予成功')
      loadPermLogs()
    }
  } catch (e) {
    ElMessage.error('权限授予失败: ' + e.message)
  } finally {
    permLoading.value = false
  }
}

async function loadPermLogs() {
  logLoading.value = true
  try {
    const res = await complianceApi.getPermissionLogs({ page: 1, per_page: 20 })
    if (res.code === 200) {
      permLogs.value = res.data.logs || []
    }
  } catch (e) {
    // 静默失败
  } finally {
    logLoading.value = false
  }
}

async function generateReport() {
  if (!reportForm.value.organizationName || !reportForm.value.systemName) return
  reportLoading.value = true
  try {
    const res = await complianceApi.generateDjcp2Report({
      organization_name: reportForm.value.organizationName,
      system_name: reportForm.value.systemName,
      protection_level: reportForm.value.protectionLevel,
      assessor: reportForm.value.assessor || undefined,
    })
    if (res.code === 200) {
      reportResult.value = res.data
      ElMessage.success('等保2.0审计报告生成成功')
    }
  } catch (e) {
    ElMessage.error('报告生成失败: ' + e.message)
  } finally {
    reportLoading.value = false
  }
}

function maskDisplay(row) {
  const v = row.value
  if (row.pii_type === 'id_card' || row.pii_type === 'bank_card' || row.pii_type === 'phone') {
    return v.length > 7 ? v.substring(0, 3) + '****' + v.substring(v.length - 4) : v
  }
  if (row.pii_type === 'email' && v.includes('@')) {
    const [local, domain] = v.split('@')
    return local.charAt(0) + '***@' + domain
  }
  if (row.pii_type === 'name') {
    return v.charAt(0) + '**'
  }
  return v.substring(0, 2) + '***'
}

function riskTagType(level) {
  return { high: 'danger', medium: 'warning', low: 'success' }[level] || 'info'
}

function riskLabel(level) {
  return { high: '高', medium: '中', low: '低' }[level] || level
}

function piiRiskTagType(level) {
  return { high: 'danger', medium: 'warning', low: 'success' }[level] || 'info'
}

function scoreTagType(score) {
  if (score >= 90) return 'success'
  if (score >= 80) return ''
  if (score >= 60) return 'warning'
  return 'danger'
}

function scoreColor(score) {
  if (score >= 90) return '#67c23a'
  if (score >= 80) return '#409eff'
  if (score >= 60) return '#e6a23c'
  return '#f56c6c'
}

function strategyLabel(strategy) {
  return { mask: '掩码', replace: '替换', delete: '删除', generalize: '泛化' }[strategy] || strategy
}

function priorityTagType(priority) {
  return { high: 'danger', medium: 'warning', low: 'success', info: 'info' }[priority] || 'info'
}

function changeTypeTag(type) {
  return { grant: 'success', revoke: 'danger', modify: 'warning', expire: 'info' }[type] || 'info'
}

function changeTypeLabel(type) {
  return { grant: '授予', revoke: '撤销', modify: '修改', expire: '过期' }[type] || type
}

function formatTime(isoStr) {
  if (!isoStr) return ''
  try {
    return new Date(isoStr).toLocaleString('zh-CN')
  } catch {
    return isoStr
  }
}
</script>

<style scoped>
.compliance-container {
  height: 100%;
  display: flex;
  flex-direction: column;
  padding: 20px;
  overflow: hidden;
}

.compliance-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
  flex-shrink: 0;
}

.compliance-header h2 {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
}

.compliance-body {
  flex: 1;
  overflow-y: auto;
}

.tab-content {
  height: 100%;
}

.input-card, .result-card {
  height: 100%;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.form-actions {
  margin-top: 12px;
  display: flex;
  align-items: center;
}

.pii-summary {
  margin-bottom: 12px;
}

.stat-item {
  text-align: center;
  padding: 8px;
  border-radius: 6px;
  background: var(--el-fill-color-light);
}

.stat-item .stat-value {
  font-size: 20px;
  font-weight: 700;
  color: var(--el-text-color-primary);
}

.stat-item .stat-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-top: 2px;
}

.stat-item.danger .stat-value { color: #f56c6c; }
.stat-item.warning .stat-value { color: #e6a23c; }
.stat-item.success .stat-value { color: #67c23a; }

.pii-value {
  font-family: monospace;
  color: var(--el-color-danger);
  font-size: 12px;
}

.masked-value {
  font-family: monospace;
  color: var(--el-color-success);
  font-size: 12px;
}

.arrow {
  color: var(--el-text-color-secondary);
  margin: 0 4px;
}

.masked-text {
  padding: 8px;
  background: var(--el-fill-color-lighter);
  border-radius: 4px;
  font-size: 13px;
  line-height: 1.6;
  margin-bottom: 8px;
  max-height: 120px;
  overflow-y: auto;
}

.audit-score-ring {
  text-align: center;
  margin: 12px 0;
}

.score-text {
  font-size: 24px;
  font-weight: 700;
}

.audit-summary-row {
  display: flex;
  justify-content: space-around;
  margin: 12px 0;
}

.summary-item {
  text-align: center;
}

.summary-item .label {
  display: block;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.summary-item .value {
  display: block;
  font-size: 20px;
  font-weight: 700;
}

.summary-item.danger .value { color: #f56c6c; }
.summary-item.warning .value { color: #e6a23c; }
.summary-item.success .value { color: #67c23a; }

.recommendations {
  max-height: 200px;
  overflow-y: auto;
}

.recommendation-item {
  margin-bottom: 8px;
  padding: 6px 0;
}

.rec-title {
  font-weight: 600;
  margin-left: 6px;
}

.rec-desc {
  margin: 4px 0 0 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  line-height: 1.4;
}

.rule-stat {
  text-align: center;
  padding: 16px;
  border-radius: 8px;
  background: var(--el-fill-color-light);
}

.rule-stat-value {
  font-size: 28px;
  font-weight: 700;
  color: var(--el-text-color-primary);
}

.rule-stat-label {
  font-size: 13px;
  color: var(--el-text-color-secondary);
  margin-top: 4px;
}

.rule-stat.finance .rule-stat-value { color: #e6a23c; }
.rule-stat.legal .rule-stat-value { color: #409eff; }
.rule-stat.general .rule-stat-value { color: #67c23a; }

.report-meta {
  display: flex;
  gap: 16px;
  font-size: 13px;
  color: var(--el-text-color-secondary);
  margin-bottom: 8px;
}

.category-scores {
  max-height: 300px;
  overflow-y: auto;
}

.category-score-item {
  display: flex;
  align-items: center;
  margin-bottom: 8px;
  gap: 8px;
}

.cat-name {
  width: 100px;
  font-size: 13px;
  flex-shrink: 0;
}

.cat-score {
  width: 40px;
  text-align: right;
  font-weight: 600;
  font-size: 13px;
}
</style>
