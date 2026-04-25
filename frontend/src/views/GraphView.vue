<template>
  <div class="graph-container">
    <div class="graph-header">
      <h2>知识图谱可视化</h2>
      <div class="graph-toolbar">
        <el-select v-model="selectedKB" placeholder="选择知识库" @change="loadGraph" style="width: 200px">
          <el-option v-for="kb in knowledgeBases" :key="kb.id" :label="kb.name" :value="kb.id" />
        </el-select>
        <el-button type="primary" @click="loadGraph" :loading="loading" :disabled="!selectedKB">
          刷新图谱
        </el-button>
      </div>
    </div>

    <div class="graph-body">
      <div v-if="!selectedKB" class="empty-state">
        <el-icon :size="48" color="#c0c4cc"><Connection /></el-icon>
        <p>请选择知识库查看图谱</p>
      </div>

      <div v-else-if="loading" class="loading-state">
        <el-icon :size="32" class="is-loading"><Loading /></el-icon>
        <p>加载图谱数据中...</p>
      </div>

      <div v-else-if="graphData.nodes.length === 0" class="empty-state">
        <el-icon :size="48" color="#c0c4cc"><Warning /></el-icon>
        <p>该知识库暂无图谱数据</p>
        <p class="hint">上传文档后系统会自动构建知识图谱</p>
      </div>

      <div v-else class="graph-content">
        <div class="graph-stats">
          <el-tag type="primary">实体: {{ graphData.nodes.length }}</el-tag>
          <el-tag type="success">关系: {{ graphData.links.length }}</el-tag>
          <el-tag type="warning" v-for="cat in graphData.categories" :key="cat.name">
            {{ cat.name }}
          </el-tag>
        </div>
        <div ref="chartRef" class="chart-area"></div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { Connection, Loading, Warning } from '@element-plus/icons-vue'
import { kbApi } from '../api'
import * as echarts from 'echarts'

const selectedKB = ref(null)
const knowledgeBases = ref([])
const loading = ref(false)
const graphData = ref({ nodes: [], links: [], categories: [] })
const chartRef = ref(null)
let chartInstance = null

onMounted(async () => {
  await loadKnowledgeBases()
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  if (chartInstance) {
    chartInstance.dispose()
    chartInstance = null
  }
})

async function loadKnowledgeBases() {
  try {
    const res = await kbApi.list()
    if (res.code === 200) {
      knowledgeBases.value = res.data.knowledge_bases
    }
  } catch (e) {
    // ignore
  }
}

async function loadGraph() {
  if (!selectedKB.value) return

  loading.value = true
  try {
    const token = localStorage.getItem('token')
    const res = await fetch(`/api/graph/${selectedKB.value}`, {
      headers: { 'Authorization': `Bearer ${token}` },
    })
    const data = await res.json()
    if (data.code === 200) {
      graphData.value = data.data
      await nextTick()
      renderChart()
    }
  } catch (e) {
    console.error('Failed to load graph:', e)
  } finally {
    loading.value = false
  }
}

function renderChart() {
  if (!chartRef.value) return

  if (chartInstance) {
    chartInstance.dispose()
  }

  chartInstance = echarts.init(chartRef.value)

  const colorMap = [
    '#5470c6', '#91cc75', '#fac858', '#ee6666',
    '#73c0de', '#3ba272', '#fc8452', '#9a60b4',
  ]

  const option = {
    title: {
      text: '知识图谱',
      subtext: `实体: ${graphData.value.nodes.length} | 关系: ${graphData.value.links.length}`,
      left: 'center',
      top: 10,
      textStyle: { fontSize: 16 },
    },
    tooltip: {
      trigger: 'item',
      formatter(params) {
        if (params.dataType === 'node') {
          return `<b>${params.name}</b><br/>类型: ${graphData.value.categories[params.data.category]?.name || '未知'}<br/>关联文档: ${params.data.value || 0}`
        }
        if (params.dataType === 'edge') {
          return `${params.data.source} → ${params.data.target}<br/>关系: ${params.data.value || '未知'}`
        }
        return ''
      },
    },
    legend: {
      data: graphData.value.categories.map(c => c.name),
      bottom: 10,
    },
    series: [{
      type: 'graph',
      layout: 'force',
      animation: true,
      draggable: true,
      roam: true,
      label: {
        show: true,
        position: 'right',
        fontSize: 11,
        formatter: '{b}',
      },
      force: {
        repulsion: 300,
        gravity: 0.1,
        edgeLength: [80, 200],
        friction: 0.6,
      },
      categories: graphData.value.categories.map((c, i) => ({
        name: c.name,
        itemStyle: { color: colorMap[i % colorMap.length] },
      })),
      data: graphData.value.nodes.map(n => ({
        name: n.name,
        category: n.category,
        value: n.value,
        symbolSize: n.symbolSize || 20,
      })),
      edges: graphData.value.links.map(l => ({
        source: l.source,
        target: l.target,
        value: l.value,
        lineStyle: { curveness: 0.2 },
      })),
      emphasis: {
        focus: 'adjacency',
        lineStyle: { width: 3 },
      },
      lineStyle: {
        opacity: 0.6,
        width: 1.5,
        curveness: 0.2,
      },
    }],
  }

  chartInstance.setOption(option)
}

function handleResize() {
  if (chartInstance) {
    chartInstance.resize()
  }
}
</script>

<style scoped>
.graph-container {
  height: 100vh;
  display: flex;
  flex-direction: column;
  background: #f8f9fc;
}

.graph-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 20px 32px;
  background: #fff;
  border-bottom: 1px solid #eef0f4;
}

.graph-header h2 {
  margin: 0;
  font-size: 22px;
  color: #1a1a2e;
  font-weight: 600;
}

.graph-toolbar {
  display: flex;
  gap: 12px;
  align-items: center;
}

.graph-toolbar :deep(.el-button--primary) {
  border-radius: 10px;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  border: none;
}

.graph-body {
  flex: 1;
  overflow: hidden;
  position: relative;
}

.empty-state,
.loading-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  color: #909399;
  gap: 12px;
}

.hint {
  font-size: 13px;
  color: #c0c4cc;
}

.graph-content {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.graph-stats {
  display: flex;
  gap: 8px;
  padding: 12px 32px;
  flex-wrap: wrap;
}

.chart-area {
  flex: 1;
  min-height: 400px;
}
</style>
