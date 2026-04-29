<template>
  <div class="legal-container">
    <div class="legal-header">
      <h2>法律行业模块</h2>
      <div class="legal-toolbar">
        <el-radio-group v-model="activeTab" size="default" @change="onTabChange">
          <el-radio-button label="compare">合同版本对比</el-radio-button>
          <el-radio-button label="case">判例智能匹配</el-radio-button>
          <el-radio-button label="annotate">合同风险标注</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <div class="legal-body">
      <!-- 合同版本对比 -->
      <div v-if="activeTab === 'compare'" class="tab-content">
        <div class="input-panel">
          <el-form label-position="top">
            <el-form-item label="旧版合同文本">
              <el-input
                v-model="compareForm.oldText"
                type="textarea"
                :rows="8"
                placeholder="请粘贴旧版合同文本..."
              />
            </el-form-item>
            <el-form-item label="新版合同文本">
              <el-input
                v-model="compareForm.newText"
                type="textarea"
                :rows="8"
                placeholder="请粘贴新版合同文本..."
              />
            </el-form-item>
            <el-form-item label="合同类型">
              <el-select v-model="compareForm.contractType" placeholder="自动识别" clearable style="width: 100%">
                <el-option v-for="(label, key) in contractTypes" :key="key" :label="label" :value="key" />
              </el-select>
            </el-form-item>
            <el-button type="primary" @click="compareVersions" :loading="compareLoading" :disabled="!compareForm.oldText.trim() || !compareForm.newText.trim()">
              开始对比
            </el-button>
          </el-form>
        </div>

        <div v-if="compareResult" class="result-panel">
          <div class="compare-summary">
            <div class="summary-header">
              <h3>对比摘要</h3>
              <el-tag :type="riskTagType(compareResult.summary.overall_risk_level)" size="large">
                {{ compareResult.summary.overall_risk_label }}
              </el-tag>
            </div>
            <el-row :gutter="12" class="summary-stats">
              <el-col :span="4">
                <div class="stat-card">
                  <div class="stat-value">{{ compareResult.summary.total_changes }}</div>
                  <div class="stat-label">总变更</div>
                </div>
              </el-col>
              <el-col :span="4">
                <div class="stat-card danger">
                  <div class="stat-value">{{ compareResult.summary.high_risk_count }}</div>
                  <div class="stat-label">高风险</div>
                </div>
              </el-col>
              <el-col :span="4">
                <div class="stat-card warning">
                  <div class="stat-value">{{ compareResult.summary.medium_risk_count }}</div>
                  <div class="stat-label">中风险</div>
                </div>
              </el-col>
              <el-col :span="4">
                <div class="stat-card success">
                  <div class="stat-value">{{ compareResult.summary.low_risk_count }}</div>
                  <div class="stat-label">低风险</div>
                </div>
              </el-col>
              <el-col :span="4">
                <div class="stat-card info">
                  <div class="stat-value">{{ compareResult.old_clause_count }}</div>
                  <div class="stat-label">旧版条款</div>
                </div>
              </el-col>
              <el-col :span="4">
                <div class="stat-card info">
                  <div class="stat-value">{{ compareResult.new_clause_count }}</div>
                  <div class="stat-label">新版条款</div>
                </div>
              </el-col>
            </el-row>
            <div class="change-breakdown">
              <span>新增: {{ compareResult.summary.add_count }}</span>
              <span>删除: {{ compareResult.summary.delete_count }}</span>
              <span>替换: {{ compareResult.summary.replace_count }}</span>
              <span>金额变更: {{ compareResult.summary.amount_change_count }}</span>
              <span>日期变更: {{ compareResult.summary.date_change_count }}</span>
            </div>
          </div>

          <div v-if="compareResult.diffs.length > 0" class="diff-list">
            <h3>变更详情</h3>
            <div v-for="(diff, index) in compareResult.diffs" :key="index" class="diff-item">
              <div class="diff-item-header">
                <el-tag :type="diffTypeTagType(diff.type)" size="small">{{ diff.type_label }}</el-tag>
                <span v-if="diff.title" class="diff-title">{{ diff.title }}</span>
                <el-tag :type="riskTagType(diff.risk_assessment?.risk_level)" size="small">
                  {{ diff.risk_assessment?.risk_label }}
                </el-tag>
                <el-tag v-if="diff.source === 'llm'" type="info" size="small">AI推理</el-tag>
              </div>
              <div v-if="diff.risk_assessment?.risk_description" class="diff-risk-desc">
                {{ diff.risk_assessment.risk_description }}
              </div>
              <div v-if="diff.old_content" class="diff-content old-content">
                <label>旧版:</label>
                <pre>{{ diff.old_content }}</pre>
              </div>
              <div v-if="diff.new_content" class="diff-content new-content">
                <label>新版:</label>
                <pre>{{ diff.new_content }}</pre>
              </div>
              <div v-if="diff.change_detail" class="diff-detail">
                {{ diff.change_detail }}
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 判例智能匹配 -->
      <div v-if="activeTab === 'case'" class="tab-content">
        <div class="input-panel">
          <el-form label-position="top">
            <el-form-item label="案件描述">
              <el-input
                v-model="caseForm.query"
                type="textarea"
                :rows="10"
                placeholder="请输入案件描述或合同文本，系统将自动匹配相关判例..."
              />
            </el-form-item>
            <el-row :gutter="16">
              <el-col :span="12">
                <el-form-item label="案由类型">
                  <el-select v-model="caseForm.caseCause" placeholder="自动识别" clearable style="width: 100%">
                    <el-option v-for="(label, key) in caseCauses" :key="key" :label="label" :value="key" />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item label="返回数量">
                  <el-input-number v-model="caseForm.topK" :min="1" :max="20" style="width: 100%" />
                </el-form-item>
              </el-col>
            </el-row>
            <el-button type="primary" @click="matchCases" :loading="caseLoading" :disabled="!caseForm.query.trim()">
              匹配判例
            </el-button>
          </el-form>
        </div>

        <div v-if="caseResult" class="result-panel">
          <div class="case-summary">
            <h3>匹配结果</h3>
            <el-tag type="info">{{ caseResult.detected_case_cause_label }}</el-tag>
            <span class="match-info">共匹配 {{ caseResult.total_matches }} 个判例</span>
          </div>

          <div v-if="caseResult.elements" class="case-elements">
            <h4>提取要素</h4>
            <div class="element-group" v-if="caseResult.elements.parties?.length">
              <span class="element-label">当事人:</span>
              <el-tag v-for="party in caseResult.elements.parties" :key="party" size="small" type="info">{{ party }}</el-tag>
            </div>
            <div class="element-group" v-if="caseResult.elements.amounts?.length">
              <span class="element-label">金额:</span>
              <el-tag v-for="amt in caseResult.elements.amounts" :key="amt" size="small" type="warning">{{ amt }}</el-tag>
            </div>
            <div class="element-group" v-if="caseResult.elements.keywords?.length">
              <span class="element-label">法律关键词:</span>
              <el-tag v-for="kw in caseResult.elements.keywords" :key="kw" size="small">{{ kw }}</el-tag>
            </div>
          </div>

          <div v-if="caseResult.matches.length > 0" class="case-list">
            <div v-for="(match, index) in caseResult.matches" :key="index" class="case-item">
              <div class="case-item-header">
                <span class="case-rank">#{{ index + 1 }}</span>
                <span class="case-title">{{ match.title }}</span>
                <el-tag :type="relevanceTagType(match.relevance_level)" size="small">{{ match.relevance_level }}</el-tag>
                <span class="case-score">相关度: {{ (match.relevance_score * 100).toFixed(1) }}%</span>
              </div>
              <div class="case-meta">
                <span>{{ match.case_cause_label }}</span>
                <span>{{ match.court }}</span>
                <span>{{ match.judgment_date }}</span>
                <span>{{ match.case_number }}</span>
              </div>
              <div class="case-facts">{{ match.facts }}</div>
              <div class="case-dispute"><strong>争议焦点:</strong> {{ match.dispute_focus }}</div>
              <div class="case-result"><strong>裁判结果:</strong> {{ match.judgment_result }}</div>
              <div class="case-basis">
                <strong>法律依据:</strong>
                <el-tag v-for="basis in match.legal_basis" :key="basis" size="small" type="info">{{ basis }}</el-tag>
              </div>
            </div>
          </div>
          <div v-else class="no-results">
            <el-empty description="未找到相关判例" />
          </div>
        </div>
      </div>

      <!-- 合同风险标注 -->
      <div v-if="activeTab === 'annotate'" class="tab-content">
        <div class="input-panel">
          <el-form label-position="top">
            <el-form-item label="合同文本">
              <el-input
                v-model="annotateForm.text"
                type="textarea"
                :rows="12"
                placeholder="请粘贴合同文本内容..."
              />
            </el-form-item>
            <el-form-item label="合同类型">
              <el-select v-model="annotateForm.contractType" placeholder="自动识别" clearable style="width: 100%">
                <el-option v-for="(label, key) in contractTypes" :key="key" :label="label" :value="key" />
              </el-select>
            </el-form-item>
            <el-button type="primary" @click="annotateRisks" :loading="annotateLoading" :disabled="!annotateForm.text.trim()">
              开始标注
            </el-button>
          </el-form>
        </div>

        <div v-if="annotateResult" class="result-panel">
          <div class="risk-summary">
            <div class="summary-header">
              <h3>风险标注摘要</h3>
              <el-tag :type="riskTagType(annotateResult.summary.overall_risk_level)" size="large">
                {{ annotateResult.summary.overall_risk_label }}
              </el-tag>
            </div>
            <el-row :gutter="12" class="summary-stats">
              <el-col :span="6">
                <div class="stat-card danger">
                  <div class="stat-value">{{ annotateResult.summary.high_risk_count }}</div>
                  <div class="stat-label">高风险</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card warning">
                  <div class="stat-value">{{ annotateResult.summary.medium_risk_count }}</div>
                  <div class="stat-label">中风险</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card success">
                  <div class="stat-value">{{ annotateResult.summary.low_risk_count }}</div>
                  <div class="stat-label">低风险</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card info">
                  <div class="stat-value">{{ annotateResult.summary.missing_clause_count }}</div>
                  <div class="stat-label">缺失条款</div>
                </div>
              </el-col>
            </el-row>
            <div class="contract-meta">
              <span>合同类型: {{ annotateResult.contract_type_label }}</span>
              <span>条款数: {{ annotateResult.clause_count }}</span>
            </div>
          </div>

          <div v-if="annotateResult.risk_items.length > 0" class="risk-list">
            <h3>风险条款</h3>
            <div v-for="(item, index) in annotateResult.risk_items" :key="index" class="risk-item">
              <div class="risk-item-header">
                <el-tag :type="riskTagType(item.risk_level)" size="small">{{ item.risk_label }}</el-tag>
                <span class="risk-name">{{ item.rule_name }}</span>
                <el-tag v-if="item.source === 'llm'" type="info" size="small">AI推理</el-tag>
                <el-tag v-else size="small" type="success">规则匹配</el-tag>
              </div>
              <div v-if="item.clause_content" class="risk-clause">{{ item.clause_content }}</div>
              <div class="risk-detail">
                <p v-if="item.description"><strong>风险描述:</strong> {{ item.description }}</p>
                <p v-if="item.legal_basis"><strong>法律依据:</strong> {{ item.legal_basis }}</p>
                <p v-if="item.suggestion"><strong>修改建议:</strong> {{ item.suggestion }}</p>
              </div>
            </div>
          </div>

          <div v-if="annotateResult.missing_clauses.length > 0" class="missing-list">
            <h3>缺失条款</h3>
            <div v-for="(item, index) in annotateResult.missing_clauses" :key="index" class="missing-item">
              <el-icon color="#E6A23C"><WarningFilled /></el-icon>
              <span class="missing-name">{{ item.clause_name }}</span>
              <span class="missing-desc">{{ item.description }}</span>
              <span class="missing-suggestion">{{ item.suggestion }}</span>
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
import { WarningFilled } from '@element-plus/icons-vue'
import api from '../api'

const activeTab = ref('compare')

const compareForm = reactive({
  oldText: '',
  newText: '',
  contractType: null,
})
const compareLoading = ref(false)
const compareResult = ref(null)
const contractTypes = ref({})

const caseForm = reactive({
  query: '',
  caseCause: null,
  topK: 10,
})
const caseLoading = ref(false)
const caseResult = ref(null)
const caseCauses = ref({})

const annotateForm = reactive({
  text: '',
  contractType: null,
})
const annotateLoading = ref(false)
const annotateResult = ref(null)

onMounted(() => {
  loadContractTypes()
  loadCaseCauses()
})

async function loadContractTypes() {
  try {
    const res = await api.get('/legal/contract-types')
    if (res.code === 200) {
      contractTypes.value = res.data
    }
  } catch (e) {
    console.error('Failed to load contract types:', e)
  }
}

async function loadCaseCauses() {
  try {
    const res = await api.get('/legal/case-causes')
    if (res.code === 200) {
      caseCauses.value = res.data
    }
  } catch (e) {
    console.error('Failed to load case causes:', e)
  }
}

function onTabChange() {}

async function compareVersions() {
  compareLoading.value = true
  compareResult.value = null
  try {
    const res = await api.post('/legal/contract/compare', {
      old_text: compareForm.oldText,
      new_text: compareForm.newText,
      contract_type: compareForm.contractType || undefined,
    })
    if (res.code === 200) {
      compareResult.value = res.data
      ElMessage.success('合同版本对比完成')
    } else {
      ElMessage.error(res.message || '对比失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '对比请求失败')
  } finally {
    compareLoading.value = false
  }
}

async function matchCases() {
  caseLoading.value = true
  caseResult.value = null
  try {
    const res = await api.post('/legal/case/match', {
      query: caseForm.query,
      case_cause: caseForm.caseCause || undefined,
      top_k: caseForm.topK,
    })
    if (res.code === 200) {
      caseResult.value = res.data
      ElMessage.success('判例匹配完成')
    } else {
      ElMessage.error(res.message || '匹配失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '匹配请求失败')
  } finally {
    caseLoading.value = false
  }
}

async function annotateRisks() {
  annotateLoading.value = true
  annotateResult.value = null
  try {
    const res = await api.post('/legal/contract/annotate', {
      text: annotateForm.text,
      contract_type: annotateForm.contractType || undefined,
    })
    if (res.code === 200) {
      annotateResult.value = res.data
      ElMessage.success('合同风险标注完成')
    } else {
      ElMessage.error(res.message || '标注失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '标注请求失败')
  } finally {
    annotateLoading.value = false
  }
}

function riskTagType(level) {
  const map = { high: 'danger', medium: 'warning', low: 'success', safe: 'success' }
  return map[level] || 'info'
}

function diffTypeTagType(type) {
  const map = {
    clause_add: 'success',
    clause_delete: 'danger',
    clause_replace: 'warning',
    text_change: '',
    amount_change: 'danger',
    date_change: 'warning',
    condition_change: 'warning',
    party_change: 'danger',
  }
  return map[type] || 'info'
}

function relevanceTagType(level) {
  const map = { '高度相关': 'danger', '相关': 'warning', '一般相关': '', '弱相关': 'info' }
  return map[level] || 'info'
}
</script>

<style scoped>
.legal-container {
  padding: 20px;
  height: 100%;
  display: flex;
  flex-direction: column;
}

.legal-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}

.legal-header h2 {
  margin: 0;
  font-size: 20px;
  color: #303133;
}

.legal-body {
  flex: 1;
  overflow-y: auto;
}

.tab-content {
  display: flex;
  gap: 20px;
}

.input-panel {
  width: 45%;
  min-width: 400px;
  flex-shrink: 0;
}

.result-panel {
  flex: 1;
  min-width: 0;
}

.compare-summary,
.case-summary,
.risk-summary {
  background: #f5f7fa;
  border-radius: 8px;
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
.diff-list h3,
.risk-list h3,
.missing-list h3,
.case-list h3 {
  margin: 0 0 12px 0;
  font-size: 16px;
  color: #303133;
}

.summary-stats {
  margin-bottom: 12px;
}

.stat-card {
  text-align: center;
  padding: 12px;
  border-radius: 6px;
  background: white;
}

.stat-card .stat-value {
  font-size: 24px;
  font-weight: bold;
}

.stat-card .stat-label {
  font-size: 12px;
  color: #909399;
  margin-top: 4px;
}

.stat-card.danger .stat-value { color: #F56C6C; }
.stat-card.warning .stat-value { color: #E6A23C; }
.stat-card.success .stat-value { color: #67C23A; }
.stat-card.info .stat-value { color: #909399; }

.change-breakdown {
  display: flex;
  gap: 16px;
  color: #606266;
  font-size: 13px;
}

.contract-meta {
  display: flex;
  gap: 16px;
  color: #606266;
  font-size: 13px;
  margin-top: 8px;
}

.diff-item {
  background: white;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px;
  margin-bottom: 8px;
}

.diff-item-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.diff-title {
  font-weight: 500;
  color: #303133;
}

.diff-risk-desc {
  font-size: 13px;
  color: #E6A23C;
  margin-bottom: 8px;
}

.diff-content {
  padding: 8px;
  border-radius: 4px;
  font-size: 13px;
  margin-bottom: 6px;
  line-height: 1.6;
}

.diff-content label {
  display: block;
  font-weight: 500;
  margin-bottom: 4px;
  font-size: 12px;
  color: #909399;
}

.diff-content pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
}

.old-content {
  background: #fef0f0;
  border-left: 3px solid #F56C6C;
}

.new-content {
  background: #f0f9eb;
  border-left: 3px solid #67C23A;
}

.diff-detail {
  font-size: 13px;
  color: #606266;
}

.case-summary {
  display: flex;
  align-items: center;
  gap: 12px;
}

.case-summary h3 {
  margin: 0;
}

.match-info {
  color: #909399;
  font-size: 13px;
  margin-left: auto;
}

.case-elements {
  background: white;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px;
  margin-bottom: 16px;
}

.case-elements h4 {
  margin: 0 0 8px 0;
  font-size: 14px;
  color: #606266;
}

.element-group {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 6px;
}

.element-label {
  font-size: 13px;
  color: #909399;
  min-width: 70px;
}

.case-item {
  background: white;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px;
  margin-bottom: 8px;
}

.case-item-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.case-rank {
  font-weight: bold;
  color: #409EFF;
  font-size: 16px;
}

.case-title {
  font-weight: 500;
  color: #303133;
  flex: 1;
}

.case-score {
  color: #909399;
  font-size: 12px;
}

.case-meta {
  display: flex;
  gap: 12px;
  color: #909399;
  font-size: 12px;
  margin-bottom: 8px;
}

.case-facts {
  font-size: 13px;
  color: #606266;
  line-height: 1.6;
  margin-bottom: 6px;
}

.case-dispute,
.case-result {
  font-size: 13px;
  color: #606266;
  margin-bottom: 4px;
}

.case-basis {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  flex-wrap: wrap;
}

.risk-item {
  background: white;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px;
  margin-bottom: 8px;
}

.risk-item-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.risk-name {
  font-weight: 500;
  color: #303133;
}

.risk-clause {
  background: #fafafa;
  padding: 8px;
  border-radius: 4px;
  font-size: 13px;
  color: #606266;
  margin-bottom: 8px;
  line-height: 1.6;
}

.risk-detail p {
  margin: 4px 0;
  font-size: 13px;
  color: #606266;
}

.missing-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  background: #fdf6ec;
  border-radius: 4px;
  margin-bottom: 6px;
  font-size: 13px;
}

.missing-name {
  font-weight: 500;
  color: #303133;
}

.missing-desc {
  color: #909399;
}

.missing-suggestion {
  color: #67C23A;
  margin-left: auto;
}
</style>
