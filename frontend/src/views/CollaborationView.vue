<template>
  <div class="collaboration-container">
    <div class="collaboration-header">
      <h2>跨文档协同与生命周期</h2>
      <div class="collaboration-toolbar">
        <el-radio-group v-model="activeTab" size="default" @change="onTabChange">
          <el-radio-button label="integrate">文档整合</el-radio-button>
          <el-radio-button label="retrieval">关联检索</el-radio-button>
          <el-radio-button label="lifecycle">有效期管理</el-radio-button>
          <el-radio-button label="approval">审批工作流</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <div class="collaboration-body">
      <!-- 文档整合 -->
      <div v-if="activeTab === 'integrate'" class="tab-content">
        <el-row :gutter="16">
          <el-col :span="14">
            <el-card shadow="never" class="input-card">
              <template #header>
                <div class="card-header">
                  <span>多文档整合</span>
                  <el-tag type="info" size="small">支持合同/报价单/发票/报告/物流单据</el-tag>
                </div>
              </template>
              <el-form label-width="80px" size="default">
                <el-form-item label="模板类型">
                  <el-select v-model="integrateForm.templateType" placeholder="自动检测" clearable style="width: 100%">
                    <el-option v-for="t in templateTypes" :key="t.key" :label="t.name" :value="t.key" />
                  </el-select>
                </el-form-item>
              </el-form>
              <div v-for="(doc, index) in integrateForm.documents" :key="index" class="doc-input-item">
                <div class="doc-input-header">
                  <span>文档 {{ index + 1 }}</span>
                  <el-button type="danger" size="small" text @click="removeIntegrateDoc(index)" :disabled="integrateForm.documents.length <= 1">
                    删除
                  </el-button>
                </div>
                <el-input v-model="doc.filename" placeholder="文件名" style="margin-bottom: 8px" />
                <el-input v-model="doc.text" type="textarea" :rows="4" placeholder="请输入文档内容..." />
              </div>
              <div class="form-actions">
                <el-button @click="addIntegrateDoc">添加文档</el-button>
                <el-button type="primary" @click="integrateDocuments" :loading="integrateLoading" :disabled="!canIntegrate">
                  整合分析
                </el-button>
              </div>
            </el-card>
          </el-col>

          <el-col :span="10">
            <el-card v-if="integrateResult" shadow="never" class="result-card">
              <template #header>
                <div class="card-header">
                  <span>整合结果</span>
                  <el-tag type="success" size="small">提取率 {{ (integrateResult.summary.avg_extraction_rate * 100).toFixed(1) }}%</el-tag>
                </div>
              </template>
              <div class="integrate-summary">
                <el-row :gutter="8">
                  <el-col :span="8">
                    <div class="stat-item">
                      <div class="stat-value">{{ integrateResult.summary.total_documents }}</div>
                      <div class="stat-label">文档总数</div>
                    </div>
                  </el-col>
                  <el-col :span="8">
                    <div class="stat-item success">
                      <div class="stat-value">{{ integrateResult.summary.success_documents }}</div>
                      <div class="stat-label">成功</div>
                    </div>
                  </el-col>
                  <el-col :span="8">
                    <div class="stat-item warning">
                      <div class="stat-value">{{ integrateResult.summary.conflict_count }}</div>
                      <div class="stat-label">冲突</div>
                    </div>
                  </el-col>
                </el-row>
              </div>
              <el-divider />
              <div v-if="integrateResult.conflicts.length > 0" class="conflict-section">
                <h4>冲突信息</h4>
                <el-alert
                  v-for="(conflict, idx) in integrateResult.conflicts"
                  :key="idx"
                  :title="conflict.description"
                  type="warning"
                  :closable="false"
                  style="margin-bottom: 8px"
                />
              </div>
              <div class="extraction-section">
                <h4>字段提取详情</h4>
                <div v-for="(ext, idx) in integrateResult.extractions" :key="idx" class="extraction-item">
                  <div class="extraction-header">
                    <span>{{ ext.filename }}</span>
                    <el-tag :type="ext.status === 'success' ? 'success' : 'danger'" size="small">
                      {{ ext.status === 'success' ? '成功' : '失败' }}
                    </el-tag>
                  </div>
                  <div v-if="ext.status === 'success'" class="extraction-fields">
                    <div v-for="(field, key) in ext.extraction.fields" :key="key" class="field-row">
                      <span class="field-label">{{ field.label }}:</span>
                      <span :class="['field-value', { 'not-found': !field.value }]">{{ field.value || '未找到' }}</span>
                      <el-tag v-if="field.source === 'llm'" type="warning" size="small">LLM</el-tag>
                      <el-tag v-else-if="field.source === 'rule'" type="success" size="small">规则</el-tag>
                    </div>
                  </div>
                </div>
              </div>
            </el-card>
          </el-col>
        </el-row>
      </div>

      <!-- 关联检索 -->
      <div v-if="activeTab === 'retrieval'" class="tab-content">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-card shadow="never" class="input-card">
              <template #header>
                <div class="card-header">
                  <span>跨文档关联检索</span>
                  <el-tag type="info" size="small">基于知识图谱的关联发现</el-tag>
                </div>
              </template>
              <el-tabs v-model="retrievalMode">
                <el-tab-pane label="关联文档" name="related">
                  <el-input v-model="retrievalForm.documentId" placeholder="输入文档ID" />
                  <div class="form-actions">
                    <el-input-number v-model="retrievalForm.maxHops" :min="1" :max="5" label="最大跳数" style="width: 140px; margin-right: 12px" />
                    <el-button type="primary" @click="findRelatedDocs" :loading="retrievalLoading" :disabled="!retrievalForm.documentId.trim()">
                      查找关联
                    </el-button>
                  </div>
                </el-tab-pane>
                <el-tab-pane label="联合问答" name="query">
                  <el-input v-model="retrievalForm.query" type="textarea" :rows="3" placeholder="输入跨文档查询问题，如：对比A供应商和B供应商的报价差异" />
                  <div class="form-actions">
                    <el-button type="primary" @click="multiDocQuery" :loading="retrievalLoading" :disabled="!retrievalForm.query.trim()">
                      联合查询
                    </el-button>
                  </div>
                </el-tab-pane>
                <el-tab-pane label="实体关系" name="entity">
                  <el-input v-model="retrievalForm.entityName" placeholder="输入实体名称" />
                  <div class="form-actions">
                    <el-input-number v-model="retrievalForm.maxDepth" :min="1" :max="4" label="展开深度" style="width: 140px; margin-right: 12px" />
                    <el-button type="primary" @click="getEntityRelations" :loading="retrievalLoading" :disabled="!retrievalForm.entityName.trim()">
                      查询关系
                    </el-button>
                  </div>
                </el-tab-pane>
              </el-tabs>
            </el-card>
          </el-col>

          <el-col :span="12">
            <el-card v-if="retrievalResult" shadow="never" class="result-card">
              <template #header>
                <div class="card-header">
                  <span>检索结果</span>
                </div>
              </template>
              <div v-if="retrievalMode === 'related' && retrievalResult.related_documents">
                <div v-if="retrievalResult.related_documents.length === 0" class="empty-result">
                  未找到关联文档
                </div>
                <div v-for="(doc, idx) in retrievalResult.related_documents" :key="idx" class="related-doc-item">
                  <div class="related-doc-header">
                    <span>文档: {{ doc.document_id }}</span>
                    <el-tag type="primary" size="small">关联度: {{ (doc.strength * 100).toFixed(1) }}%</el-tag>
                  </div>
                  <div class="related-doc-meta">
                    <span>关系类型: {{ doc.relation_type }}</span>
                    <span>跳数: {{ doc.paths.length > 0 ? doc.paths[0].hops : '-' }}</span>
                  </div>
                </div>
              </div>
              <div v-if="retrievalMode === 'query' && retrievalResult.answer">
                <h4>联合回答</h4>
                <div class="answer-text">{{ retrievalResult.answer }}</div>
                <el-divider />
                <h4>关联文档</h4>
                <div v-for="(doc, idx) in retrievalResult.related_documents" :key="idx" class="related-doc-item">
                  <span>文档: {{ doc.document_id }}</span>
                  <el-tag size="small">相关度: {{ doc.relevance_score }}</el-tag>
                </div>
              </div>
              <div v-if="retrievalMode === 'entity' && retrievalResult.nodes">
                <div class="entity-summary">
                  <el-row :gutter="8">
                    <el-col :span="12">
                      <div class="stat-item">
                        <div class="stat-value">{{ retrievalResult.node_count }}</div>
                        <div class="stat-label">关联实体</div>
                      </div>
                    </el-col>
                    <el-col :span="12">
                      <div class="stat-item">
                        <div class="stat-value">{{ retrievalResult.edge_count }}</div>
                        <div class="stat-label">关联关系</div>
                      </div>
                    </el-col>
                  </el-row>
                </div>
                <el-divider />
                <h4>关联关系</h4>
                <div v-for="(edge, idx) in retrievalResult.edges" :key="idx" class="edge-item">
                  <span>{{ edge.source }}</span>
                  <el-tag size="small" type="info">{{ edge.relation }}</el-tag>
                  <span>{{ edge.target }}</span>
                </div>
              </div>
            </el-card>
          </el-col>
        </el-row>
      </div>

      <!-- 有效期管理 -->
      <div v-if="activeTab === 'lifecycle'" class="tab-content">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-card shadow="never" class="input-card">
              <template #header>
                <div class="card-header">
                  <span>有效期管理</span>
                  <el-tag type="info" size="small">自动识别合同/证照/政策有效期</el-tag>
                </div>
              </template>
              <el-tabs v-model="lifecycleMode">
                <el-tab-pane label="有效期识别" name="detect">
                  <el-form label-width="80px" size="default">
                    <el-form-item label="文档类型">
                      <el-select v-model="lifecycleForm.docType" placeholder="自动检测" clearable style="width: 100%">
                        <el-option v-for="dt in expiryDocTypes" :key="dt.key" :label="dt.name" :value="dt.key" />
                      </el-select>
                    </el-form-item>
                    <el-form-item label="签署日期">
                      <el-date-picker v-model="lifecycleForm.signDate" type="date" placeholder="可选" value-format="YYYY-MM-DD" style="width: 100%" />
                    </el-form-item>
                  </el-form>
                  <el-input v-model="lifecycleForm.text" type="textarea" :rows="6" placeholder="请输入文档内容，包含有效期信息..." />
                  <div class="form-actions">
                    <el-button type="primary" @click="detectExpiry" :loading="lifecycleLoading" :disabled="!lifecycleForm.text.trim()">
                      识别有效期
                    </el-button>
                  </div>
                </el-tab-pane>
                <el-tab-pane label="到期提醒" name="reminders">
                  <div v-for="(doc, index) in reminderForm.documents" :key="index" class="doc-input-item">
                    <div class="doc-input-header">
                      <span>文档 {{ index + 1 }}</span>
                      <el-button type="danger" size="small" text @click="removeReminderDoc(index)" :disabled="reminderForm.documents.length <= 1">
                        删除
                      </el-button>
                    </div>
                    <el-input v-model="doc.doc_name" placeholder="文档名称" style="margin-bottom: 4px" />
                    <el-input v-model="doc.text" type="textarea" :rows="3" placeholder="文档内容" />
                  </div>
                  <div class="form-actions">
                    <el-button @click="addReminderDoc">添加文档</el-button>
                    <el-button type="primary" @click="generateReminders" :loading="lifecycleLoading">
                      生成提醒
                    </el-button>
                  </div>
                </el-tab-pane>
              </el-tabs>
            </el-card>
          </el-col>

          <el-col :span="12">
            <el-card v-if="lifecycleResult" shadow="never" class="result-card">
              <template #header>
                <div class="card-header">
                  <span>有效期分析结果</span>
                </div>
              </template>
              <div v-if="lifecycleMode === 'detect'">
                <div class="expiry-info">
                  <el-descriptions :column="2" border size="small">
                    <el-descriptions-item label="有效期类型">{{ lifecycleResult.expiry_type || '未识别' }}</el-descriptions-item>
                    <el-descriptions-item label="文档类型">{{ lifecycleResult.doc_type || '未识别' }}</el-descriptions-item>
                    <el-descriptions-item label="起始日期">{{ lifecycleResult.start_date || '-' }}</el-descriptions-item>
                    <el-descriptions-item label="截止日期">{{ lifecycleResult.expiry_date || '-' }}</el-descriptions-item>
                    <el-descriptions-item label="剩余天数">
                      <el-tag v-if="lifecycleResult.remaining_days !== undefined" :type="expiryStatusType(lifecycleResult.status)" size="small">
                        {{ lifecycleResult.remaining_days }}天
                      </el-tag>
                      <span v-else>-</span>
                    </el-descriptions-item>
                    <el-descriptions-item label="状态">
                      <el-tag v-if="lifecycleResult.status" :type="expiryStatusType(lifecycleResult.status)" size="small">
                        {{ expiryStatusLabel(lifecycleResult.status) }}
                      </el-tag>
                      <span v-else>-</span>
                    </el-descriptions-item>
                  </el-descriptions>
                </div>
              </div>
              <div v-if="lifecycleMode === 'reminders' && lifecycleResult.reminders">
                <div class="reminder-summary">
                  <el-row :gutter="8">
                    <el-col :span="6">
                      <div class="stat-item danger">
                        <div class="stat-value">{{ lifecycleResult.expired_count || 0 }}</div>
                        <div class="stat-label">已过期</div>
                      </div>
                    </el-col>
                    <el-col :span="6">
                      <div class="stat-item warning">
                        <div class="stat-value">{{ lifecycleResult.urgent_count || 0 }}</div>
                        <div class="stat-label">紧急</div>
                      </div>
                    </el-col>
                    <el-col :span="6">
                      <div class="stat-item">
                        <div class="stat-value">{{ lifecycleResult.warning_count || 0 }}</div>
                        <div class="stat-label">预警</div>
                      </div>
                    </el-col>
                    <el-col :span="6">
                      <div class="stat-item success">
                        <div class="stat-value">{{ lifecycleResult.normal_count || 0 }}</div>
                        <div class="stat-label">正常</div>
                      </div>
                    </el-col>
                  </el-row>
                </div>
                <el-divider />
                <div v-for="(rem, idx) in lifecycleResult.reminders" :key="idx" class="reminder-item">
                  <el-alert :title="rem.message" :type="reminderAlertType(rem.urgency)" :closable="false" style="margin-bottom: 8px">
                    <template #default>
                      <div>文档: {{ rem.doc_name }} | 类型: {{ rem.doc_type_name }} | 到期: {{ rem.expiry_date }}</div>
                    </template>
                  </el-alert>
                </div>
              </div>
            </el-card>
          </el-col>
        </el-row>
      </div>

      <!-- 审批工作流 -->
      <div v-if="activeTab === 'approval'" class="tab-content">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-card shadow="never" class="input-card">
              <template #header>
                <div class="card-header">
                  <span>审批工作流</span>
                  <el-tag type="info" size="small">支持串行/并行/条件分支审批</el-tag>
                </div>
              </template>
              <el-tabs v-model="approvalMode">
                <el-tab-pane label="发起审批" name="start">
                  <el-form label-width="80px" size="default">
                    <el-form-item label="审批流程">
                      <el-select v-model="approvalForm.flowId" placeholder="选择审批流程" style="width: 100%">
                        <el-option v-for="f in approvalFlows" :key="f.flow_id" :label="f.name" :value="f.flow_id" />
                      </el-select>
                    </el-form-item>
                    <el-form-item label="文档ID">
                      <el-input v-model="approvalForm.documentId" placeholder="关联文档ID" />
                    </el-form-item>
                    <el-form-item label="文档名称">
                      <el-input v-model="approvalForm.documentName" placeholder="文档名称" />
                    </el-form-item>
                    <el-form-item label="发起人">
                      <el-input v-model="approvalForm.initiatorName" placeholder="发起人姓名" />
                    </el-form-item>
                    <el-form-item label="备注">
                      <el-input v-model="approvalForm.comment" type="textarea" :rows="2" placeholder="发起备注" />
                    </el-form-item>
                  </el-form>
                  <div class="form-actions">
                    <el-button type="primary" @click="startApproval" :loading="approvalLoading" :disabled="!approvalForm.flowId || !approvalForm.documentId">
                      发起审批
                    </el-button>
                  </div>
                </el-tab-pane>
                <el-tab-pane label="审批操作" name="action">
                  <el-form label-width="80px" size="default">
                    <el-form-item label="实例ID">
                      <el-input v-model="actionForm.instanceId" placeholder="审批实例ID" />
                    </el-form-item>
                    <el-form-item label="步骤ID">
                      <el-input v-model="actionForm.stepId" placeholder="当前步骤ID" />
                    </el-form-item>
                    <el-form-item label="审批操作">
                      <el-select v-model="actionForm.action" style="width: 100%">
                        <el-option label="通过" value="approve" />
                        <el-option label="驳回" value="reject" />
                        <el-option label="转审" value="transfer" />
                        <el-option label="加签" value="add_signer" />
                      </el-select>
                    </el-form-item>
                    <el-form-item label="审批人">
                      <el-input v-model="actionForm.approverName" placeholder="审批人姓名" />
                    </el-form-item>
                    <el-form-item label="审批意见">
                      <el-input v-model="actionForm.comment" type="textarea" :rows="2" placeholder="审批意见" />
                    </el-form-item>
                    <el-form-item v-if="actionForm.action === 'transfer' || actionForm.action === 'add_signer'" label="目标用户">
                      <el-input v-model="actionForm.transferTo" placeholder="目标用户ID" />
                    </el-form-item>
                  </el-form>
                  <div class="form-actions">
                    <el-button type="primary" @click="processAction" :loading="approvalLoading" :disabled="!actionForm.instanceId || !actionForm.stepId">
                      提交操作
                    </el-button>
                  </div>
                </el-tab-pane>
                <el-tab-pane label="待审批" name="pending">
                  <el-form label-width="80px" size="default">
                    <el-form-item label="审批人ID">
                      <el-input v-model="pendingForm.approverId" placeholder="输入审批人ID" />
                    </el-form-item>
                  </el-form>
                  <div class="form-actions">
                    <el-button type="primary" @click="getPendingApprovals" :loading="approvalLoading" :disabled="!pendingForm.approverId">
                      查询待审批
                    </el-button>
                  </div>
                </el-tab-pane>
              </el-tabs>
            </el-card>
          </el-col>

          <el-col :span="12">
            <el-card v-if="approvalResult" shadow="never" class="result-card">
              <template #header>
                <div class="card-header">
                  <span>审批结果</span>
                </div>
              </template>
              <div v-if="approvalMode === 'start' && approvalResult.instance_id">
                <el-descriptions :column="2" border size="small">
                  <el-descriptions-item label="实例ID">{{ approvalResult.instance_id }}</el-descriptions-item>
                  <el-descriptions-item label="流程名称">{{ approvalResult.flow_name }}</el-descriptions-item>
                  <el-descriptions-item label="流程类型">{{ approvalResult.flow_type }}</el-descriptions-item>
                  <el-descriptions-item label="状态">
                    <el-tag :type="approvalStatusType(approvalResult.status)" size="small">{{ approvalResult.status }}</el-tag>
                  </el-descriptions-item>
                  <el-descriptions-item label="文档">{{ approvalResult.document_name }}</el-descriptions-item>
                  <el-descriptions-item label="发起人">{{ approvalResult.initiator_name }}</el-descriptions-item>
                </el-descriptions>
                <el-divider />
                <h4>审批步骤</h4>
                <el-steps :active="approvalResult.current_step_index + 1" align-center>
                  <el-step v-for="(step, idx) in approvalResult.steps" :key="idx"
                    :title="step.name"
                    :description="stepStatusDesc(step.status)"
                    :status="stepStepStatus(step.status)"
                  />
                </el-steps>
              </div>
              <div v-if="approvalMode === 'action' && approvalResult.message">
                <el-result :icon="approvalResult.status === 'success' ? 'success' : 'error'" :title="approvalResult.message" />
              </div>
              <div v-if="approvalMode === 'pending' && approvalResult.data">
                <div v-if="approvalResult.data.length === 0" class="empty-result">暂无待审批项</div>
                <div v-for="(item, idx) in approvalResult.data" :key="idx" class="pending-item">
                  <div class="pending-header">
                    <span>{{ item.flow_name }}</span>
                    <el-tag size="small">{{ item.step_name }}</el-tag>
                  </div>
                  <div class="pending-meta">
                    <span>文档: {{ item.document_name }}</span>
                    <span>发起人: {{ item.initiator_name }}</span>
                  </div>
                </div>
              </div>
            </el-card>
          </el-col>
        </el-row>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { collaborationApi } from '../api/index.js'

const activeTab = ref('integrate')

function onTabChange() {
}

// ===== 文档整合 =====
const templateTypes = ref([])
const integrateForm = reactive({
  templateType: '',
  documents: [{ text: '', filename: '', file_type: 'txt' }],
})
const integrateLoading = ref(false)
const integrateResult = ref(null)

const canIntegrate = computed(() => integrateForm.documents.some(d => d.text.trim()))

function addIntegrateDoc() {
  integrateForm.documents.push({ text: '', filename: '', file_type: 'txt' })
}

function removeIntegrateDoc(index) {
  integrateForm.documents.splice(index, 1)
}

async function loadTemplateTypes() {
  try {
    const res = await collaborationApi.getTemplates()
    templateTypes.value = res.data || []
  } catch (e) { /* ignore */ }
}

async function integrateDocuments() {
  integrateLoading.value = true
  integrateResult.value = null
  try {
    const docs = integrateForm.documents.map(d => ({
      text: d.text,
      filename: d.filename || `document_${Date.now()}`,
      file_type: d.file_type,
    }))
    const res = await collaborationApi.integrateDocuments({
      documents: docs,
      template_type: integrateForm.templateType || undefined,
    })
    integrateResult.value = res.data
  } catch (e) {
    console.error('整合失败:', e)
  } finally {
    integrateLoading.value = false
  }
}

// ===== 关联检索 =====
const retrievalMode = ref('related')
const retrievalForm = reactive({
  documentId: '',
  query: '',
  entityName: '',
  maxHops: 3,
  maxDepth: 2,
})
const retrievalLoading = ref(false)
const retrievalResult = ref(null)

async function findRelatedDocs() {
  retrievalLoading.value = true
  retrievalResult.value = null
  try {
    const res = await collaborationApi.findRelatedDocs({
      document_id: retrievalForm.documentId,
      max_hops: retrievalForm.maxHops,
    })
    retrievalResult.value = res.data
  } catch (e) {
    console.error('关联检索失败:', e)
  } finally {
    retrievalLoading.value = false
  }
}

async function multiDocQuery() {
  retrievalLoading.value = true
  retrievalResult.value = null
  try {
    const res = await collaborationApi.multiDocQuery({ query: retrievalForm.query })
    retrievalResult.value = res.data
  } catch (e) {
    console.error('联合查询失败:', e)
  } finally {
    retrievalLoading.value = false
  }
}

async function getEntityRelations() {
  retrievalLoading.value = true
  retrievalResult.value = null
  try {
    const res = await collaborationApi.getEntityRelations({
      entity_name: retrievalForm.entityName,
      max_depth: retrievalForm.maxDepth,
    })
    retrievalResult.value = res.data
  } catch (e) {
    console.error('实体关系查询失败:', e)
  } finally {
    retrievalLoading.value = false
  }
}

// ===== 有效期管理 =====
const lifecycleMode = ref('detect')
const expiryDocTypes = ref([])
const lifecycleForm = reactive({ text: '', docType: '', signDate: '' })
const reminderForm = reactive({
  documents: [{ doc_name: '', doc_type: 'contract', text: '' }],
})
const lifecycleLoading = ref(false)
const lifecycleResult = ref(null)

function addReminderDoc() {
  reminderForm.documents.push({ doc_name: '', doc_type: 'contract', text: '' })
}

function removeReminderDoc(index) {
  reminderForm.documents.splice(index, 1)
}

async function loadExpiryDocTypes() {
  try {
    const res = await collaborationApi.getExpiryDocTypes()
    expiryDocTypes.value = res.data || []
  } catch (e) { /* ignore */ }
}

async function detectExpiry() {
  lifecycleLoading.value = true
  lifecycleResult.value = null
  try {
    const res = await collaborationApi.detectExpiry({
      text: lifecycleForm.text,
      doc_type: lifecycleForm.docType || undefined,
      sign_date: lifecycleForm.signDate || undefined,
    })
    lifecycleResult.value = res.data
  } catch (e) {
    console.error('有效期识别失败:', e)
  } finally {
    lifecycleLoading.value = false
  }
}

async function generateReminders() {
  lifecycleLoading.value = true
  lifecycleResult.value = null
  try {
    const res = await collaborationApi.generateReminders({
      documents: reminderForm.documents,
    })
    lifecycleResult.value = res.data
  } catch (e) {
    console.error('提醒生成失败:', e)
  } finally {
    lifecycleLoading.value = false
  }
}

function expiryStatusType(status) {
  const map = { expired: 'danger', critical: 'danger', expiring_soon: 'warning', warning: 'warning', active: 'success' }
  return map[status] || 'info'
}

function expiryStatusLabel(status) {
  const map = { expired: '已过期', critical: '即将到期', expiring_soon: '即将到期', warning: '预警', active: '有效' }
  return map[status] || status
}

function reminderAlertType(urgency) {
  const map = { expired: 'error', urgent: 'error', warning: 'warning', normal: 'info' }
  return map[urgency] || 'info'
}

// ===== 审批工作流 =====
const approvalMode = ref('start')
const approvalFlows = ref([])
const approvalForm = reactive({
  flowId: '',
  documentId: '',
  documentName: '',
  initiatorName: '',
  comment: '',
})
const actionForm = reactive({
  instanceId: '',
  stepId: '',
  action: 'approve',
  approverName: '',
  comment: '',
  transferTo: '',
})
const pendingForm = reactive({ approverId: '' })
const approvalLoading = ref(false)
const approvalResult = ref(null)

async function loadApprovalFlows() {
  try {
    const res = await collaborationApi.getApprovalFlows()
    approvalFlows.value = res.data || []
  } catch (e) { /* ignore */ }
}

async function startApproval() {
  approvalLoading.value = true
  approvalResult.value = null
  try {
    const res = await collaborationApi.startApproval({
      flow_id: approvalForm.flowId,
      document_id: approvalForm.documentId,
      document_name: approvalForm.documentName,
      initiator_name: approvalForm.initiatorName,
      comment: approvalForm.comment,
    })
    approvalResult.value = res.data
  } catch (e) {
    console.error('发起审批失败:', e)
  } finally {
    approvalLoading.value = false
  }
}

async function processAction() {
  approvalLoading.value = true
  approvalResult.value = null
  try {
    const res = await collaborationApi.processApprovalAction({
      instance_id: actionForm.instanceId,
      step_id: actionForm.stepId,
      action: actionForm.action,
      approver_id: actionForm.approverName,
      approver_name: actionForm.approverName,
      comment: actionForm.comment,
      transfer_to: actionForm.transferTo || undefined,
    })
    approvalResult.value = res.data
  } catch (e) {
    console.error('审批操作失败:', e)
  } finally {
    approvalLoading.value = false
  }
}

async function getPendingApprovals() {
  approvalLoading.value = true
  approvalResult.value = null
  try {
    const res = await collaborationApi.getPendingApprovals({ approver_id: pendingForm.approverId })
    approvalResult.value = { data: res.data || [] }
  } catch (e) {
    console.error('查询待审批失败:', e)
  } finally {
    approvalLoading.value = false
  }
}

function approvalStatusType(status) {
  const map = { in_progress: 'primary', approved: 'success', rejected: 'danger', cancelled: 'info', timeout: 'warning' }
  return map[status] || 'info'
}

function stepStatusDesc(status) {
  const map = { pending: '待审批', active: '审批中', approved: '已通过', rejected: '已驳回', skipped: '已跳过', transferred: '已转审' }
  return map[status] || status
}

function stepStepStatus(status) {
  const map = { pending: 'wait', active: 'process', approved: 'finish', rejected: 'error', skipped: 'wait', transferred: 'finish' }
  return map[status] || 'wait'
}

onMounted(() => {
  loadTemplateTypes()
  loadExpiryDocTypes()
  loadApprovalFlows()
})
</script>

<style scoped>
.collaboration-container {
  padding: 20px;
  height: 100%;
  overflow-y: auto;
}

.collaboration-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
}

.collaboration-header h2 {
  margin: 0;
  font-size: 20px;
  color: var(--el-text-color-primary);
}

.collaboration-body {
  min-height: 600px;
}

.input-card,
.result-card {
  margin-bottom: 16px;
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
  gap: 8px;
}

.doc-input-item {
  margin-bottom: 12px;
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
}

.doc-input-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  font-size: 14px;
  font-weight: 500;
}

.stat-item {
  text-align: center;
  padding: 8px;
}

.stat-value {
  font-size: 24px;
  font-weight: 600;
  color: var(--el-color-primary);
}

.stat-item.danger .stat-value { color: var(--el-color-danger); }
.stat-item.warning .stat-value { color: var(--el-color-warning); }
.stat-item.success .stat-value { color: var(--el-color-success); }

.stat-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-top: 4px;
}

.extraction-item {
  padding: 8px 0;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.extraction-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
  font-weight: 500;
}

.extraction-fields {
  padding-left: 12px;
}

.field-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 2px;
  font-size: 13px;
}

.field-label {
  color: var(--el-text-color-secondary);
  min-width: 80px;
}

.field-value {
  color: var(--el-text-color-primary);
}

.field-value.not-found {
  color: var(--el-text-color-placeholder);
  font-style: italic;
}

.conflict-section h4,
.extraction-section h4 {
  margin: 8px 0;
  font-size: 14px;
  color: var(--el-text-color-primary);
}

.related-doc-item,
.pending-item {
  padding: 8px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
  margin-bottom: 8px;
}

.related-doc-header,
.pending-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
  font-weight: 500;
}

.related-doc-meta,
.pending-meta {
  display: flex;
  gap: 16px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.edge-item {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
  font-size: 13px;
}

.answer-text {
  padding: 12px;
  background: var(--el-fill-color-light);
  border-radius: 4px;
  line-height: 1.6;
  font-size: 14px;
}

.empty-result {
  text-align: center;
  color: var(--el-text-color-secondary);
  padding: 20px;
}

.reminder-item {
  margin-bottom: 4px;
}

.entity-summary {
  margin-bottom: 8px;
}

.expiry-info {
  margin-bottom: 8px;
}
</style>
