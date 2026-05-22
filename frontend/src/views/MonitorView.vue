<template>
  <div class="monitor-view">
    <el-row :gutter="20" class="stats-row">
      <el-col :span="6">
        <el-card shadow="hover" class="stat-card">
          <div class="stat-item">
            <div class="stat-label">LLM请求次数</div>
            <div class="stat-value">{{ stats.llm?.request_count || 0 }}</div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="hover" class="stat-card">
          <div class="stat-item">
            <div class="stat-label">总Token消耗</div>
            <div class="stat-value">{{ formatNumber(stats.llm?.total_tokens || 0) }}</div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="hover" class="stat-card">
          <div class="stat-item">
            <div class="stat-label">缓存命中率</div>
            <div class="stat-value">{{ cacheHitRate }}%</div>
          </div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="hover" class="stat-card">
          <div class="stat-item">
            <div class="stat-label">CPU使用率</div>
            <div class="stat-value">{{ stats.system?.cpu_percent || 0 }}%</div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="20" style="margin-top: 20px;">
      <el-col :span="12">
        <el-card shadow="hover">
          <template #header>
            <span>操作趋势（近7天）</span>
          </template>
          <div ref="auditChartRef" style="height: 300px;"></div>
        </el-card>
      </el-col>
      <el-col :span="12">
        <el-card shadow="hover">
          <template #header>
            <span>操作类型分布</span>
          </template>
          <div ref="actionPieRef" style="height: 300px;"></div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="20" style="margin-top: 20px;">
      <el-col :span="12">
        <el-card shadow="hover">
          <template #header>
            <span>资源类型分布</span>
          </template>
          <div ref="resourcePieRef" style="height: 300px;"></div>
        </el-card>
      </el-col>
      <el-col :span="12">
        <el-card shadow="hover">
          <template #header>
            <span>系统信息</span>
          </template>
          <el-descriptions :column="1" border>
            <el-descriptions-item label="平台">{{ stats.system?.platform || '-' }}</el-descriptions-item>
            <el-descriptions-item label="Python版本">{{ stats.system?.python_version || '-' }}</el-descriptions-item>
            <el-descriptions-item label="CPU核心数">{{ stats.system?.cpu_count || '-' }}</el-descriptions-item>
            <el-descriptions-item label="内存使用">{{ memoryUsage }}</el-descriptions-item>
            <el-descriptions-item label="Embedding缓存">{{ stats.embedding?.cache_size || 0 }} 条</el-descriptions-item>
          </el-descriptions>
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="hover" style="margin-top: 20px;">
      <template #header>
        <div style="display: flex; justify-content: space-between; align-items: center;">
          <span>检索权重管理</span>
          <div>
            <el-button size="small" @click="loadAdaptiveWeights">刷新</el-button>
            <el-button type="danger" size="small" @click="handleResetWeights" :loading="resettingWeights">重置权重</el-button>
          </div>
        </div>
      </template>
      <el-row :gutter="20">
        <el-col :span="14">
          <div style="margin-bottom: 16px; font-weight: 600; font-size: 14px;">当前权重 vs 默认权重</div>
          <div v-for="label in weightLabels" :key="label.key" style="margin-bottom: 16px;">
            <div style="display: flex; align-items: center; margin-bottom: 6px;">
              <span style="width: 90px; font-size: 13px; color: #606266;">{{ label.name }}</span>
              <span style="font-size: 13px; color: #409EFF; margin-right: 8px;">{{ (adaptiveWeightData.current_weights?.[label.key] ?? 0).toFixed(4) }}</span>
              <span style="font-size: 12px; color: #909399;">默认 {{ (adaptiveWeightData.default_weights?.[label.key] ?? 0).toFixed(4) }}</span>
              <el-tag
                v-if="adaptiveWeightData.current_weights?.[label.key] !== adaptiveWeightData.default_weights?.[label.key]"
                :type="getWeightChangeType(label.key)"
                size="small"
                style="margin-left: 8px;"
              >
                {{ getWeightChangeLabel(label.key) }}
              </el-tag>
            </div>
            <div style="display: flex; gap: 4px; align-items: center;">
              <el-progress
                :percentage="Math.round((adaptiveWeightData.current_weights?.[label.key] ?? 0) * 100)"
                :stroke-width="18"
                :color="label.color"
                style="flex: 1;"
              />
            </div>
          </div>
        </el-col>
        <el-col :span="10">
          <div style="margin-bottom: 16px; font-weight: 600; font-size: 14px;">贝叶斯参数</div>
          <el-table :data="weightParamRows" stripe style="width: 100%" size="small">
            <el-table-column prop="name" label="检索源" width="90" />
            <el-table-column prop="alpha" label="Alpha" width="80">
              <template #default="{ row }">{{ row.alpha.toFixed(2) }}</template>
            </el-table-column>
            <el-table-column prop="beta" label="Beta" width="80">
              <template #default="{ row }">{{ row.beta.toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="置信度" min-width="100">
              <template #default="{ row }">
                <el-progress
                  :percentage="Math.round((row.alpha / (row.alpha + row.beta)) * 100)"
                  :stroke-width="10"
                  :color="row.color"
                />
              </template>
            </el-table-column>
          </el-table>
          <el-descriptions :column="1" border style="margin-top: 16px;" size="small">
            <el-descriptions-item label="Redis状态">
              <el-tag :type="adaptiveWeightData.redis_available ? 'success' : 'danger'" size="small">
                {{ adaptiveWeightData.redis_available ? '可用' : '不可用' }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="反馈缓冲区">{{ adaptiveWeightData.feedback_buffer_size ?? 0 }} 条</el-descriptions-item>
            <el-descriptions-item label="上次更新">{{ adaptiveWeightData.last_update_time ? formatTime(adaptiveWeightData.last_update_time * 1000) : '未更新' }}</el-descriptions-item>
          </el-descriptions>
        </el-col>
      </el-row>
    </el-card>

    <el-card shadow="hover" style="margin-top: 20px;">
      <template #header>
        <div style="display: flex; justify-content: space-between; align-items: center;">
          <span>告警中心</span>
          <div>
            <el-button type="primary" size="small" @click="evaluateAlerts" :loading="evaluatingAlerts">立即评估</el-button>
            <el-button size="small" @click="loadAlertData">刷新</el-button>
          </div>
        </div>
      </template>
      <el-row :gutter="20">
        <el-col :span="12">
          <div style="margin-bottom: 12px; font-weight: 600; font-size: 14px;">活跃告警</div>
          <el-table :data="activeAlerts" stripe style="width: 100%" max-height="300" empty-text="暂无活跃告警">
            <el-table-column prop="name" label="规则" width="160" />
            <el-table-column prop="severity" label="级别" width="80">
              <template #default="{ row }">
                <el-tag :type="row.severity === 'critical' ? 'danger' : 'warning'" size="small">
                  {{ row.severity === 'critical' ? '严重' : '警告' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="描述" min-width="200" />
            <el-table-column prop="state" label="状态" width="80">
              <template #default="{ row }">
                <el-tag :type="row.state === 'firing' ? 'danger' : 'warning'" size="small">
                  {{ row.state === 'firing' ? '触发' : '待定' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="value" label="当前值" width="100">
              <template #default="{ row }">{{ row.value?.toFixed(4) }}</template>
            </el-table-column>
          </el-table>
        </el-col>
        <el-col :span="12">
          <div style="margin-bottom: 12px; font-weight: 600; font-size: 14px;">告警规则</div>
          <el-table :data="alertRules" stripe style="width: 100%" max-height="300">
            <el-table-column prop="name" label="规则名" width="160" />
            <el-table-column prop="severity" label="级别" width="80">
              <template #default="{ row }">
                <el-tag :type="row.severity === 'critical' ? 'danger' : row.severity === 'warning' ? 'warning' : 'info'" size="small">
                  {{ row.severity === 'critical' ? '严重' : row.severity === 'warning' ? '警告' : '信息' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="描述" min-width="200" />
            <el-table-column prop="threshold" label="阈值" width="80" />
          </el-table>
        </el-col>
      </el-row>
      <el-collapse style="margin-top: 16px;">
        <el-collapse-item title="告警历史">
          <el-table :data="alertHistory" stripe style="width: 100%" max-height="300" empty-text="暂无告警历史">
            <el-table-column prop="name" label="规则" width="160" />
            <el-table-column prop="event" label="事件" width="80">
              <template #default="{ row }">
                <el-tag :type="row.event === 'firing' ? 'danger' : 'success'" size="small">
                  {{ row.event === 'firing' ? '触发' : '恢复' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="severity" label="级别" width="80">
              <template #default="{ row }">
                <el-tag :type="row.severity === 'critical' ? 'danger' : 'warning'" size="small">
                  {{ row.severity === 'critical' ? '严重' : '警告' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="描述" min-width="200" />
            <el-table-column prop="timestamp" label="时间" width="180">
              <template #default="{ row }">{{ formatTime(row.timestamp) }}</template>
            </el-table-column>
          </el-table>
        </el-collapse-item>
      </el-collapse>
    </el-card>

    <el-card shadow="hover" style="margin-top: 20px;">
      <template #header>
        <div style="display: flex; justify-content: space-between; align-items: center;">
          <span>审计日志</span>
          <div>
            <el-select v-model="auditFilter.action" placeholder="操作类型" clearable style="width: 140px; margin-right: 8px;" @change="loadAuditLogs">
              <el-option label="登录" value="login" />
              <el-option label="登出" value="logout" />
              <el-option label="创建" value="create" />
              <el-option label="更新" value="update" />
              <el-option label="删除" value="delete" />
              <el-option label="上传" value="upload" />
            </el-select>
            <el-select v-model="auditFilter.resource_type" placeholder="资源类型" clearable style="width: 140px;" @change="loadAuditLogs">
              <el-option label="认证" value="auth" />
              <el-option label="用户" value="user" />
              <el-option label="知识库" value="knowledge_base" />
              <el-option label="文档" value="document" />
              <el-option label="问答" value="qa" />
            </el-select>
          </div>
        </div>
      </template>
      <el-table :data="auditLogs" stripe style="width: 100%">
        <el-table-column prop="timestamp" label="时间" width="180">
          <template #default="{ row }">
            {{ formatTime(row.timestamp) }}
          </template>
        </el-table-column>
        <el-table-column prop="username" label="用户" width="120" />
        <el-table-column prop="action" label="操作" width="100">
          <template #default="{ row }">
            <el-tag :type="getActionTagType(row.action)" size="small">{{ row.action }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="resource_type" label="资源类型" width="120">
          <template #default="{ row }">
            {{ getResourceLabel(row.resource_type) }}
          </template>
        </el-table-column>
        <el-table-column prop="resource_id" label="资源ID" width="120" show-overflow-tooltip />
        <el-table-column prop="ip_address" label="IP地址" width="140" />
        <el-table-column prop="status" label="状态" width="80">
          <template #default="{ row }">
            <el-tag :type="row.status === 'success' ? 'success' : 'danger'" size="small">
              {{ row.status === 'success' ? '成功' : '失败' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="detail" label="详情" show-overflow-tooltip />
      </el-table>
      <div style="margin-top: 16px; display: flex; justify-content: center;">
        <el-pagination
          v-model:current-page="auditPage"
          :page-size="20"
          :total="auditTotal"
          layout="prev, pager, next"
          @current-change="loadAuditLogs"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { monitoringApi } from '../api'
import { ElMessage, ElMessageBox } from 'element-plus'

const stats = ref({})
const auditLogs = ref([])
const auditTotal = ref(0)
const auditPage = ref(1)
const auditFilter = ref({ action: '', resource_type: '' })

const alertRules = ref([])
const activeAlerts = ref([])
const alertHistory = ref([])
const evaluatingAlerts = ref(false)

const adaptiveWeightData = ref({})
const resettingWeights = ref(false)

const weightLabels = [
  { key: 'vector', name: '向量检索', color: '#409EFF' },
  { key: 'bm25', name: 'BM25检索', color: '#67C23A' },
  { key: 'kg', name: '知识图谱', color: '#E6A23C' },
  { key: 'graphrag', name: 'GraphRAG', color: '#F56C6C' },
]

const weightParamRows = computed(() => {
  const data = adaptiveWeightData.value
  if (!data.current_weights) return []
  return weightLabels.map(label => ({
    name: label.name,
    key: label.key,
    alpha: data.alpha?.[label.key] ?? 0,
    beta: data.beta?.[label.key] ?? 0,
    color: label.color,
  }))
})

const auditChartRef = ref(null)
const actionPieRef = ref(null)
const resourcePieRef = ref(null)

let charts = []
let refreshTimer = null

const cacheHitRate = computed(() => {
  const llm = stats.value.llm
  if (!llm) return 0
  if (llm.cache_hit_rate !== undefined) return llm.cache_hit_rate
  const total = (llm.cache_hits || 0) + (llm.cache_misses || 0)
  return total > 0 ? Math.round(((llm.cache_hits || 0) / total) * 100) : 0
})

const memoryUsage = computed(() => {
  const sys = stats.value.system
  if (!sys || !sys.memory_total) return '-'
  const used = formatBytes(sys.memory_used)
  const total = formatBytes(sys.memory_total)
  return `${used} / ${total} (${sys.memory_percent}%)`
})

function formatNumber(num) {
  if (num >= 1000000) return (num / 1000000).toFixed(1) + 'M'
  if (num >= 1000) return (num / 1000).toFixed(1) + 'K'
  return num.toString()
}

function formatBytes(bytes) {
  if (!bytes) return '0B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + sizes[i]
}

function formatTime(ts) {
  if (!ts) return '-'
  return new Date(ts).toLocaleString('zh-CN')
}

function getActionTagType(action) {
  const map = { login: 'success', logout: 'info', create: 'primary', update: 'warning', delete: 'danger', upload: 'primary' }
  return map[action] || 'info'
}

function getResourceLabel(type) {
  const map = { auth: '认证', user: '用户', knowledge_base: '知识库', document: '文档', qa: '问答', session: '会话' }
  return map[type] || type
}

async function loadStats() {
  try {
    const res = await monitoringApi.stats()
    if (res.code === 200) {
      stats.value = res.data
    }
  } catch (e) {
    console.error('Failed to load stats:', e)
  }
}

async function loadAuditLogs() {
  try {
    const params = { page: auditPage.value, per_page: 20 }
    if (auditFilter.value.action) params.action = auditFilter.value.action
    if (auditFilter.value.resource_type) params.resource_type = auditFilter.value.resource_type
    const res = await monitoringApi.auditLogs(params)
    if (res.code === 200) {
      auditLogs.value = res.data.logs
      auditTotal.value = res.data.total
    }
  } catch (e) {
    console.error('Failed to load audit logs:', e)
  }
}

async function loadAuditStats() {
  try {
    const res = await monitoringApi.auditStats({ days: 7 })
    if (res.code === 200) {
      await nextTick()
      renderAuditChart(res.data)
      renderActionPie(res.data)
      renderResourcePie(res.data)
    }
  } catch (e) {
    console.error('Failed to load audit stats:', e)
  }
}

async function loadAlertData() {
  try {
    const [rulesRes, activeRes, historyRes] = await Promise.all([
      monitoringApi.alertRules(),
      monitoringApi.activeAlerts(),
      monitoringApi.alertHistory(),
    ])
    if (rulesRes.code === 200) alertRules.value = rulesRes.data.rules || []
    if (activeRes.code === 200) activeAlerts.value = activeRes.data.alerts || []
    if (historyRes.code === 200) alertHistory.value = historyRes.data.history || []
  } catch (e) {
    console.error('Failed to load alert data:', e)
  }
}

async function evaluateAlerts() {
  evaluatingAlerts.value = true
  try {
    await monitoringApi.evaluateAlerts()
    await loadAlertData()
  } catch (e) {
    console.error('Failed to evaluate alerts:', e)
  } finally {
    evaluatingAlerts.value = false
  }
}

async function loadAdaptiveWeights() {
  try {
    const res = await monitoringApi.adaptiveWeights()
    if (res.code === 200) {
      adaptiveWeightData.value = res.data
    }
  } catch (e) {
    console.error('Failed to load adaptive weights:', e)
  }
}

async function handleResetWeights() {
  try {
    await ElMessageBox.confirm(
      '重置后所有检索权重将恢复为默认值，用户反馈学习的历史数据将被清除。确定要重置吗？',
      '重置检索权重',
      { type: 'warning', confirmButtonText: '确定重置', cancelButtonText: '取消' }
    )
    resettingWeights.value = true
    const res = await monitoringApi.resetAdaptiveWeights()
    if (res.code === 200) {
      ElMessage.success('权重已重置为默认值')
      await loadAdaptiveWeights()
    } else {
      ElMessage.error(res.message || '重置失败')
    }
  } catch (e) {
    if (e !== 'cancel') {
      ElMessage.error('重置失败: ' + (e.message || ''))
    }
  } finally {
    resettingWeights.value = false
  }
}

function getWeightChangeType(key) {
  const current = adaptiveWeightData.value.current_weights?.[key] ?? 0
  const defaultVal = adaptiveWeightData.value.default_weights?.[key] ?? 0
  if (current > defaultVal) return 'success'
  if (current < defaultVal) return 'danger'
  return 'info'
}

function getWeightChangeLabel(key) {
  const current = adaptiveWeightData.value.current_weights?.[key] ?? 0
  const defaultVal = adaptiveWeightData.value.default_weights?.[key] ?? 0
  const diff = current - defaultVal
  const percent = defaultVal > 0 ? Math.round((diff / defaultVal) * 100) : 0
  if (diff > 0) return `+${percent}%`
  if (diff < 0) return `${percent}%`
  return ''
}

function renderAuditChart(data) {
  if (!auditChartRef.value) return
  const echarts = window.echarts
  if (!echarts) return

  const chart = echarts.init(auditChartRef.value)
  charts.push(chart)

  const daily = data.daily || []
  chart.setOption({
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: daily.map(d => d.date) },
    yAxis: { type: 'value' },
    series: [{ data: daily.map(d => d.count), type: 'line', smooth: true, areaStyle: { opacity: 0.3 }, color: '#409EFF' }],
    grid: { left: '3%', right: '4%', bottom: '3%', containLabel: true },
  })
}

function renderActionPie(data) {
  if (!actionPieRef.value) return
  const echarts = window.echarts
  if (!echarts) return

  const chart = echarts.init(actionPieRef.value)
  charts.push(chart)

  const byAction = data.by_action || {}
  chart.setOption({
    tooltip: { trigger: 'item' },
    series: [{
      type: 'pie',
      radius: ['40%', '70%'],
      data: Object.entries(byAction).map(([name, value]) => ({ name, value })),
      emphasis: { itemStyle: { shadowBlur: 10, shadowOffsetX: 0, shadowColor: 'rgba(0, 0, 0, 0.5)' } },
    }],
  })
}

function renderResourcePie(data) {
  if (!resourcePieRef.value) return
  const echarts = window.echarts
  if (!echarts) return

  const chart = echarts.init(resourcePieRef.value)
  charts.push(chart)

  const byResource = data.by_resource || {}
  chart.setOption({
    tooltip: { trigger: 'item' },
    series: [{
      type: 'pie',
      radius: ['40%', '70%'],
      data: Object.entries(byResource).map(([name, value]) => ({ name: getResourceLabel(name), value })),
      emphasis: { itemStyle: { shadowBlur: 10, shadowOffsetX: 0, shadowColor: 'rgba(0, 0, 0, 0.5)' } },
    }],
  })
}

onMounted(async () => {
  await loadStats()
  await loadAuditLogs()
  await loadAlertData()
  await loadAdaptiveWeights()

  const script = document.createElement('script')
  script.src = 'https://cdn.jsdelivr.net/npm/echarts@5.5.0/dist/echarts.min.js'
  script.onload = () => {
    loadAuditStats()
  }
  document.head.appendChild(script)

  refreshTimer = setInterval(() => {
    loadStats()
  }, 30000)
})

onBeforeUnmount(() => {
  if (refreshTimer) clearInterval(refreshTimer)
  charts.forEach(c => c.dispose())
  charts = []
})
</script>

<style scoped>
.monitor-view {
  padding: 28px 32px;
  height: 100%;
  overflow-y: auto;
  background: #f8f9fc;
}

.stats-row {
  margin-bottom: 24px;
}

.stat-card {
  text-align: center;
  border-radius: 14px;
  border: 1px solid #eef0f4;
  transition: all 0.2s;
}

.stat-card:hover {
  box-shadow: 0 4px 20px rgba(0, 0, 0, 0.06);
  transform: translateY(-2px);
}

.stat-item {
  padding: 12px 0;
}

.stat-label {
  font-size: 13px;
  color: #909399;
  margin-bottom: 10px;
}

.stat-value {
  font-size: 30px;
  font-weight: 700;
  color: #1a1a2e;
}
</style>
