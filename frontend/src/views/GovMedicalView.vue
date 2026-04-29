<template>
  <div class="gov-medical-container">
    <div class="gov-medical-header">
      <h2>政务/医疗行业模块</h2>
      <div class="gov-medical-toolbar">
        <el-radio-group v-model="activeTab" size="default" @change="onTabChange">
          <el-radio-button label="govReview">公文审校</el-radio-button>
          <el-radio-button label="policyInterpret">政策解读</el-radio-button>
          <el-radio-button label="medicalParse">病历结构化</el-radio-button>
          <el-radio-button label="clinicalCheck">临床合规</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <div class="gov-medical-body">
      <!-- 公文审校 -->
      <div v-if="activeTab === 'govReview'" class="tab-content">
        <div class="input-panel">
          <el-form label-position="top">
            <el-form-item label="公文文本">
              <el-input
                v-model="govReviewForm.text"
                type="textarea"
                :rows="10"
                placeholder="请粘贴政务公文文本内容..."
              />
            </el-form-item>
            <el-row :gutter="16">
              <el-col :span="12">
                <el-form-item label="公文类型">
                  <el-select v-model="govReviewForm.docType" placeholder="自动识别" clearable style="width: 100%">
                    <el-option v-for="(label, key) in govDocTypes" :key="key" :label="label" :value="key" />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item label="检查类别">
                  <el-checkbox-group v-model="govReviewForm.checkCategories">
                    <el-checkbox label="format">格式规范</el-checkbox>
                    <el-checkbox label="typo">错别字</el-checkbox>
                    <el-checkbox label="colloquial">用语规范</el-checkbox>
                    <el-checkbox label="number_format">数字格式</el-checkbox>
                  </el-checkbox-group>
                </el-form-item>
              </el-col>
            </el-row>
            <el-button type="primary" @click="reviewGovDoc" :loading="govReviewLoading" :disabled="!govReviewForm.text.trim()">
              开始审校
            </el-button>
          </el-form>
        </div>

        <div v-if="govReviewResult" class="result-panel">
          <div class="review-summary">
            <div class="summary-header">
              <h3>审校摘要</h3>
              <el-tag :type="overallTagType(govReviewResult.summary.overall_level)" size="large">
                {{ govReviewResult.summary.overall_label }}
              </el-tag>
            </div>
            <el-row :gutter="16" class="summary-stats">
              <el-col :span="6">
                <div class="stat-card danger">
                  <div class="stat-value">{{ govReviewResult.summary.high_count }}</div>
                  <div class="stat-label">严重</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card warning">
                  <div class="stat-value">{{ govReviewResult.summary.medium_count }}</div>
                  <div class="stat-label">一般</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card success">
                  <div class="stat-value">{{ govReviewResult.summary.low_count }}</div>
                  <div class="stat-label">提示</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card info">
                  <div class="stat-value">{{ govReviewResult.summary.total_issues }}</div>
                  <div class="stat-label">问题总数</div>
                </div>
              </el-col>
            </el-row>
            <div class="review-meta">
              <span>公文类型: {{ govReviewResult.doc_type_label }}</span>
              <span>格式问题: {{ govReviewResult.summary.format_count }}</span>
              <span>错别字: {{ govReviewResult.summary.typo_count }}</span>
              <span>用语规范: {{ govReviewResult.summary.colloquial_count }}</span>
            </div>
          </div>

          <div v-if="govReviewResult.issues.length > 0" class="issue-list">
            <h3>问题清单</h3>
            <div v-for="(issue, index) in govReviewResult.issues" :key="index" class="issue-item">
              <div class="issue-item-header">
                <el-tag :type="severityTagType(issue.severity)" size="small">{{ issue.severity_label }}</el-tag>
                <el-tag :type="categoryTagType(issue.category)" size="small">{{ categoryLabel(issue.category) }}</el-tag>
                <span class="issue-title">{{ issue.title }}</span>
              </div>
              <div class="issue-detail">
                <p v-if="issue.description"><strong>问题描述:</strong> {{ issue.description }}</p>
                <p v-if="issue.suggestion"><strong>修改建议:</strong> {{ issue.suggestion }}</p>
                <p v-if="issue.standard"><strong>规范依据:</strong> {{ issue.standard }}</p>
                <p v-if="issue.context"><strong>上下文:</strong> {{ issue.context }}</p>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 政策解读 -->
      <div v-if="activeTab === 'policyInterpret'" class="tab-content">
        <div class="input-panel">
          <el-form label-position="top">
            <el-form-item label="政策文件文本">
              <el-input
                v-model="policyForm.text"
                type="textarea"
                :rows="10"
                placeholder="请粘贴政策文件文本内容..."
              />
            </el-form-item>
            <el-form-item label="政策类型">
              <el-select v-model="policyForm.policyType" placeholder="自动识别" clearable style="width: 100%">
                <el-option v-for="(label, key) in policyTypes" :key="key" :label="label" :value="key" />
              </el-select>
            </el-form-item>
            <el-button type="primary" @click="interpretPolicy" :loading="policyLoading" :disabled="!policyForm.text.trim()">
              开始解读
            </el-button>
          </el-form>
        </div>

        <div v-if="policyResult" class="result-panel">
          <div class="policy-summary">
            <div class="summary-header">
              <h3>解读摘要</h3>
              <el-tag size="large">{{ policyResult.policy_type_label }}</el-tag>
            </div>
            <div class="completeness-bar">
              <span>要素完整度: {{ (policyResult.completeness.overall * 100).toFixed(1) }}%</span>
              <el-progress :percentage="Number((policyResult.completeness.overall * 100).toFixed(1))" :color="completenessColor(policyResult.completeness.overall)" />
            </div>
          </div>

          <div v-for="(sectionData, sectionKey) in policyResult.elements" :key="sectionKey" class="policy-section">
            <h3>{{ sectionLabel(sectionKey) }} <el-tag size="small" type="info">{{ sectionCompleteness(sectionKey) }}</el-tag></h3>
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item v-for="(value, fieldKey) in sectionData" :key="fieldKey" :label="fieldLabel(fieldKey)">
                {{ value || '--' }}
              </el-descriptions-item>
            </el-descriptions>
          </div>
        </div>
      </div>

      <!-- 病历结构化 -->
      <div v-if="activeTab === 'medicalParse'" class="tab-content">
        <div class="input-panel">
          <el-form label-position="top">
            <el-form-item label="病历文本">
              <el-input
                v-model="medicalForm.text"
                type="textarea"
                :rows="10"
                placeholder="请粘贴病历文本内容（门诊病历/住院病历）..."
              />
            </el-form-item>
            <el-form-item label="病历类型">
              <el-select v-model="medicalForm.recordType" placeholder="自动识别" clearable style="width: 100%">
                <el-option v-for="(label, key) in recordTypes" :key="key" :label="label" :value="key" />
              </el-select>
            </el-form-item>
            <el-button type="primary" @click="parseMedicalRecord" :loading="medicalLoading" :disabled="!medicalForm.text.trim()">
              开始结构化
            </el-button>
          </el-form>
        </div>

        <div v-if="medicalResult" class="result-panel">
          <div class="medical-summary">
            <div class="summary-header">
              <h3>结构化摘要</h3>
              <el-tag size="large">{{ medicalResult.record_type_label }}</el-tag>
            </div>
            <div class="completeness-bar">
              <span>字段完整度: {{ (medicalResult.completeness.overall * 100).toFixed(1) }}%</span>
              <el-progress :percentage="Number((medicalResult.completeness.overall * 100).toFixed(1))" :color="completenessColor(medicalResult.completeness.overall)" />
              <span>必填项完整度: {{ (medicalResult.completeness.required_rate * 100).toFixed(1) }}%</span>
              <el-progress :percentage="Number((medicalResult.completeness.required_rate * 100).toFixed(1))" :color="completenessColor(medicalResult.completeness.required_rate)" />
            </div>
          </div>

          <div v-for="(sectionData, sectionKey) in medicalResult.structured_data" :key="sectionKey" class="medical-section">
            <h3>{{ sectionKey }} <el-tag size="small" type="info">{{ sectionCompletenessMedical(sectionKey) }}</el-tag></h3>
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item v-for="(fieldData, fieldKey) in sectionData" :key="fieldKey" :label="fieldKey">
                <span>{{ fieldData.value || '--' }}</span>
                <el-tag v-if="fieldData.source === 'llm'" size="small" type="info" style="margin-left: 4px">AI</el-tag>
                <el-tag v-else size="small" type="success" style="margin-left: 4px">规则</el-tag>
              </el-descriptions-item>
            </el-descriptions>
          </div>

          <div v-if="medicalResult.missing_fields.length > 0" class="missing-fields">
            <h3>缺失必填项</h3>
            <el-table :data="medicalResult.missing_fields" stripe size="small" style="width: 100%">
              <el-table-column prop="section_label" label="章节" width="120" />
              <el-table-column prop="field_label" label="字段" width="150" />
            </el-table>
          </div>
        </div>
      </div>

      <!-- 临床合规 -->
      <div v-if="activeTab === 'clinicalCheck'" class="tab-content">
        <div class="input-panel">
          <el-form label-position="top">
            <el-form-item label="临床试验文档文本">
              <el-input
                v-model="clinicalForm.text"
                type="textarea"
                :rows="10"
                placeholder="请粘贴临床试验文档文本内容（方案/知情同意书/CRF/安全报告）..."
              />
            </el-form-item>
            <el-row :gutter="16">
              <el-col :span="12">
                <el-form-item label="合规框架">
                  <el-select v-model="clinicalForm.framework" placeholder="全部框架" clearable style="width: 100%">
                    <el-option v-for="(label, key) in clinicalFrameworks" :key="key" :label="label" :value="key" />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item label="文档类型">
                  <el-select v-model="clinicalForm.docType" placeholder="自动识别" clearable style="width: 100%">
                    <el-option v-for="(label, key) in clinicalDocTypes" :key="key" :label="label" :value="key" />
                  </el-select>
                </el-form-item>
              </el-col>
            </el-row>
            <el-button type="primary" @click="checkClinicalCompliance" :loading="clinicalLoading" :disabled="!clinicalForm.text.trim()">
              开始检查
            </el-button>
          </el-form>
        </div>

        <div v-if="clinicalResult" class="result-panel">
          <div class="clinical-summary">
            <div class="summary-header">
              <h3>合规检查摘要</h3>
              <el-tag :type="complianceTagType(clinicalResult.summary.compliance_level)" size="large">
                {{ clinicalResult.summary.compliance_label }}
              </el-tag>
            </div>
            <el-row :gutter="16" class="summary-stats">
              <el-col :span="6">
                <div class="stat-card danger">
                  <div class="stat-value">{{ clinicalResult.summary.high_count }}</div>
                  <div class="stat-label">严重</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card warning">
                  <div class="stat-value">{{ clinicalResult.summary.medium_count }}</div>
                  <div class="stat-label">一般</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card success">
                  <div class="stat-value">{{ clinicalResult.summary.low_count }}</div>
                  <div class="stat-label">提示</div>
                </div>
              </el-col>
              <el-col :span="6">
                <div class="stat-card info">
                  <div class="stat-value">{{ (clinicalResult.summary.coverage_rate * 100).toFixed(1) }}%</div>
                  <div class="stat-label">合规覆盖率</div>
                </div>
              </el-col>
            </el-row>
            <div class="clinical-meta">
              <span>文档类型: {{ clinicalResult.doc_type_label }}</span>
              <span>合规框架: {{ Object.values(clinicalResult.framework_labels).join('、') }}</span>
            </div>
          </div>

          <div v-for="(fwData, fwKey) in clinicalResult.summary.frameworks" :key="fwKey" class="framework-section">
            <h3>{{ fwData.label }}</h3>
            <div class="framework-stats">
              <span>通过规则: {{ fwData.passed_rules }}/{{ fwData.total_rules }}</span>
              <span>覆盖率: {{ (fwData.coverage_rate * 100).toFixed(1) }}%</span>
              <span>严重: {{ fwData.high_count }}</span>
              <span>一般: {{ fwData.medium_count }}</span>
              <span>提示: {{ fwData.low_count }}</span>
            </div>
          </div>

          <div v-if="clinicalResult.issues.length > 0" class="issue-list">
            <h3>合规问题清单</h3>
            <div v-for="(issue, index) in clinicalResult.issues" :key="index" class="issue-item">
              <div class="issue-item-header">
                <el-tag :type="severityTagType(issue.severity)" size="small">{{ issue.severity_label }}</el-tag>
                <el-tag size="small" type="info">{{ issue.framework_label }}</el-tag>
                <span class="issue-title">{{ issue.title }}</span>
              </div>
              <div class="issue-detail">
                <p v-if="issue.description"><strong>问题描述:</strong> {{ issue.description }}</p>
                <p v-if="issue.suggestion"><strong>修改建议:</strong> {{ issue.suggestion }}</p>
                <p v-if="issue.failed_points && issue.failed_points.length > 0">
                  <strong>未通过检查项:</strong> {{ issue.failed_points.join('、') }}
                </p>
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
import api from '../api'

const activeTab = ref('govReview')

const govReviewForm = reactive({
  text: '',
  docType: null,
  checkCategories: ['format', 'typo', 'colloquial', 'number_format'],
})
const govReviewLoading = ref(false)
const govReviewResult = ref(null)
const govDocTypes = ref({})

const policyForm = reactive({
  text: '',
  policyType: null,
})
const policyLoading = ref(false)
const policyResult = ref(null)
const policyTypes = ref({})

const medicalForm = reactive({
  text: '',
  recordType: null,
})
const medicalLoading = ref(false)
const medicalResult = ref(null)
const recordTypes = ref({})

const clinicalForm = reactive({
  text: '',
  framework: null,
  docType: null,
})
const clinicalLoading = ref(false)
const clinicalResult = ref(null)
const clinicalFrameworks = ref({})
const clinicalDocTypes = ref({})

onMounted(() => {
  loadMetadata()
})

async function loadMetadata() {
  try {
    const [docTypesRes, policyTypesRes, recordTypesRes, frameworksRes, clinicalDocTypesRes] = await Promise.all([
      api.get('/gov-medical/gov/doc-types'),
      api.get('/gov-medical/policy/types'),
      api.get('/gov-medical/medical/record-types'),
      api.get('/gov-medical/clinical/frameworks'),
      api.get('/gov-medical/clinical/doc-types'),
    ])
    if (docTypesRes.code === 200) govDocTypes.value = docTypesRes.data
    if (policyTypesRes.code === 200) policyTypes.value = policyTypesRes.data
    if (recordTypesRes.code === 200) recordTypes.value = recordTypesRes.data
    if (frameworksRes.code === 200) clinicalFrameworks.value = frameworksRes.data
    if (clinicalDocTypesRes.code === 200) clinicalDocTypes.value = clinicalDocTypesRes.data
  } catch (e) {
    console.error('Failed to load metadata:', e)
  }
}

function onTabChange() {}

async function reviewGovDoc() {
  govReviewLoading.value = true
  govReviewResult.value = null
  try {
    const res = await api.post('/gov-medical/gov/review', {
      text: govReviewForm.text,
      doc_type: govReviewForm.docType || undefined,
      check_categories: govReviewForm.checkCategories.length > 0 ? govReviewForm.checkCategories : undefined,
    })
    if (res.code === 200) {
      govReviewResult.value = res.data
      ElMessage.success('公文审校完成')
    } else {
      ElMessage.error(res.message || '审校失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '审校请求失败')
  } finally {
    govReviewLoading.value = false
  }
}

async function interpretPolicy() {
  policyLoading.value = true
  policyResult.value = null
  try {
    const res = await api.post('/gov-medical/policy/interpret', {
      text: policyForm.text,
      policy_type: policyForm.policyType || undefined,
    })
    if (res.code === 200) {
      policyResult.value = res.data
      ElMessage.success('政策解读完成')
    } else {
      ElMessage.error(res.message || '解读失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '解读请求失败')
  } finally {
    policyLoading.value = false
  }
}

async function parseMedicalRecord() {
  medicalLoading.value = true
  medicalResult.value = null
  try {
    const res = await api.post('/gov-medical/medical/parse', {
      text: medicalForm.text,
      record_type: medicalForm.recordType || undefined,
    })
    if (res.code === 200) {
      medicalResult.value = res.data
      ElMessage.success('病历结构化完成')
    } else {
      ElMessage.error(res.message || '结构化失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '结构化请求失败')
  } finally {
    medicalLoading.value = false
  }
}

async function checkClinicalCompliance() {
  clinicalLoading.value = true
  clinicalResult.value = null
  try {
    const res = await api.post('/gov-medical/clinical/check', {
      text: clinicalForm.text,
      framework: clinicalForm.framework || undefined,
      doc_type: clinicalForm.docType || undefined,
    })
    if (res.code === 200) {
      clinicalResult.value = res.data
      ElMessage.success('合规检查完成')
    } else {
      ElMessage.error(res.message || '检查失败')
    }
  } catch (e) {
    ElMessage.error(e.message || '检查请求失败')
  } finally {
    clinicalLoading.value = false
  }
}

function overallTagType(level) {
  const map = { high: 'danger', medium: 'warning', low: 'success', pass: 'success' }
  return map[level] || 'info'
}

function severityTagType(severity) {
  const map = { high: 'danger', medium: 'warning', low: 'success' }
  return map[severity] || 'info'
}

function categoryTagType(category) {
  const map = { format: '', typo: 'danger', colloquial: 'warning', number_format: 'info', semantic: 'success' }
  return map[category] || 'info'
}

function categoryLabel(category) {
  const map = { format: '格式规范', typo: '错别字', colloquial: '用语规范', number_format: '数字格式', semantic: '语义检查' }
  return map[category] || category
}

function complianceTagType(level) {
  const map = { compliant: 'success', mostly_compliant: '', partially_compliant: 'warning', non_compliant: 'danger' }
  return map[level] || 'info'
}

function completenessColor(rate) {
  if (rate >= 0.8) return '#67C23A'
  if (rate >= 0.5) return '#E6A23C'
  return '#F56C6C'
}

function sectionLabel(sectionKey) {
  const map = {
    declaration_conditions: '申报条件',
    support_content: '支持内容',
    declaration_process: '申报流程',
    declaration_materials: '申报材料',
    contact_info: '联系方式',
  }
  return map[sectionKey] || sectionKey
}

function sectionCompleteness(sectionKey) {
  if (!policyResult.value?.completeness?.sections?.[sectionKey]) return ''
  const s = policyResult.value.completeness.sections[sectionKey]
  return `${s.extracted}/${s.total}`
}

function sectionCompletenessMedical(sectionKey) {
  if (!medicalResult.value?.completeness?.sections?.[sectionKey]) return ''
  const s = medicalResult.value.completeness.sections[sectionKey]
  return `${s.extracted}/${s.total}`
}

function fieldLabel(fieldKey) {
  const map = {
    entity_type: '申报主体', registration_requirement: '注册要求', operating_years: '经营年限',
    industry_requirement: '行业要求', certification_requirement: '资质要求', revenue_requirement: '营收要求',
    support_type: '支持方式', support_amount: '支持金额', support_duration: '支持期限', support_quota: '支持名额',
    declaration_method: '申报方式', declaration_platform: '申报平台', declaration_steps: '申报步骤',
    review_process: '审核流程', publicity_requirement: '公示要求',
    required_materials: '必备材料', submission_deadline: '提交截止日期', material_format: '材料格式',
    competent_department: '主管部门', contact_person: '联系人', contact_phone: '联系电话',
    contact_address: '联系地址', online_platform: '网上平台',
  }
  return map[fieldKey] || fieldKey
}
</script>

<style scoped>
.gov-medical-container {
  padding: 20px;
  height: 100%;
  display: flex;
  flex-direction: column;
}

.gov-medical-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}

.gov-medical-header h2 {
  margin: 0;
  font-size: 20px;
  color: #303133;
}

.gov-medical-body {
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

.review-summary,
.policy-summary,
.medical-summary,
.clinical-summary {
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
.issue-list h3,
.policy-section h3,
.medical-section h3,
.missing-fields h3,
.framework-section h3 {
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

.review-meta,
.clinical-meta {
  display: flex;
  gap: 16px;
  color: #606266;
  font-size: 13px;
}

.issue-item {
  background: white;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px;
  margin-bottom: 8px;
}

.issue-item-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.issue-title {
  font-weight: 500;
  color: #303133;
}

.issue-detail p {
  margin: 4px 0;
  font-size: 13px;
  color: #606266;
}

.completeness-bar {
  margin-top: 8px;
}

.completeness-bar span {
  font-size: 13px;
  color: #606266;
  margin-right: 8px;
}

.policy-section,
.medical-section {
  background: white;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px;
  margin-bottom: 12px;
}

.framework-section {
  background: white;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px;
  margin-bottom: 12px;
}

.framework-stats {
  display: flex;
  gap: 16px;
  font-size: 13px;
  color: #606266;
}

.missing-fields {
  background: white;
  border: 1px solid #ebeef5;
  border-radius: 6px;
  padding: 12px;
  margin-top: 12px;
}
</style>
