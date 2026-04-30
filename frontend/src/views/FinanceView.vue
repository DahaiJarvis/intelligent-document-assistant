<template>
  <div class="finance-container">
    <div class="finance-header">
      <div class="header-info">
        <h2>金融智能</h2>
        <p class="header-desc">合同风险审查、财报智能解析、征信报告结构化</p>
      </div>
      <div class="finance-toolbar">
        <el-radio-group v-model="activeTab" size="default" @change="onTabChange">
          <el-radio-button value="contract">合同风险审查</el-radio-button>
          <el-radio-button value="report">财报智能解析</el-radio-button>
          <el-radio-button value="credit">征信报告结构化</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <div class="finance-body">
      <div v-if="activeTab === 'contract'" class="tab-content">
        <div class="input-panel">
          <div class="panel-card">
            <div class="panel-title">
              <el-icon><EditPen /></el-icon>
              <span>合同输入</span>
            </div>
            <el-form label-position="top">
              <el-form-item label="合同文本">
                <el-input
                  v-model="contractForm.text"
                  type="textarea"
                  :rows="12"
                  placeholder="请粘贴金融合同文本内容..."
                />
              </el-form-item>
              <el-row :gutter="16">
                <el-col :span="12">
                  <el-form-item label="合同类型">
                    <el-select v-model="contractForm.contractType" placeholder="自动识别" clearable style="width: 100%">
                      <el-option v-for="(label, key) in contractTypes" :key="key" :label="label" :value="key" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item label="审查视角">
                    <el-select v-model="contractForm.perspective" style="width: 100%">
                      <el-option label="借款人视角" value="borrower" />
                      <el-option label="贷款人视角" value="lender" />
                    </el-select>
                  </el-form-item>
                </el-col>
              </el-row>
              <el-button type="primary" @click="analyzeContract" :loading="contractLoading" :disabled="!contractForm.text.trim()">
                开始审查
              </el-button>
            </el-form>
          </div>
        </div>

        <div v-if="contractResult" class="result-panel">
          <div class="risk-summary">
            <div class="summary-header">
              <h3>审查摘要</h3>
              <el-tag :type="riskTagType(contractResult.summary.overall_risk_level)" size="large" effect="dark">
                {{ contractResult.summary.overall_risk_label }}
              </el-tag>
            </div>
            <el-row :gutter="12" class="summary-stats">
              <el-col :span="6">
                <div class="stat-card danger">
                  <div class="stat-value">{{ contractResult.summary.high_risk_count }}</div>
                  <div class="stat-label">高风险</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card warning">
                  <div class="stat-value">{{ contractResult.summary.medium_risk_count }}</div>
                  <div class="stat-label">中风险</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card success">
                  <div class="stat-value">{{ contractResult.summary.low_risk_count }}</div>
                  <div class="stat-label">低风险</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card info">
                  <div class="stat-value">{{ contractResult.summary.missing_clause_count }}</div>
                  <div class="stat-label">缺失条款</div>
                </div>
              </el-col>
            </el-row>
            <div class="contract-meta">
              <span>合同类型: {{ contractResult.contract_type_label }}</span>
              <span>条款数: {{ contractResult.clause_count }}</span>
              <span>审查视角: {{ contractResult.perspective === 'borrower' ? '借款人' : '贷款人' }}</span>
            </div>
          </div>

          <div v-if="contractResult.risk_items.length > 0" class="risk-list">
            <h3>风险条款清单</h3>
            <div v-for="(item, index) in contractResult.risk_items" :key="index" class="risk-item">
              <div class="risk-item-header">
                <el-tag :type="riskTagType(item.risk_level)" size="small" effect="dark">{{ item.risk_label }}</el-tag>
                <span class="risk-name">{{ item.rule_name }}</span>
                <el-tag v-if="item.source === 'llm'" type="info" size="small">AI推理</el-tag>
                <el-tag v-else size="small" type="success">规则匹配</el-tag>
              </div>
              <div class="risk-clause">{{ item.clause_content }}</div>
              <div class="risk-detail">
                <p v-if="item.description"><strong>风险描述:</strong> {{ item.description }}</p>
                <p v-if="item.legal_basis"><strong>法律依据:</strong> {{ item.legal_basis }}</p>
                <p v-if="item.suggestion"><strong>修改建议:</strong> {{ item.suggestion }}</p>
              </div>
            </div>
          </div>

          <div v-if="contractResult.missing_clauses.length > 0" class="missing-list">
            <h3>缺失条款</h3>
            <div v-for="(item, index) in contractResult.missing_clauses" :key="index" class="missing-item">
              <el-icon color="var(--el-color-warning)"><WarningFilled /></el-icon>
              <span class="missing-name">{{ item.clause_name }}</span>
              <span class="missing-desc">{{ item.description }}</span>
              <span class="missing-suggestion">{{ item.suggestion }}</span>
            </div>
          </div>
        </div>
      </div>

      <div v-if="activeTab === 'report'" class="tab-content">
        <div class="input-panel">
          <div class="panel-card">
            <div class="panel-title">
              <el-icon><DataAnalysis /></el-icon>
              <span>财报输入</span>
            </div>
            <el-form label-position="top">
              <el-form-item label="财务报告文本">
                <el-input
                  v-model="reportForm.text"
                  type="textarea"
                  :rows="12"
                  placeholder="请粘贴财务报告文本内容（资产负债表/利润表/现金流量表）..."
                />
              </el-form-item>
              <el-form-item label="报告类型">
                <el-select v-model="reportForm.reportType" placeholder="自动识别" clearable style="width: 100%">
                  <el-option label="资产负债表" value="balance_sheet" />
                  <el-option label="利润表" value="income_statement" />
                  <el-option label="现金流量表" value="cash_flow_statement" />
                  <el-option label="全部报表" value="balance_sheet,income_statement,cash_flow_statement" />
                </el-select>
              </el-form-item>
              <el-button type="primary" @click="parseReport" :loading="reportLoading" :disabled="!reportForm.text.trim()">
                开始解析
              </el-button>
            </el-form>
          </div>
        </div>

        <div v-if="reportResult" class="result-panel">
          <div class="report-summary">
            <div class="summary-header">
              <h3>解析摘要</h3>
              <el-tag :type="reportResult.summary.overall_assessment === '正常' ? 'success' : (reportResult.summary.overall_assessment === '关注' ? 'warning' : 'danger')" size="large" effect="dark">
                {{ reportResult.summary.overall_assessment }}
              </el-tag>
            </div>
            <span class="anomaly-info">异常指标: {{ reportResult.summary.anomaly_count }} (高风险: {{ reportResult.summary.high_anomaly_count }})</span>
          </div>

          <div v-for="(stData, stType) in reportResult.statements" :key="stType" class="statement-section">
            <h3>{{ stData.label }} <el-tag size="small" type="info">完整度 {{ (stData.completeness * 100).toFixed(0) }}%</el-tag></h3>
            <el-table :data="formatFieldsTable(stData.fields)" stripe size="small" style="width: 100%">
              <el-table-column prop="label" label="字段" width="180" />
              <el-table-column prop="value" label="数值" width="180">
                <template #default="{ row }">
                  <span :class="{ 'anomaly-value': row.anomaly }">{{ formatAmount(row.value) }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="type" label="类型" width="80" />
              <el-table-column prop="source" label="来源" width="80" />
            </el-table>
          </div>

          <div v-if="Object.keys(reportResult.ratios).length > 0" class="ratios-section">
            <h3>财务比率</h3>
            <div v-for="(catData, catKey) in reportResult.ratios" :key="catKey" class="ratio-category">
              <h4>{{ catData.label }}</h4>
              <el-row :gutter="12">
                <el-col :span="8" v-for="(ratioData, ratioKey) in catData.ratios" :key="ratioKey">
                  <div class="ratio-card" :class="'ratio-' + ratioData.risk_level">
                    <div class="ratio-label">{{ ratioData.label }}</div>
                    <div class="ratio-value">{{ (ratioData.value * (ratioData.unit === '%' ? 100 : 1)).toFixed(2) }}{{ ratioData.unit }}</div>
                    <div class="ratio-range">正常范围: {{ ratioData.normal_range.join(' - ') }}</div>
                  </div>
                </el-col>
              </el-row>
            </div>
          </div>

          <div v-if="reportResult.anomalies.length > 0" class="anomaly-section">
            <h3>异常指标</h3>
            <div v-for="(anomaly, index) in reportResult.anomalies" :key="index" class="anomaly-item">
              <el-tag :type="anomaly.level === 'high' ? 'danger' : 'warning'" size="small">{{ anomaly.level === 'high' ? '严重' : '关注' }}</el-tag>
              <span>{{ anomaly.description }}</span>
              <span class="anomaly-detail">{{ anomaly.detail }}</span>
            </div>
          </div>
        </div>
      </div>

      <div v-if="activeTab === 'credit'" class="tab-content">
        <div class="input-panel">
          <div class="panel-card">
            <div class="panel-title">
              <el-icon><Postcard /></el-icon>
              <span>征信报告输入</span>
            </div>
            <el-form label-position="top">
              <el-form-item label="征信报告文本">
                <el-input
                  v-model="creditForm.text"
                  type="textarea"
                  :rows="12"
                  placeholder="请粘贴征信报告文本内容..."
                />
              </el-form-item>
              <el-form-item label="报告类型">
                <el-select v-model="creditForm.reportType" placeholder="自动识别" clearable style="width: 100%">
                  <el-option label="个人征信报告" value="personal_credit" />
                  <el-option label="企业征信报告" value="enterprise_credit" />
                </el-select>
              </el-form-item>
              <el-button type="primary" @click="parseCreditReport" :loading="creditLoading" :disabled="!creditForm.text.trim()">
                开始解析
              </el-button>
            </el-form>
          </div>
        </div>

        <div v-if="creditResult" class="result-panel">
          <div class="credit-assessment">
            <div class="summary-header">
              <h3>信用评估</h3>
              <el-tag :type="riskTagType(creditResult.assessment.risk_level)" size="large" effect="dark">
                {{ creditResult.assessment.risk_label }}
              </el-tag>
            </div>
            <div class="assessment-card" :class="'assessment-' + creditResult.assessment.risk_level">
              <div class="assessment-score">{{ creditResult.assessment.credit_score_estimate ?? '--' }}</div>
              <div class="assessment-label">{{ creditResult.assessment.risk_label }}</div>
            </div>
            <div v-if="creditResult.assessment.key_findings.length > 0" class="findings">
              <h4>关键发现</h4>
              <ul>
                <li v-for="(finding, index) in creditResult.assessment.key_findings" :key="index">{{ finding }}</li>
              </ul>
            </div>
            <div v-if="creditResult.assessment.warnings.length > 0" class="warnings">
              <h4>风险提示</h4>
              <el-alert v-for="(warning, index) in creditResult.assessment.warnings" :key="index" :title="warning" type="warning" :closable="false" show-icon />
            </div>
          </div>

          <div v-for="(sectionData, sectionKey) in creditResult.sections" :key="sectionKey" class="credit-section">
            <h3>{{ sectionData.label }} <el-tag size="small" type="info">完整度 {{ (sectionData.completeness * 100).toFixed(0) }}%</el-tag></h3>
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item v-for="(fieldData, fieldKey) in sectionData.fields" :key="fieldKey" :label="fieldData.label">
                {{ formatFieldValue(fieldData) }}
              </el-descriptions-item>
            </el-descriptions>
          </div>

          <div v-if="creditResult.risk_flags.length > 0" class="risk-flags">
            <h3>风险标记</h3>
            <div v-for="(flag, index) in creditResult.risk_flags" :key="index" class="risk-flag-item">
              <el-tag :type="flag.level === 'high' ? 'danger' : 'warning'" size="small">{{ flag.level === 'high' ? '严重' : '关注' }}</el-tag>
              <span>{{ flag.description }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { WarningFilled, EditPen, DataAnalysis, Postcard } from '@element-plus/icons-vue'
import api from '../api'

const activeTab = ref('contract')

const contractForm = reactive({
  text: '',
  contractType: null,
  perspective: 'borrower',
})
const contractLoading = ref(false)
const contractResult = ref(null)
const contractTypes = ref({})

const reportForm = reactive({
  text: '',
  reportType: null,
})
const reportLoading = ref(false)
const reportResult = ref(null)

const creditForm = reactive({
  text: '',
  reportType: null,
})
const creditLoading = ref(false)
const creditResult = ref(null)

onMounted(() => {
  loadContractTypes()
})

async function loadContractTypes() {
  try {
    const res = await api.get('/financial/contract-types')
    if (res.code === 200) {
      contractTypes.value = res.data
    }
  } catch (e) {
    console.error('Failed to load contract types:', e)
  }
}

function onTabChange() {}

async function analyzeContract() {
  contractLoading.value = true
  contractResult.value = null
  try {
    const res = await api.post('/financial/contract/analyze', {
      text: contractForm.text,
      contract_type: contractForm.contractType || undefined,
      perspective: contractForm.perspective,
    })
    if (res.code === 200) {
      contractResult.value = res.data
      ElMessage.success('合同风险审查完成')
    } else {
      ElMessage.error(res.message || '审查失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '审查请求失败')
  } finally {
    contractLoading.value = false
  }
}

async function parseReport() {
  reportLoading.value = true
  reportResult.value = null
  try {
    const res = await api.post('/financial/report/parse', {
      text: reportForm.text,
      report_type: reportForm.reportType || undefined,
    })
    if (res.code === 200) {
      reportResult.value = res.data
      ElMessage.success('财报解析完成')
    } else {
      ElMessage.error(res.message || '解析失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '解析请求失败')
  } finally {
    reportLoading.value = false
  }
}

async function parseCreditReport() {
  creditLoading.value = true
  creditResult.value = null
  try {
    const res = await api.post('/financial/credit/parse', {
      text: creditForm.text,
      report_type: creditForm.reportType || undefined,
    })
    if (res.code === 200) {
      creditResult.value = res.data
      ElMessage.success('征信报告解析完成')
    } else {
      ElMessage.error(res.message || '解析失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '解析请求失败')
  } finally {
    creditLoading.value = false
  }
}

function riskTagType(level) {
  const map = { high: 'danger', medium: 'warning', low: 'success', safe: 'success' }
  return map[level] || 'info'
}

function formatAmount(value) {
  if (value === null || value === undefined) return '--'
  if (typeof value === 'number') {
    if (Math.abs(value) >= 100000000) return (value / 100000000).toFixed(2) + '亿'
    if (Math.abs(value) >= 10000) return (value / 10000).toFixed(2) + '万'
    return value.toFixed(2)
  }
  return value
}

function formatFieldsTable(fields) {
  return Object.entries(fields).map(([key, data]) => ({
    key,
    label: data.label,
    value: data.value,
    type: data.type,
    source: data.source === 'llm' ? 'AI' : '规则',
    anomaly: false,
  }))
}

function formatFieldValue(fieldData) {
  if (fieldData.value === null || fieldData.value === undefined) return '--'
  if (fieldData.type === 'amount') return formatAmount(fieldData.value)
  if (fieldData.type === 'boolean') return fieldData.value ? '是' : '否'
  return String(fieldData.value)
}
</script>

<style scoped>
.finance-container {
  padding: 20px;
  height: 100%;
  display: flex;
  flex-direction: column;
}

.finance-header {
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

.finance-body {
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

.risk-summary,
.report-summary,
.credit-assessment {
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
.risk-list h3,
.missing-list h3,
.statement-section h3,
.ratios-section h3,
.anomaly-section h3,
.credit-section h3,
.risk-flags h3 {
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

.contract-meta {
  display: flex;
  gap: 16px;
  color: var(--el-text-color-regular);
  font-size: 13px;
}

.risk-item {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 8px;
  transition: border-color 0.15s ease;
}

.risk-item:hover {
  border-color: var(--el-border-color);
}

.risk-item-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.risk-name {
  font-weight: 500;
  color: var(--el-text-color-primary);
}

.risk-clause {
  background: var(--el-fill-color-lighter);
  padding: 8px;
  border-radius: 6px;
  font-size: 13px;
  color: var(--el-text-color-regular);
  margin-bottom: 8px;
  line-height: 1.6;
}

.risk-detail p {
  margin: 4px 0;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.missing-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: var(--el-color-warning-light-9);
  border-radius: 6px;
  margin-bottom: 6px;
  font-size: 13px;
}

.missing-name {
  font-weight: 500;
  color: var(--el-text-color-primary);
}

.missing-desc {
  color: var(--el-text-color-secondary);
}

.missing-suggestion {
  color: var(--el-color-success);
  margin-left: auto;
}

.anomaly-info {
  color: var(--el-text-color-secondary);
  font-size: 13px;
}

.statement-section {
  margin-bottom: 16px;
}

.ratio-category {
  margin-bottom: 16px;
}

.ratio-category h4 {
  margin: 0 0 8px 0;
  font-size: 14px;
  color: var(--el-text-color-regular);
}

.ratio-card {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 12px;
  text-align: center;
  margin-bottom: 8px;
}

.ratio-card.ratio-high { border-left: 3px solid var(--el-color-danger); }
.ratio-card.ratio-medium { border-left: 3px solid var(--el-color-warning); }
.ratio-card.ratio-normal { border-left: 3px solid var(--el-color-success); }
.ratio-card.ratio-low { border-left: 3px solid var(--el-color-primary); }

.ratio-label {
  font-size: 13px;
  color: var(--el-text-color-secondary);
  margin-bottom: 4px;
}

.ratio-value {
  font-size: 20px;
  font-weight: bold;
  color: var(--el-text-color-primary);
}

.ratio-range {
  font-size: 11px;
  color: var(--el-text-color-placeholder);
  margin-top: 4px;
}

.anomaly-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: var(--el-fill-color-light);
  border-radius: 6px;
  margin-bottom: 6px;
  font-size: 13px;
}

.anomaly-detail {
  color: var(--el-text-color-secondary);
  margin-left: auto;
}

.assessment-card {
  text-align: center;
  padding: 20px;
  border-radius: 10px;
  margin: 12px 0;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
}

.assessment-card.assessment-high { border-left: 4px solid var(--el-color-danger); }
.assessment-card.assessment-medium { border-left: 4px solid var(--el-color-warning); }
.assessment-card.assessment-low { border-left: 4px solid var(--el-color-success); }

.assessment-score {
  font-size: 36px;
  font-weight: bold;
  color: var(--el-text-color-primary);
}

.assessment-label {
  font-size: 14px;
  color: var(--el-text-color-secondary);
  margin-top: 4px;
}

.findings h4,
.warnings h4 {
  margin: 12px 0 8px;
  font-size: 14px;
  color: var(--el-text-color-primary);
}

.findings ul {
  margin: 0;
  padding-left: 20px;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.warnings .el-alert {
  margin-bottom: 6px;
}

.credit-section {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 12px;
}

.risk-flag-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: var(--el-fill-color-light);
  border-radius: 6px;
  margin-bottom: 6px;
  font-size: 13px;
}

.anomaly-value {
  color: var(--el-color-danger);
  font-weight: 600;
}
</style>
