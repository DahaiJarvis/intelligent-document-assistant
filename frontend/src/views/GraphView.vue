<template>
  <div class="graph-container">
    <div class="graph-header">
      <h2>知识图谱可视化</h2>
      <div class="graph-toolbar">
        <el-select v-model="selectedKB" placeholder="选择知识库" @change="onKBChange" style="width: 200px">
          <el-option v-for="kb in knowledgeBases" :key="kb.id" :label="kb.name" :value="kb.id" />
        </el-select>
        <el-radio-group v-model="renderMode" size="small" @change="onRenderModeChange">
          <el-radio-button label="g6">G6图谱</el-radio-button>
          <el-radio-button label="echarts">ECharts</el-radio-button>
        </el-radio-group>
        <el-button type="primary" @click="loadGraph" :loading="loading" :disabled="!selectedKB">
          刷新图谱
        </el-button>
        <el-button @click="fitView" :disabled="!graphReady">适配视图</el-button>
        <el-button @click="resetLayout" :disabled="!graphReady">重置布局</el-button>
        <el-button type="warning" @click="detectCommunities" :loading="communityLoading" :disabled="!selectedKB">
          社区检测
        </el-button>
        <el-switch v-model="showCommunity" active-text="社区" inactive-text="" @change="onCommunityToggle" style="margin-left: 8px" />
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

      <div v-else-if="nodeCount === 0" class="empty-state">
        <el-icon :size="48" color="#c0c4cc"><Warning /></el-icon>
        <p>该知识库暂无图谱数据</p>
        <p class="hint">上传文档后系统会自动构建知识图谱</p>
      </div>

      <template v-else>
        <div class="graph-sidebar">
          <div class="sidebar-section">
            <h4>图谱统计</h4>
            <div class="stat-item">
              <span class="stat-label">实体数</span>
              <span class="stat-value">{{ stats.entityCount }}</span>
            </div>
            <div class="stat-item">
              <span class="stat-label">关系数</span>
              <span class="stat-value">{{ stats.relationCount }}</span>
            </div>
          </div>

          <div class="sidebar-section">
            <h4>类型分布</h4>
            <div class="type-list">
              <div
                v-for="(count, type) in stats.typeDistribution"
                :key="type"
                class="type-item"
                :class="{ active: activeType === type }"
                @click="toggleTypeFilter(type)"
              >
                <span class="type-dot" :style="{ background: getTypeColor(type) }"></span>
                <span class="type-name">{{ type }}</span>
                <span class="type-count">{{ count }}</span>
              </div>
            </div>
          </div>

          <div class="sidebar-section">
            <h4>实体搜索</h4>
            <el-input
              v-model="searchQuery"
              placeholder="输入实体名称..."
              size="small"
              clearable
              @input="onSearchInput"
            />
            <div v-if="searchResults.length > 0" class="search-results">
              <div
                v-for="entity in searchResults"
                :key="entity.name"
                class="search-result-item"
                @click="focusEntity(entity.name)"
              >
                <span class="type-dot" :style="{ background: getTypeColor(entity.type) }"></span>
                <span>{{ entity.name }}</span>
              </div>
            </div>
          </div>

          <div class="sidebar-section" v-if="selectedEntity">
            <h4>实体详情</h4>
            <div class="entity-detail">
              <div class="detail-row">
                <span class="detail-label">名称</span>
                <span class="detail-value">{{ selectedEntity.name }}</span>
              </div>
              <div class="detail-row">
                <span class="detail-label">类型</span>
                <span class="detail-value">
                  <el-tag size="small" :color="getTypeColor(selectedEntity.type)" style="color: #fff; border: none">
                    {{ selectedEntity.type }}
                  </el-tag>
                </span>
              </div>
              <div class="detail-row" v-if="selectedEntity.description">
                <span class="detail-label">描述</span>
                <span class="detail-value">{{ selectedEntity.description }}</span>
              </div>
              <div class="detail-row" v-if="selectedEntity.confidence">
                <span class="detail-label">置信度</span>
                <span class="detail-value">{{ (selectedEntity.confidence * 100).toFixed(1) }}%</span>
              </div>
              <div class="detail-row">
                <span class="detail-label">关联文档</span>
                <span class="detail-value">{{ (selectedEntity.docIds || selectedEntity.doc_ids || []).length }}</span>
              </div>
            </div>
            <el-button size="small" type="primary" @click="expandFromEntity(selectedEntity.name)" style="margin-top: 8px; width: 100%">
              扩展邻居
            </el-button>
          </div>

          <div class="sidebar-section">
            <h4>引擎状态</h4>
            <div class="engine-info">
              <div class="engine-item">
                <span class="engine-label">LLM NER</span>
                <el-tag :type="engines.llm_ner ? 'success' : 'info'" size="small">
                  {{ engines.llm_ner ? '启用' : '未启用' }}
                </el-tag>
              </div>
              <div class="engine-item">
                <span class="engine-label">LLM RE</span>
                <el-tag :type="engines.llm_re ? 'success' : 'info'" size="small">
                  {{ engines.llm_re ? '启用' : '未启用' }}
                </el-tag>
              </div>
              <div class="engine-item">
                <span class="engine-label">Neo4j</span>
                <el-tag :type="engines.neo4j ? 'success' : 'info'" size="small">
                  {{ engines.neo4j ? '已连接' : '未连接' }}
                </el-tag>
              </div>
              <div class="engine-item">
                <span class="engine-label">存储</span>
                <el-tag :type="engines.storage === 'neo4j' ? 'success' : 'warning'" size="small">
                  {{ engines.storage === 'neo4j' ? 'Neo4j' : '内存+JSON' }}
                </el-tag>
              </div>
            </div>
          </div>

          <div class="sidebar-section" v-if="communityStats.status === 'built'">
            <h4>GraphRAG社区</h4>
            <div class="stat-item">
              <span class="stat-label">社区数量</span>
              <span class="stat-value">{{ communityStats.community_count }}</span>
            </div>
            <div class="stat-item">
              <span class="stat-label">平均大小</span>
              <span class="stat-value">{{ communityStats.avg_community_size?.toFixed(1) }}</span>
            </div>
            <div class="community-list">
              <div
                v-for="c in communities"
                :key="c.community_id"
                class="community-item"
                :class="{ active: selectedCommunity === c.community_id }"
                @click="selectCommunity(c)"
              >
                <div class="community-header">
                  <span class="community-topic">{{ c.topic }}</span>
                  <el-tag size="small" type="info">{{ c.entity_count }}</el-tag>
                </div>
                <div class="community-summary" v-if="c.summary">{{ c.summary }}</div>
                <div class="community-entities" v-if="c.key_entities?.length">
                  <el-tag v-for="e in c.key_entities.slice(0, 3)" :key="e" size="small" style="margin: 2px">{{ e }}</el-tag>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="graph-main">
          <div class="graph-stats-bar">
            <el-tag type="primary">实体: {{ nodeCount }}</el-tag>
            <el-tag type="success">关系: {{ edgeCount }}</el-tag>
            <el-tag v-if="activeType" closable @close="activeType = null; loadGraph()">
              过滤: {{ activeType }}
            </el-tag>
          </div>
          <div ref="graphContainerRef" class="graph-canvas"></div>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted, nextTick, computed, watch } from 'vue'
import { Connection, Loading, Warning } from '@element-plus/icons-vue'
import { kbApi, graphApi } from '../api'
import * as echarts from 'echarts'

const selectedKB = ref(null)
const knowledgeBases = ref([])
const loading = ref(false)
const renderMode = ref('g6')
const graphContainerRef = ref(null)
const searchQuery = ref('')
const searchResults = ref([])
const selectedEntity = ref(null)
const activeType = ref(null)
const engines = ref({ llm_ner: false, llm_re: false, neo4j: false, storage: 'memory_json' })
const showCommunity = ref(false)
const communityLoading = ref(false)
const communities = ref([])
const communityStats = ref({ status: 'none', community_count: 0, avg_community_size: 0 })
const selectedCommunity = ref(null)
const communityMap = ref({})

let g6Instance = null
let echartsInstance = null
const rawData = ref({ nodes: [], edges: [] })
let debounceTimer = null

const stats = ref({ entityCount: 0, relationCount: 0, typeDistribution: {} })
const nodeCount = computed(() => (rawData.value.nodes || []).length)
const edgeCount = computed(() => (rawData.value.edges || []).length)
const graphReady = computed(() => {
  if (renderMode.value === 'g6') return !!g6Instance
  return !!echartsInstance
})

const TYPE_COLOR_MAP = {
  organization: '#5B8FF9',
  person: '#5AD8A6',
  technology: '#F6BD16',
  product: '#E86452',
  location: '#6DC8EC',
  event: '#945FB9',
  problem: '#FF9845',
  concept: '#1E9493',
  proper_noun: '#FF99C3',
  abbreviation: '#269A99',
}

function getTypeColor(type) {
  return TYPE_COLOR_MAP[type] || '#95DE64'
}

onMounted(async () => {
  await loadKnowledgeBases()
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  if (debounceTimer) {
    clearTimeout(debounceTimer)
    debounceTimer = null
  }
  destroyGraph()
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

function onKBChange() {
  selectedEntity.value = null
  activeType.value = null
  searchQuery.value = ''
  searchResults.value = []
  loadGraph()
}

function onRenderModeChange() {
  loadGraph()
}

async function loadGraph() {
  if (!selectedKB.value) return

  loading.value = true
  try {
    const fmt = renderMode.value === 'g6' ? 'g6' : 'echarts'
    const res = await graphApi.getGraph(selectedKB.value, fmt, 500, 1000, showCommunity.value)
    if (res.code === 200) {
      rawData.value = {
        nodes: res.data.nodes || [],
        edges: res.data.edges || res.data.links || [],
        categories: res.data.categories || [],
        communities: res.data.communities || {},
      }
      communityMap.value = res.data.communities || res.data.community_map || {}
      await loadStats()
      await loadEngines()
      if (showCommunity.value) {
        await loadCommunities()
      }
      loading.value = false
      await nextTick()
      renderGraph()
    }
  } catch (e) {
    console.error('Failed to load graph:', e)
  } finally {
    loading.value = false
  }
}

async function loadStats() {
  try {
    const res = await graphApi.stats(selectedKB.value)
    if (res.code === 200) {
      stats.value = res.data
    }
  } catch (e) {
    // ignore
  }
}

async function loadEngines() {
  try {
    const res = await graphApi.engines(selectedKB.value)
    if (res.code === 200) {
      engines.value = res.data
    }
  } catch (e) {
    // ignore
  }
}

async function loadCommunities() {
  if (!selectedKB.value) return
  try {
    const res = await graphApi.getCommunities(selectedKB.value)
    if (res.code === 200) {
      communities.value = res.data.communities || []
      communityStats.value = res.data.stats || { status: 'none', community_count: 0, avg_community_size: 0 }
    }
  } catch (e) {
    // ignore
  }
}

async function detectCommunities() {
  if (!selectedKB.value) return
  communityLoading.value = true
  try {
    const res = await graphApi.detectCommunities(selectedKB.value)
    if (res.code === 200) {
      showCommunity.value = true
      await loadCommunities()
      await loadGraph()
    }
  } catch (e) {
    console.error('Community detection failed:', e)
  } finally {
    communityLoading.value = false
  }
}

function onCommunityToggle() {
  loadGraph()
}

function selectCommunity(community) {
  if (selectedCommunity.value === community.community_id) {
    selectedCommunity.value = null
  } else {
    selectedCommunity.value = community.community_id
  }
  highlightCommunity()
}

function highlightCommunity() {
  if (renderMode.value === 'g6' && g6Instance) {
    g6Instance.getNodes().forEach(node => {
      const model = node.getModel()
      const nodeCommunity = communityMap.value[model.id || model.label]
      if (selectedCommunity.value === null) {
        g6Instance.setItemState(node, 'dim', false)
        g6Instance.setItemState(node, 'highlight', false)
      } else if (nodeCommunity === selectedCommunity.value) {
        g6Instance.setItemState(node, 'dim', false)
        g6Instance.setItemState(node, 'highlight', true)
      } else {
        g6Instance.setItemState(node, 'dim', true)
        g6Instance.setItemState(node, 'highlight', false)
      }
    })
  }
}

function destroyGraph() {
  if (g6Instance) {
    g6Instance.destroy()
    g6Instance = null
  }
  if (echartsInstance) {
    echartsInstance.dispose()
    echartsInstance = null
  }
}

function renderGraph() {
  destroyGraph()
  if (renderMode.value === 'g6') {
    renderG6()
  } else {
    renderECharts()
  }
}

async function renderG6() {
  if (!graphContainerRef.value) return

  const G6 = await import('@antv/g6').then(m => m.default || m)

  const container = graphContainerRef.value
  const width = container.offsetWidth
  const height = container.offsetHeight

  if (!width || !height) return

  g6Instance = new G6.Graph({
    container,
    width,
    height,
    modes: {
      default: [
        'drag-canvas',
        'zoom-canvas',
        'drag-node',
        {
          type: 'tooltip',
          formatText(model) {
            const data = model
            let text = `<b>${data.label || data.id}</b>`
            if (data.entityType) text += `<br/>类型: ${data.entityType}`
            if (data.description) text += `<br/>描述: ${data.description}`
            if (data.confidence) text += `<br/>置信度: ${(data.confidence * 100).toFixed(1)}%`
            return text
          },
          offset: 10,
        },
      ],
    },
    defaultNode: {
      type: 'circle',
      size: 40,
      style: {
        lineWidth: 2,
        stroke: '#5B8FF9',
        fill: '#C6E5FF',
      },
      labelCfg: {
        style: {
          fontSize: 11,
          fill: '#333',
        },
        position: 'bottom',
      },
    },
    defaultEdge: {
      type: 'quadratic',
      style: {
        stroke: '#A3B1BF',
        lineWidth: 1.5,
        endArrow: {
          path: G6.Arrow.triangle(6, 8, 0),
          fill: '#A3B1BF',
        },
      },
      labelCfg: {
        style: {
          fontSize: 9,
          fill: '#666',
        },
        autoRotate: true,
      },
    },
    layout: {
      type: 'force',
      preventOverlap: true,
      nodeSize: 50,
      linkDistance: 150,
      nodeStrength: -300,
      edgeStrength: 0.1,
      collideStrength: 0.8,
      alphaDecay: 0.028,
      alphaMin: 0.01,
      forceSimulation: null,
    },
    animate: true,
    fitView: true,
    fitViewPadding: [20, 40, 20, 40],
    nodeStateStyles: {
      highlight: {
        opacity: 1,
        lineWidth: 3,
      },
      dim: {
        opacity: 0.2,
      },
    },
  })

  const COMMUNITY_COLORS = [
    '#5B8FF9', '#5AD8A6', '#F6BD16', '#E86452',
    '#6DC8EC', '#945FB9', '#FF9845', '#1E9493',
    '#FF99C3', '#269A99', '#95DE64', '#FF6B3B',
  ]

  const nodes = (rawData.value.nodes || []).map(n => {
    const communityId = communityMap.value[n.id || n.name]
    let nodeStyle = {}
    if (showCommunity.value && communityId !== undefined) {
      const color = COMMUNITY_COLORS[communityId % COMMUNITY_COLORS.length]
      nodeStyle = {
        fill: color,
        stroke: color,
      }
    } else {
      nodeStyle = {
        fill: n.style?.fill || getTypeColor(n.entityType || n.type),
        stroke: n.style?.stroke || getTypeColor(n.entityType || n.type),
      }
    }
    return {
      id: n.id || n.name,
      label: n.label || n.name,
      entityType: n.entityType || n.type,
      description: n.description || '',
      confidence: n.confidence || 0,
      docIds: n.docIds || n.doc_ids || [],
      communityId,
      style: nodeStyle,
      size: n.size || 40,
    }
  })

  const edges = (rawData.value.edges || []).map(e => ({
    id: e.id,
    source: e.source,
    target: e.target,
    label: e.label || e.relationType || '',
    relationType: e.relationType || e.type || '',
    description: e.description || '',
    confidence: e.confidence || 0,
    style: e.style || {},
  }))

  g6Instance.data({ nodes, edges })
  g6Instance.render()

  g6Instance.on('node:click', (evt) => {
    const model = evt.item.getModel()
    selectedEntity.value = {
      name: model.label || model.id,
      type: model.entityType,
      description: model.description,
      confidence: model.confidence,
      docIds: model.docIds,
    }
  })

  g6Instance.on('canvas:click', () => {
    selectedEntity.value = null
  })
}

function renderECharts() {
  if (!graphContainerRef.value) return

  echartsInstance = echarts.init(graphContainerRef.value)

  const colorMap = [
    '#5470c6', '#91cc75', '#fac858', '#ee6666',
    '#73c0de', '#3ba272', '#fc8452', '#9a60b4',
  ]

  const typeSet = new Set(rawData.value.nodes.map(n => n.entityType || n.type || 'unknown'))
  const categories = [...typeSet].map((t, i) => ({
    name: t,
    itemStyle: { color: getTypeColor(t) },
  }))
  const typeIndex = {}
  categories.forEach((c, i) => { typeIndex[c.name] = i })

  const nodes = (rawData.value.nodes || []).map(n => ({
    name: n.id || n.name,
    category: typeIndex[n.entityType || n.type || 'unknown'] || 0,
    value: (n.docIds || n.doc_ids || []).length,
    symbolSize: Math.min(10 + (n.docIds || n.doc_ids || []).length * 5, 60),
    itemStyle: { color: getTypeColor(n.entityType || n.type) },
  }))

  const links = (rawData.value.edges || []).map(e => ({
    source: e.source,
    target: e.target,
    value: e.label || e.relationType || '',
    lineStyle: { curveness: 0.2 },
  }))

  const option = {
    title: {
      text: '知识图谱',
      subtext: `实体: ${nodes.length} | 关系: ${links.length}`,
      left: 'center',
      top: 10,
      textStyle: { fontSize: 16 },
    },
    tooltip: {
      trigger: 'item',
      formatter(params) {
        if (params.dataType === 'node') {
          return `<b>${params.name}</b><br/>类型: ${categories[params.data.category]?.name || '未知'}<br/>关联文档: ${params.data.value || 0}`
        }
        if (params.dataType === 'edge') {
          return `${params.data.source} -> ${params.data.target}<br/>关系: ${params.data.value || '未知'}`
        }
        return ''
      },
    },
    legend: {
      data: categories.map(c => c.name),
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
      categories,
      data: nodes,
      edges: links,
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

  echartsInstance.setOption(option)

  echartsInstance.on('click', (params) => {
    if (params.dataType === 'node') {
      const nodeData = rawData.value.nodes.find(n => (n.id || n.name) === params.name)
      if (nodeData) {
        selectedEntity.value = {
          name: nodeData.label || nodeData.name || nodeData.id,
          type: nodeData.entityType || nodeData.type,
          description: nodeData.description,
          confidence: nodeData.confidence,
          docIds: nodeData.docIds || nodeData.doc_ids,
        }
      }
    }
  })
}

function fitView() {
  if (renderMode.value === 'g6' && g6Instance) {
    g6Instance.fitView(40)
  }
}

function resetLayout() {
  if (renderMode.value === 'g6' && g6Instance) {
    const layout = g6Instance.get('layout')
    if (layout) {
      g6Instance.updateLayout(layout)
    }
  }
}

function focusEntity(name) {
  if (renderMode.value === 'g6' && g6Instance) {
    const node = g6Instance.findById(name)
    if (node) {
      g6Instance.focusItem(node, true, {
        easing: 'easeCubic',
        duration: 500,
      })
      g6Instance.setItemState(node, 'selected', true)
      const model = node.getModel()
      selectedEntity.value = {
        name: model.label || model.id,
        type: model.entityType,
        description: model.description,
        confidence: model.confidence,
        docIds: model.docIds,
      }
    }
  }
}

async function expandFromEntity(name) {
  if (!selectedKB.value) return
  try {
    const G6 = await import('@antv/g6').then(m => m.default || m)
    const res = await graphApi.expand(selectedKB.value, name, 2, 50)
    if (res.code === 200 && g6Instance) {
      const newEntities = res.data.entities || []
      const newRelations = res.data.relations || []

      const addNodes = newEntities
        .filter(e => !g6Instance.findById(e.name))
        .map(e => ({
          id: e.name,
          label: e.name,
          entityType: e.type,
          description: e.description || '',
          confidence: e.confidence || 0,
          docIds: e.doc_ids || [],
          style: {
            fill: getTypeColor(e.type),
            stroke: getTypeColor(e.type),
          },
          size: 40,
        }))

      const addEdges = newRelations
        .filter(r => g6Instance.findById(r.source) && g6Instance.findById(r.target))
        .map((r, i) => ({
          id: `expand_edge_${Date.now()}_${i}`,
          source: r.source,
          target: r.target,
          label: r.type || '',
          relationType: r.type || '',
          style: {
            stroke: '#A3B1BF',
            lineWidth: 1.5,
            endArrow: {
              path: G6.Arrow.triangle(6, 8, 0),
              fill: '#A3B1BF',
            },
          },
        }))

      if (addNodes.length > 0) {
        g6Instance.addItem('node', addNodes[0])
        addNodes.slice(1).forEach(n => g6Instance.addItem('node', n))
      }
      addEdges.forEach(e => g6Instance.addItem('edge', e))

      if (addNodes.length > 0) {
        g6Instance.layout()
      }
    }
  } catch (e) {
    console.error('Expand failed:', e)
  }
}

function toggleTypeFilter(type) {
  if (activeType.value === type) {
    activeType.value = null
  } else {
    activeType.value = type
  }
  loadGraph()
}

function onSearchInput() {
  if (debounceTimer) clearTimeout(debounceTimer)
  debounceTimer = setTimeout(() => {
    if (!searchQuery.value.trim()) {
      searchResults.value = []
      return
    }
    const query = searchQuery.value.trim().toLowerCase()
    searchResults.value = rawData.value.nodes
      .filter(n => (n.label || n.name || n.id || '').toLowerCase().includes(query))
      .slice(0, 10)
      .map(n => ({
        name: n.label || n.name || n.id,
        type: n.entityType || n.type,
      }))
  }, 300)
}

function handleResize() {
  if (renderMode.value === 'g6' && g6Instance) {
    if (graphContainerRef.value) {
      g6Instance.changeSize(
        graphContainerRef.value.offsetWidth,
        graphContainerRef.value.offsetHeight
      )
    }
  } else if (echartsInstance) {
    echartsInstance.resize()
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
  padding: 16px 32px;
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
  display: flex;
}

.empty-state,
.loading-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  width: 100%;
  color: #909399;
  gap: 12px;
}

.hint {
  font-size: 13px;
  color: #c0c4cc;
}

.graph-sidebar {
  width: 280px;
  background: #fff;
  border-right: 1px solid #eef0f4;
  overflow-y: auto;
  flex-shrink: 0;
}

.sidebar-section {
  padding: 16px;
  border-bottom: 1px solid #f0f2f5;
}

.sidebar-section h4 {
  margin: 0 0 12px 0;
  font-size: 14px;
  color: #1a1a2e;
  font-weight: 600;
}

.stat-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 6px 0;
}

.stat-label {
  color: #666;
  font-size: 13px;
}

.stat-value {
  font-weight: 600;
  color: #1a1a2e;
  font-size: 14px;
}

.type-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.type-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border-radius: 6px;
  cursor: pointer;
  transition: background 0.2s;
}

.type-item:hover {
  background: #f5f7fa;
}

.type-item.active {
  background: #ecf5ff;
}

.type-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  flex-shrink: 0;
}

.type-name {
  flex: 1;
  font-size: 13px;
  color: #333;
}

.type-count {
  font-size: 12px;
  color: #999;
}

.search-results {
  margin-top: 8px;
  max-height: 200px;
  overflow-y: auto;
}

.search-result-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 13px;
  transition: background 0.2s;
}

.search-result-item:hover {
  background: #f5f7fa;
}

.entity-detail {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.detail-row {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
}

.detail-label {
  color: #999;
  font-size: 12px;
  flex-shrink: 0;
}

.detail-value {
  color: #333;
  font-size: 13px;
  text-align: right;
  word-break: break-all;
}

.engine-info {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.engine-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.engine-label {
  font-size: 13px;
  color: #666;
}

.graph-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.graph-stats-bar {
  display: flex;
  gap: 8px;
  padding: 12px 16px;
  flex-wrap: wrap;
  background: #fff;
  border-bottom: 1px solid #f0f2f5;
}

.graph-canvas {
  flex: 1;
  min-height: 400px;
  background: #fafbfc;
}

.community-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 300px;
  overflow-y: auto;
}

.community-item {
  padding: 10px;
  border: 1px solid #eef0f4;
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.2s;
}

.community-item:hover {
  border-color: #c6e5ff;
  background: #f5f9ff;
}

.community-item.active {
  border-color: #4f46e5;
  background: #f0f0ff;
}

.community-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 4px;
}

.community-topic {
  font-size: 13px;
  font-weight: 600;
  color: #1a1a2e;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 160px;
}

.community-summary {
  font-size: 12px;
  color: #666;
  line-height: 1.4;
  margin: 4px 0;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.community-entities {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
  margin-top: 4px;
}
</style>
