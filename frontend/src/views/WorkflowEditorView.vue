<template>
  <div class="workflow-editor">
    <div class="workflow-header">
      <div class="header-left">
        <el-button @click="$router.push('/workflow')" :icon="ArrowLeft" text>{{ t('workflow.backToList') }}</el-button>
        <el-input
          v-model="workflowName"
          class="workflow-name-input"
          :placeholder="t('workflow.namePlaceholder')"
          @blur="saveWorkflow"
        />
      </div>
      <div class="header-right">
        <el-button @click="saveWorkflow" :icon="Check" type="primary" :loading="saving">{{ t('workflow.save') }}</el-button>
        <el-button @click="executeWorkflow" :icon="VideoPlay" type="success" :loading="executing">{{ t('workflow.execute') }}</el-button>
      </div>
    </div>

    <div class="workflow-body">
      <div class="node-panel">
        <div class="panel-title">{{ t('workflow.nodeTypes') }}</div>
        <div
          v-for="nodeType in nodeTypes"
          :key="nodeType.type"
          class="node-item"
          :class="nodeType.category"
          draggable="true"
          @dragstart="onDragStart($event, nodeType)"
        >
          <div class="node-icon">{{ categoryIcons[nodeType.category] }}</div>
          <div class="node-info">
            <div class="node-label">{{ nodeType.label }}</div>
            <div class="node-desc">{{ nodeType.description }}</div>
          </div>
        </div>
      </div>

      <div
        class="flow-canvas"
        @drop="onDrop"
        @dragover="onDragOver"
      >
        <VueFlow
          v-model:nodes="nodes"
          v-model:edges="edges"
          :default-viewport="{ zoom: 1, x: 0, y: 0 }"
          :min-zoom="0.3"
          :max-zoom="2"
          fit-view-on-init
          @connect="onConnect"
          @node-double-click="onNodeDoubleClick"
        >
          <Background :gap="16" />
          <Controls />
          <MiniMap />

          <template #node-start="startNodeProps">
            <StartNode :data="startNodeProps.data" />
          </template>
          <template #node-end="endNodeProps">
            <EndNode :data="endNodeProps.data" />
          </template>
          <template #node-llm="llmNodeProps">
            <LLMNode :data="llmNodeProps.data" />
          </template>
          <template #node-retrieval="retrievalNodeProps">
            <RetrievalNode :data="retrievalNodeProps.data" />
          </template>
          <template #node-condition="conditionNodeProps">
            <ConditionNode :data="conditionNodeProps.data" />
          </template>
          <template #node-transform="transformNodeProps">
            <TransformNode :data="transformNodeProps.data" />
          </template>
        </VueFlow>
      </div>
    </div>

    <el-drawer
      v-model="nodeConfigVisible"
      :title="t('workflow.configTitle') + ': ' + (selectedNode?.data?.label || selectedNode?.type)"
      direction="rtl"
      size="400px"
    >
      <NodeConfigPanel
        v-if="selectedNode"
        :node="selectedNode"
        @update="onNodeConfigUpdate"
      />
    </el-drawer>

    <el-dialog v-model="executionResultVisible" :title="t('workflow.executionResult')" width="600px">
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

        <div v-if="executionResult.output" class="result-section">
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

    <el-dialog v-model="executionInputDialogVisible" :title="t('workflow.executionParams')" width="500px" @close="onExecutionInputCancel">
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
        <el-button @click="onExecutionInputCancel">{{ t('common.cancel') }}</el-button>
        <el-button type="primary" @click="onExecutionInputConfirm" :loading="executing">{{ t('workflow.confirmExecute') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted, computed } from 'vue'
import { useRoute } from 'vue-router'
import { VueFlow, useVueFlow } from '@vue-flow/core'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import { MiniMap } from '@vue-flow/minimap'
import '@vue-flow/core/dist/style.css'
import '@vue-flow/core/dist/theme-default.css'
import '@vue-flow/controls/dist/style.css'
import '@vue-flow/minimap/dist/style.css'
import { ArrowLeft, Check, VideoPlay } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import api from '../api'
import StartNode from '../components/workflow/StartNode.vue'
import EndNode from '../components/workflow/EndNode.vue'
import LLMNode from '../components/workflow/LLMNode.vue'
import RetrievalNode from '../components/workflow/RetrievalNode.vue'
import ConditionNode from '../components/workflow/ConditionNode.vue'
import TransformNode from '../components/workflow/TransformNode.vue'
import NodeConfigPanel from '../components/workflow/NodeConfigPanel.vue'

const route = useRoute()
const { t } = useI18n()
const { addNodes, addEdges, project } = useVueFlow()

const workflowName = ref('未命名工作流')
const workflowId = ref(route.params.id || null)
const saving = ref(false)
const executing = ref(false)
const nodes = ref([])
const edges = ref([])
const nodeTypes = ref([])
const nodeConfigVisible = ref(false)
const selectedNode = ref(null)
const executionResultVisible = ref(false)
const executionResult = ref(null)
const executionInputDialogVisible = ref(false)
const executionInputText = ref('{}')

const categoryIcons = {
  flow: '🔄',
  ai: '🤖',
  retrieval: '📚',
  logic: '🔀',
  utility: '🔧',
}

const categoryColors = {
  flow: '#67c23a',
  ai: '#409eff',
  retrieval: '#e6a23c',
  logic: '#f56c6c',
  utility: '#909399',
}

onMounted(async () => {
  await loadNodeTypes()
  if (workflowId.value) {
    await loadWorkflow(workflowId.value)
  } else {
    nodes.value = [
      {
        id: 'start-1',
        type: 'start',
        position: { x: 250, y: 50 },
        data: { label: '开始' },
      },
      {
        id: 'end-1',
        type: 'end',
        position: { x: 250, y: 400 },
        data: { label: '结束' },
      },
    ]
  }
})

async function loadNodeTypes() {
  try {
    const res = await api.get('/workflows/node-types')
    if (res.code === 200) {
      nodeTypes.value = res.data
    }
  } catch (e) {
    console.error('Failed to load node types:', e)
  }
}

async function loadWorkflow(id) {
  try {
    const res = await api.get(`/workflows/${id}`)
    if (res.code === 200) {
      const data = res.data
      workflowName.value = data.name
      const graphData = data.graph_data || {}
      nodes.value = graphData.nodes || []
      edges.value = graphData.edges || []
    }
  } catch (e) {
    console.error('Failed to load workflow:', e)
  }
}

async function saveWorkflow() {
  saving.value = true
  try {
    const payload = {
      name: workflowName.value,
      graph_data: { nodes: nodes.value, edges: edges.value },
    }

    if (workflowId.value) {
      await api.put(`/workflows/${workflowId.value}`, payload)
    } else {
      const res = await api.post('/workflows', payload)
      if (res.code === 200) {
        workflowId.value = res.data.id
      }
    }
    ElMessage.success(t('workflow.saveSuccess'))
  } catch (e) {
    ElMessage.error(t('workflow.saveFailed') + ': ' + (e.message || ''))
  } finally {
    saving.value = false
  }
}

async function executeWorkflow() {
  if (!workflowId.value) {
    ElMessage.warning(t('workflow.saveFirst'))
    return
  }
  executionInputText.value = '{}'
  executionInputDialogVisible.value = true
}

function onExecutionInputCancel() {
  executionInputDialogVisible.value = false
}

async function onExecutionInputConfirm() {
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
    const res = await api.post(`/workflows/${workflowId.value}/execute`, { input })
    if (res.code === 200) {
      executionResult.value = res.data
      executionResultVisible.value = true
    }
  } catch (e) {
    ElMessage.error(t('workflow.executeFailed') + ': ' + (e.message || ''))
  } finally {
    executing.value = false
  }
}

let nodeIdCounter = 0
function generateNodeId(type) {
  nodeIdCounter++
  return `${type}-${Date.now()}-${nodeIdCounter}`
}

function onDragStart(event, nodeType) {
  event.dataTransfer.setData('application/vueflow', JSON.stringify(nodeType))
  event.dataTransfer.effectAllowed = 'move'
}

function onDragOver(event) {
  event.preventDefault()
  event.dataTransfer.dropEffect = 'move'
}

function onDrop(event) {
  const data = event.dataTransfer.getData('application/vueflow')
  if (!data) return

  const nodeType = JSON.parse(data)
  const { left, top } = event.currentTarget.getBoundingClientRect()
  const position = project({ x: event.clientX - left, y: event.clientY - top })

  const newNode = {
    id: generateNodeId(nodeType.type),
    type: nodeType.type,
    position,
    data: {
      label: nodeType.label,
      category: nodeType.category,
      color: categoryColors[nodeType.category] || '#409eff',
      ...getDefaultConfig(nodeType.type),
    },
  }

  addNodes([newNode])
}

function getDefaultConfig(type) {
  const defaults = {
    start: {},
    end: {},
    llm: { prompt_template: '{{input}}', model: '', temperature: 0.7, max_tokens: 2000 },
    retrieval: { knowledge_base_id: '', top_k: 5, score_threshold: 0.5 },
    condition: { conditions: [], default_branch: 'false' },
    transform: { transform_type: 'merge', fields: [], template: '' },
  }
  return defaults[type] || {}
}

function onConnect(params) {
  addEdges([{
    ...params,
    animated: true,
    style: { stroke: '#409eff' },
  }])
}

function onNodeDoubleClick({ node }) {
  selectedNode.value = node
  nodeConfigVisible.value = true
}

function onNodeConfigUpdate(updatedData) {
  const nodeIndex = nodes.value.findIndex(n => n.id === selectedNode.value.id)
  if (nodeIndex !== -1) {
    nodes.value[nodeIndex].data = { ...nodes.value[nodeIndex].data, ...updatedData }
  }
  nodeConfigVisible.value = false
}
</script>

<style scoped>
.workflow-editor {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: #f5f7fa;
}

.workflow-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 16px;
  background: #fff;
  border-bottom: 1px solid #e4e7ed;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.05);
}

.header-left,
.header-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.workflow-name-input {
  width: 240px;
}

.workflow-name-input :deep(.el-input__inner) {
  font-size: 16px;
  font-weight: 600;
}

.workflow-body {
  display: flex;
  flex: 1;
  overflow: hidden;
}

.node-panel {
  width: 220px;
  background: #fff;
  border-right: 1px solid #e4e7ed;
  overflow-y: auto;
  padding: 12px;
}

.panel-title {
  font-size: 13px;
  font-weight: 600;
  color: #606266;
  margin-bottom: 12px;
  padding-bottom: 8px;
  border-bottom: 1px solid #ebeef5;
}

.node-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px;
  margin-bottom: 6px;
  border-radius: 6px;
  border: 1px solid #e4e7ed;
  cursor: grab;
  transition: all 0.2s;
}

.node-item:hover {
  border-color: #409eff;
  box-shadow: 0 2px 8px rgba(64, 158, 255, 0.15);
}

.node-item:active {
  cursor: grabbing;
}

.node-icon {
  font-size: 20px;
  width: 32px;
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 6px;
  background: #f0f2f5;
}

.node-info {
  flex: 1;
  min-width: 0;
}

.node-label {
  font-size: 13px;
  font-weight: 500;
  color: #303133;
}

.node-desc {
  font-size: 11px;
  color: #909399;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.flow-canvas {
  flex: 1;
  height: 100%;
}

.result-section {
  margin-top: 16px;
}

.result-section h4 {
  font-size: 14px;
  color: #303133;
  margin-bottom: 8px;
}

.result-json {
  background: #f5f7fa;
  padding: 12px;
  border-radius: 6px;
  font-size: 12px;
  max-height: 300px;
  overflow-y: auto;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
