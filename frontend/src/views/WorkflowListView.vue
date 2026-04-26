<template>
  <div class="workflow-list">
    <div class="page-header">
      <h2>{{ t('workflow.title') }}</h2>
      <el-button type="primary" :icon="Plus" @click="createWorkflow">{{ t('workflow.create') }}</el-button>
    </div>

    <el-table :data="workflows" stripe v-loading="loading">
      <el-table-column prop="name" :label="t('common.name')" min-width="180" />
      <el-table-column prop="description" :label="t('common.description')" min-width="200" show-overflow-tooltip />
      <el-table-column prop="version" :label="t('workflow.version')" width="80" align="center" />
      <el-table-column prop="is_active" :label="t('common.status')" width="80" align="center">
        <template #default="{ row }">
          <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
            {{ row.is_active ? t('common.active') : t('common.inactive') }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="updated_at" :label="t('workflow.updateTime')" width="180">
        <template #default="{ row }">
          {{ formatDate(row.updated_at) }}
        </template>
      </el-table-column>
      <el-table-column :label="t('common.actions')" width="200" fixed="right">
        <template #default="{ row }">
          <el-button text type="primary" @click="editWorkflow(row)">{{ t('common.edit') }}</el-button>
          <el-button text type="success" @click="runWorkflow(row)">{{ t('workflow.execute') }}</el-button>
          <el-button text type="danger" @click="deleteWorkflow(row)">{{ t('common.delete') }}</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-pagination
      v-if="total > perPage"
      v-model:current-page="currentPage"
      :page-size="perPage"
      :total="total"
      layout="prev, pager, next"
      class="pagination"
      @current-change="loadWorkflows"
    />

    <el-dialog v-model="executionInputDialogVisible" :title="t('workflow.executionParams')" width="500px">
      <el-form label-position="top">
        <el-form-item :label="t('workflow.inputParams')">
          <el-input
            v-model="executionInputText"
            type="textarea"
            :rows="6"
            :placeholder="t('workflow.inputParamsPlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="executionInputDialogVisible = false">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" @click="confirmRunWorkflow" :loading="executing">{{ t('workflow.confirmExecute') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="resultDialogVisible" :title="t('workflow.executionResult')" width="650px">
      <div v-if="executionResult">
        <el-descriptions :column="1" border>
          <el-descriptions-item :label="t('common.status')">
            <el-tag :type="executionResult.status === 'success' ? 'success' : 'danger'">
              {{ executionResult.status === 'success' ? t('workflow.executionSuccess') : t('workflow.executionFailed') }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item v-if="executionResult.error" :label="t('common.failed')">
            {{ executionResult.error }}
          </el-descriptions-item>
        </el-descriptions>
        <div v-if="executionResult.output && Object.keys(executionResult.output).length" class="result-section">
          <h4>{{ t('workflow.outputResult') }}</h4>
          <pre class="result-json">{{ JSON.stringify(executionResult.output, null, 2) }}</pre>
        </div>
        <div v-if="executionResult.log?.length" class="result-section">
          <h4>{{ t('workflow.executionLog') }}</h4>
          <el-timeline>
            <el-timeline-item
              v-for="log in executionResult.log"
              :key="log.node_id"
              :type="log.status === 'success' ? 'success' : 'danger'"
              :timestamp="log.elapsed_ms + 'ms'"
            >
              {{ log.node_type }} ({{ log.node_id }}) - {{ log.status }}
            </el-timeline-item>
          </el-timeline>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Plus } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import api from '../api'

const router = useRouter()
const { t } = useI18n()
const workflows = ref([])
const loading = ref(false)
const currentPage = ref(1)
const perPage = ref(20)
const total = ref(0)
const executing = ref(false)
const executionInputDialogVisible = ref(false)
const executionInputText = ref('{}')
const pendingWorkflowId = ref(null)
const resultDialogVisible = ref(false)
const executionResult = ref(null)

onMounted(() => {
  loadWorkflows()
})

async function loadWorkflows() {
  loading.value = true
  try {
    const res = await api.get('/workflows', {
      params: { page: currentPage.value, per_page: perPage.value },
    })
    if (res.code === 200) {
      workflows.value = res.data.workflows
      total.value = res.data.total
    }
  } catch (e) {
    console.error('Failed to load workflows:', e)
  } finally {
    loading.value = false
  }
}

function createWorkflow() {
  router.push('/workflow/editor')
}

function editWorkflow(row) {
  router.push(`/workflow/editor/${row.id}`)
}

async function runWorkflow(row) {
  pendingWorkflowId.value = row.id
  executionInputText.value = '{}'
  executionInputDialogVisible.value = true
}

async function confirmRunWorkflow() {
  let input = {}
  try {
    input = JSON.parse(executionInputText.value || '{}')
  } catch {
    ElMessage.error(t('workflow.invalidJSON'))
    return
  }
  executionInputDialogVisible.value = false
  executing.value = true
  try {
    const res = await api.post(`/workflows/${pendingWorkflowId.value}/execute`, { input })
    if (res.code === 200) {
      executionResult.value = res.data
      resultDialogVisible.value = true
    }
  } catch (e) {
    ElMessage.error(t('workflow.executeFailed') + ': ' + (e.message || ''))
  } finally {
    executing.value = false
  }
}

async function deleteWorkflow(row) {
  try {
    await ElMessageBox.confirm(t('workflow.confirmDelete') + ` "${row.name}"？`, t('common.confirm'), {
      type: 'warning',
    })
    await api.delete(`/workflows/${row.id}`)
    ElMessage.success(t('workflow.deleteSuccess'))
    loadWorkflows()
  } catch {
    // cancelled
  }
}

function formatDate(dateStr) {
  if (!dateStr) return ''
  return new Date(dateStr).toLocaleString('zh-CN')
}
</script>

<style scoped>
.workflow-list {
  padding: 20px;
}
.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}
.page-header h2 {
  font-size: 18px;
  color: #303133;
  margin: 0;
}
.pagination {
  margin-top: 16px;
  justify-content: flex-end;
}
.result-section {
  margin-top: 16px;
}
.result-section h4 {
  margin: 0 0 8px;
  font-size: 14px;
  color: #303133;
}
.result-json {
  background: #f5f7fa;
  border: 1px solid #e4e7ed;
  border-radius: 4px;
  padding: 12px;
  font-size: 12px;
  max-height: 300px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
