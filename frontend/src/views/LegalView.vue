<template>
  <div class="legal-container">
    <div class="legal-header">
      <div class="header-info">
        <h2>法律智能</h2>
        <p class="header-desc">合同版本对比、判例智能匹配、合同风险标注</p>
      </div>
      <div class="legal-toolbar">
        <el-radio-group v-model="activeTab" size="default" @change="onTabChange">
          <el-radio-button value="compare">合同版本对比</el-radio-button>
          <el-radio-button value="case">判例智能匹配</el-radio-button>
          <el-radio-button value="annotate">合同风险标注</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <div class="legal-body">
      <div v-if="activeTab === 'compare'" class="tab-content">
        <div class="input-panel">
          <div class="panel-card">
            <div class="panel-title">
              <el-icon><Sort /></el-icon>
              <span>版本对比输入</span>
            </div>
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
              <el-button type="primary" @click="compareContracts" :loading="compareLoading" :disabled="!compareForm.oldText.trim() || !compareForm.newText.trim()">
                开始对比
              </el-button>
            </el-form>
          </div>
        </div>

        <div v-if="compareResult" class="result-panel">
          <div class="compare-summary">
            <div class="summary-header">
              <h3>对比摘要</h3>
            </div>
            <el-row :gutter="12" class="summary-stats">
              <el-col :span="6">
                <div class="stat-card danger">
                  <div class="stat-value">{{ compareResult.summary.added_count }}</div>
                  <div class="stat-label">新增条款</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card warning">
                  <div class="stat-value">{{ compareResult.summary.modified_count }}</div>
                  <div class="stat-label">修改条款</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card info">
                  <div class="stat-value">{{ compareResult.summary.deleted_count }}</div>
                  <div class="stat-label">删除条款</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card success">
                  <div class="stat-value">{{ compareResult.summary.unchanged_count }}</div>
                  <div class="stat-label">未变条款</div>
                </div>
              </el-col>
            </el-row>
            <div v-if="compareResult.summary.risk_assessment" class="risk-assessment">
              <el-tag :type="riskTagType(compareResult.summary.risk_assessment.level)" effect="dark">
                变更风险: {{ compareResult.summary.risk_assessment.label }}
              </el-tag>
              <span class="risk-assessment-desc">{{ compareResult.summary.risk_assessment.description }}</span>
            </div>
          </div>

          <div v-if="compareResult.changes.length > 0" class="change-list">
            <h3>变更明细</h3>
            <div v-for="(change, index) in compareResult.changes" :key="index" class="change-item" :class="'change-' + change.type">
              <div class="change-item-header">
                <el-tag :type="changeTypeTag(change.type)" size="small" effect="dark">{{ changeTypeLabel(change.type) }}</el-tag>
                <span class="change-clause">{{ change.clause_name || '条款 ' + (index + 1) }}</span>
              </div>
              <div v-if="change.old_content" class="change-old">
                <label>旧版:</label>
                <p>{{ change.old_content }}</p>
              </div>
              <div v-if="change.new_content" class="change-new">
                <label>新版:</label>
                <p>{{ change.new_content }}</p>
              </div>
              <div v-if="change.risk_note" class="change-risk">
                <el-icon color="var(--el-color-warning)"><WarningFilled /></el-icon>
                <span>{{ change.risk_note }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div v-if="activeTab === 'case'" class="tab-content">
        <div class="input-panel">
          <div class="panel-card">
            <div class="panel-title">
              <el-icon><Search /></el-icon>
              <span>判例匹配输入</span>
            </div>
            <el-form label-position="top">
              <el-form-item label="案件描述">
                <el-input
                  v-model="caseForm.text"
                  type="textarea"
                  :rows="12"
                  placeholder="请输入案件事实描述或法律问题..."
                />
              </el-form-item>
              <el-row :gutter="16">
                <el-col :span="12">
                  <el-form-item label="案件类型">
                    <el-select v-model="caseForm.caseType" placeholder="全部类型" clearable style="width: 100%">
                      <el-option v-for="(label, key) in caseTypes" :key="key" :label="label" :value="key" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item label="匹配数量">
                    <el-input-number v-model="caseForm.topK" :min="1" :max="20" style="width: 100%" />
                  </el-form-item>
                </el-col>
              </el-row>
              <el-button type="primary" @click="matchCases" :loading="caseLoading" :disabled="!caseForm.text.trim()">
                开始匹配
              </el-button>
            </el-form>
          </div>
        </div>

        <div v-if="caseResult" class="result-panel">
          <div class="case-summary">
            <h3>匹配结果 (共 {{ caseResult.total }} 条)</h3>
          </div>
          <div v-for="(c, index) in caseResult.cases" :key="index" class="case-item">
            <div class="case-item-header">
              <span class="case-index">#{{ index + 1 }}</span>
              <span class="case-name">{{ c.case_name }}</span>
              <el-tag size="small" type="info">{{ c.case_type }}</el-tag>
              <el-tag size="small" :type="similarityTagType(c.similarity)">{{ (c.similarity * 100).toFixed(1) }}%</el-tag>
            </div>
            <div class="case-detail">
              <p v-if="c.court"><strong>审理法院:</strong> {{ c.court }}</p>
              <p v-if="c.date"><strong>裁判日期:</strong> {{ c.date }}</p>
              <p v-if="c.facts"><strong>案件事实:</strong> {{ c.facts }}</p>
              <p v-if="c.ruling"><strong>裁判结果:</strong> {{ c.ruling }}</p>
              <p v-if="c.reasoning"><strong>裁判理由:</strong> {{ c.reasoning }}</p>
            </div>
            <div v-if="c.key_points && c.key_points.length > 0" class="case-points">
              <strong>关键要点:</strong>
              <ul>
                <li v-for="(point, pi) in c.key_points" :key="pi">{{ point }}</li>
              </ul>
            </div>
          </div>
        </div>
      </div>

      <div v-if="activeTab === 'annotate'" class="tab-content">
        <div class="input-panel">
          <div class="panel-card">
            <div class="panel-title">
              <el-icon><EditPen /></el-icon>
              <span>风险标注输入</span>
            </div>
            <el-form label-position="top">
              <el-form-item label="合同文本">
                <el-input
                  v-model="annotateForm.text"
                  type="textarea"
                  :rows="12"
                  placeholder="请粘贴合同文本内容..."
                />
              </el-form-item>
              <el-row :gutter="16">
                <el-col :span="12">
                  <el-form-item label="合同类型">
                    <el-select v-model="annotateForm.contractType" placeholder="自动识别" clearable style="width: 100%">
                      <el-option v-for="(label, key) in contractTypes" :key="key" :label="label" :value="key" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item label="审查视角">
                    <el-select v-model="annotateForm.perspective" style="width: 100%">
                      <el-option label="甲方视角" value="party_a" />
                      <el-option label="乙方视角" value="party_b" />
                      <el-option label="中立视角" value="neutral" />
                    </el-select>
                  </el-form-item>
                </el-col>
              </el-row>
              <el-button type="primary" @click="annotateContract" :loading="annotateLoading" :disabled="!annotateForm.text.trim()">
                开始标注
              </el-button>
            </el-form>
          </div>
        </div>

        <div v-if="annotateResult" class="result-panel">
          <div class="annotate-summary">
            <div class="summary-header">
              <h3>风险标注摘要</h3>
              <el-tag :type="riskTagType(annotateResult.summary.overall_risk_level)" size="large" effect="dark">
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
                  <div class="stat-value">{{ annotateResult.summary.total_annotations }}</div>
                  <div class="stat-label">标注总数</div>
                </div>
              </el-col>
            </el-row>
          </div>

          <div v-if="annotateResult.annotations.length > 0" class="annotation-list">
            <h3>风险标注清单</h3>
            <div v-for="(ann, index) in annotateResult.annotations" :key="index" class="annotation-item">
              <div class="annotation-header">
                <el-tag :type="riskTagType(ann.risk_level)" size="small" effect="dark">{{ ann.risk_label }}</el-tag>
                <span class="annotation-name">{{ ann.rule_name }}</span>
                <el-tag v-if="ann.category" size="small" type="info">{{ ann.category }}</el-tag>
              </div>
              <div class="annotation-clause">{{ ann.clause_content }}</div>
              <div class="annotation-detail">
                <p v-if="ann.description"><strong>风险描述:</strong> {{ ann.description }}</p>
                <p v-if="ann.legal_basis"><strong>法律依据:</strong> {{ ann.legal_basis }}</p>
                <p v-if="ann.suggestion"><strong>修改建议:</strong> {{ ann.suggestion }}</p>
              </div>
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
import { Sort, Search, EditPen, WarningFilled } from '@element-plus/icons-vue'
import api from '../api'

const activeTab = ref('compare')

const compareForm = reactive({ oldText: '', newText: '' })
const compareLoading = ref(false)
const compareResult = ref(null)

const caseForm = reactive({ text: '', caseType: null, topK: 5 })
const caseLoading = ref(false)
const caseResult = ref(null)
const caseTypes = ref({})

const annotateForm = reactive({ text: '', contractType: null, perspective: 'neutral' })
const annotateLoading = ref(false)
const annotateResult = ref(null)
const contractTypes = ref({})

onMounted(() => {
  loadMetadata()
})

async function loadMetadata() {
  try {
    const [caseTypesRes, contractTypesRes] = await Promise.all([
      api.get('/legal/case-types'),
      api.get('/legal/contract-types'),
    ])
    if (caseTypesRes.code === 200) caseTypes.value = caseTypesRes.data
    if (contractTypesRes.code === 200) contractTypes.value = contractTypesRes.data
  } catch (e) {
    console.error('Failed to load metadata:', e)
  }
}

function onTabChange() {}

async function compareContracts() {
  compareLoading.value = true
  compareResult.value = null
  try {
    const res = await api.post('/legal/contract/compare', {
      old_text: compareForm.oldText,
      new_text: compareForm.newText,
    })
    if (res.code === 200) {
      compareResult.value = res.data
      ElMessage.success('合同对比完成')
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
      text: caseForm.text,
      case_type: caseForm.caseType || undefined,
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

async function annotateContract() {
  annotateLoading.value = true
  annotateResult.value = null
  try {
    const res = await api.post('/legal/contract/annotate', {
      text: annotateForm.text,
      contract_type: annotateForm.contractType || undefined,
      perspective: annotateForm.perspective,
    })
    if (res.code === 200) {
      annotateResult.value = res.data
      ElMessage.success('风险标注完成')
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
  const map = { high: 'danger', medium: 'warning', low: 'success' }
  return map[level] || 'info'
}

function changeTypeTag(type) {
  const map = { added: 'danger', modified: 'warning', deleted: 'info', unchanged: 'success' }
  return map[type] || 'info'
}

function changeTypeLabel(type) {
  const map = { added: '新增', modified: '修改', deleted: '删除', unchanged: '未变' }
  return map[type] || type
}

function similarityTagType(sim) {
  if (sim >= 0.8) return 'success'
  if (sim >= 0.5) return 'warning'
  return 'info'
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

.legal-body {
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

.compare-summary,
.annotate-summary {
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
.change-list h3,
.annotation-list h3,
.case-summary h3 {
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

.risk-assessment {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}

.risk-assessment-desc {
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.change-item {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 8px;
  transition: border-color 0.15s ease;
}

.change-item:hover {
  border-color: var(--el-border-color);
}

.change-item.change-added { border-left: 3px solid var(--el-color-danger); }
.change-item.change-modified { border-left: 3px solid var(--el-color-warning); }
.change-item.change-deleted { border-left: 3px solid var(--el-text-color-secondary); }

.change-item-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.change-clause {
  font-weight: 500;
  color: var(--el-text-color-primary);
}

.change-old,
.change-new {
  margin-bottom: 6px;
}

.change-old label,
.change-new label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  font-weight: 500;
}

.change-old p,
.change-new p {
  margin: 2px 0;
  font-size: 13px;
  color: var(--el-text-color-regular);
  line-height: 1.6;
}

.change-risk {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 13px;
  color: var(--el-color-warning);
  margin-top: 6px;
}

.case-item {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 10px;
  transition: border-color 0.15s ease;
}

.case-item:hover {
  border-color: var(--el-border-color);
}

.case-item-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.case-index {
  font-weight: bold;
  color: var(--el-color-primary);
  font-size: 14px;
}

.case-name {
  font-weight: 500;
  color: var(--el-text-color-primary);
  flex: 1;
}

.case-detail p {
  margin: 4px 0;
  font-size: 13px;
  color: var(--el-text-color-regular);
  line-height: 1.6;
}

.case-points {
  margin-top: 8px;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.case-points ul {
  margin: 4px 0 0;
  padding-left: 20px;
}

.annotation-item {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 8px;
  transition: border-color 0.15s ease;
}

.annotation-item:hover {
  border-color: var(--el-border-color);
}

.annotation-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.annotation-name {
  font-weight: 500;
  color: var(--el-text-color-primary);
}

.annotation-clause {
  background: var(--el-fill-color-lighter);
  padding: 8px;
  border-radius: 6px;
  font-size: 13px;
  color: var(--el-text-color-regular);
  margin-bottom: 8px;
  line-height: 1.6;
}

.annotation-detail p {
  margin: 4px 0;
  font-size: 13px;
  color: var(--el-text-color-regular);
}
</style>
