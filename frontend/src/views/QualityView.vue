<template>
  <div class="quality-container">
    <div class="quality-header">
      <h2 class="page-title">质量监控看板</h2>
      <div class="header-actions">
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          value-format="YYYY-MM-DD"
          :clearable="false"
          @change="loadData"
        />
        <el-button @click="loadData" :loading="loading">
          <el-icon><Refresh /></el-icon>
          刷新
        </el-button>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="quality-tabs">
      <el-tab-pane label="质量总览" name="overview">
        <div v-if="loading && !summary.avg_score" class="loading-state">
          <el-icon class="loading-icon" :size="32"><Loading /></el-icon>
          <span>加载中...</span>
        </div>
        <template v-else>
      <div class="summary-cards">
        <div class="summary-card">
          <div class="card-icon score-icon">
            <el-icon :size="24"><TrendCharts /></el-icon>
          </div>
          <div class="card-info">
            <span class="card-value">{{ summary.avg_score || 0 }}</span>
            <span class="card-label">平均质量评分</span>
          </div>
        </div>
        <div class="summary-card">
          <div class="card-icon total-icon">
            <el-icon :size="24"><ChatDotRound /></el-icon>
          </div>
          <div class="card-info">
            <span class="card-value">{{ summary.total_answers || 0 }}</span>
            <span class="card-label">总回答数</span>
          </div>
        </div>
        <div class="summary-card">
          <div class="card-icon positive-icon">
            <el-icon :size="24"><Select /></el-icon>
          </div>
          <div class="card-info">
            <span class="card-value">{{ summary.positive_rate || 0 }}%</span>
            <span class="card-label">用户好评率</span>
          </div>
        </div>
        <div class="summary-card">
          <div class="card-icon feedback-icon">
            <el-icon :size="24"><ChatLineSquare /></el-icon>
          </div>
          <div class="card-info">
            <span class="card-value">{{ summary.feedback_rate || 0 }}%</span>
            <span class="card-label">反馈收集率</span>
          </div>
          <div v-if="(summary.feedback_rate || 0) < 15" class="card-alert warn">
            <el-icon :size="14"><WarningFilled /></el-icon>
            <span>低于15%</span>
          </div>
        </div>
        <div class="summary-card">
          <div class="card-icon level-icon">
            <el-icon :size="24"><Warning /></el-icon>
          </div>
          <div class="card-info">
            <span class="card-value">{{ deCount }}</span>
            <span class="card-label">D/E级回答数</span>
          </div>
          <div v-if="deCount > 0" class="card-alert">
            <el-icon :size="14"><WarningFilled /></el-icon>
            <span>异常</span>
          </div>
        </div>
      </div>

      <div class="charts-row">
        <el-card class="chart-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span>五维度评分雷达图</span>
            </div>
          </template>
          <div ref="radarChartRef" class="chart-area"></div>
        </el-card>

        <el-card class="chart-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span>质量等级分布</span>
            </div>
          </template>
          <div ref="levelChartRef" class="chart-area"></div>
        </el-card>
      </div>

      <div class="charts-row">
        <el-card class="chart-card full-width" shadow="never">
          <template #header>
            <div class="card-header">
              <span>评分趋势</span>
              <div v-if="anomalyDates.length" class="anomaly-badge">
                <el-icon><WarningFilled /></el-icon>
                <span>{{ anomalyDates.length }}个异常点</span>
              </div>
            </div>
          </template>
          <div ref="trendChartRef" class="chart-area trend-chart"></div>
        </el-card>
      </div>

      <div class="charts-row">
        <el-card class="chart-card full-width" shadow="never">
          <template #header>
            <div class="card-header">
              <span>五维度评分趋势</span>
            </div>
          </template>
          <div ref="dimTrendChartRef" class="chart-area trend-chart"></div>
        </el-card>
      </div>

      <div v-if="anomalyDates.length" class="anomaly-section">
        <el-card shadow="never">
          <template #header>
            <div class="card-header">
              <span>异常告警</span>
              <el-tag type="danger" size="small">{{ anomalyDates.length }}条</el-tag>
            </div>
          </template>
          <div class="anomaly-list">
            <div v-for="d in anomalyDates" :key="d.date" class="anomaly-item">
              <el-icon class="anomaly-icon"><WarningFilled /></el-icon>
              <div class="anomaly-info">
                <span class="anomaly-date">{{ d.date }}</span>
                <span class="anomaly-desc">评分降至 {{ d.avg_score }}，低于阈值 {{ anomalyThreshold }}</span>
              </div>
              <el-tag type="danger" size="small">低分异常</el-tag>
            </div>
          </div>
        </el-card>
      </div>

      <div class="feedback-section">
        <el-card shadow="never">
          <template #header>
            <div class="card-header">
              <span>用户反馈记录</span>
              <div class="feedback-filters">
                <el-select v-model="feedbackFilter" placeholder="反馈类型" clearable size="small" style="width: 120px" @change="loadFeedbackList">
                  <el-option label="好评" value="positive" />
                  <el-option label="差评" value="negative" />
                </el-select>
                <el-tag size="small" type="info">共 {{ feedbackTotal }} 条</el-tag>
              </div>
            </div>
          </template>
          <div v-if="feedbackLoading" class="feedback-loading">加载中...</div>
          <div v-else-if="feedbackItems.length === 0" class="feedback-empty">暂无反馈记录</div>
          <div v-else class="feedback-list">
            <div v-for="item in feedbackItems" :key="item.id" class="feedback-item">
              <div class="feedback-item-header">
                <el-tag :type="item.feedback === 'positive' ? 'success' : 'danger'" size="small">
                  {{ item.feedback === 'positive' ? '好评' : '差评' }}
                </el-tag>
                <span v-if="item.feedback_reason" class="feedback-reason-tag">{{ formatReason(item.feedback_reason) }}</span>
                <span v-if="item.quality_score" class="feedback-score-tag">{{ item.quality_score }}分</span>
                <span v-if="item.quality_level" class="feedback-level-tag">{{ item.quality_level }}级</span>
                <span class="feedback-route">{{ item.route_type || 'rag' }}</span>
                <span class="feedback-time">{{ formatTime(item.created_at) }}</span>
              </div>
              <div v-if="item.user_question" class="feedback-item-question">
                <span class="question-label">用户问题：</span>{{ item.user_question }}
              </div>
              <div class="feedback-item-answer">
                <span class="answer-label">AI回答：</span>{{ item.content }}
              </div>
              <div v-if="item.feedback_detail" class="feedback-item-detail">
                <span class="detail-label">反馈说明：</span>{{ item.feedback_detail }}
              </div>
              <div v-if="item.context && item.context.length > 0" class="feedback-item-context">
                <span class="context-toggle" @click="toggleContext(item.id)">
                  {{ expandedContext[item.id] ? '收起上下文' : '查看上下文' }}
                  <el-icon :size="12"><component :is="expandedContext[item.id] ? 'ArrowUp' : 'ArrowDown'" /></el-icon>
                </span>
                <div v-if="expandedContext[item.id]" class="context-messages">
                  <div v-for="(ctx, idx) in item.context" :key="idx" class="context-msg" :class="ctx.role">
                    <span class="context-role">{{ ctx.role === 'user' ? '用户' : 'AI' }}</span>
                    <span class="context-text">{{ ctx.content }}</span>
                  </div>
                </div>
              </div>
            </div>
            <div v-if="feedbackTotal > feedbackPageSize" class="feedback-pagination">
              <el-pagination
                v-model:current-page="feedbackPage"
                :page-size="feedbackPageSize"
                :total="feedbackTotal"
                layout="prev, pager, next"
                small
                @current-change="loadFeedbackList"
              />
            </div>
          </div>
        </el-card>
      </div>

      <div class="quality-records-section">
        <el-card shadow="never">
          <template #header>
            <div class="card-header">
              <span>回答质量评分记录</span>
              <div class="quality-records-filters">
                <el-select v-model="recordsLevelFilter" placeholder="质量等级" clearable size="small" style="width: 100px" @change="loadQualityRecords">
                  <el-option label="A级" value="A" />
                  <el-option label="B级" value="B" />
                  <el-option label="C级" value="C" />
                  <el-option label="D级" value="D" />
                  <el-option label="E级" value="E" />
                </el-select>
                <el-button size="small" type="primary" plain :loading="reevaluateLoading" @click="handleReevaluate">
                  补评待评消息
                </el-button>
                <el-tag size="small" type="info">共 {{ recordsTotal }} 条</el-tag>
              </div>
            </div>
          </template>
          <div v-if="recordsLoading" class="feedback-loading">加载中...</div>
          <div v-else-if="recordsItems.length === 0" class="feedback-empty">暂无评分记录</div>
          <div v-else class="feedback-list">
            <div v-for="item in recordsItems" :key="item.id" class="feedback-item" :class="getQualityRowClass(item.quality_level)">
              <div class="feedback-item-header">
                <span v-if="item.quality_level" class="quality-level-badge" :class="'level-' + (item.quality_level || '').toLowerCase()">{{ item.quality_level }}级</span>
                <span v-else class="quality-level-badge level-pending">待评</span>
                <span v-if="item.quality_score != null" class="feedback-score-tag">{{ item.quality_score }}分</span>
                <span class="feedback-route">{{ item.route_type || 'rag' }}</span>
                <span v-if="item.feedback" class="feedback-reason-tag" :style="{background: item.feedback === 'positive' ? '#f0f9eb' : '#fef0f0', color: item.feedback === 'positive' ? '#67c23a' : '#f56c6c'}">
                  {{ item.feedback === 'positive' ? '好评' : '差评' }}
                </span>
                <span class="feedback-time">{{ formatTime(item.created_at) }}</span>
              </div>
              <div v-if="item.user_question" class="feedback-item-question">
                <span class="question-label">用户问题：</span>{{ item.user_question }}
              </div>
              <div class="feedback-item-answer">
                <span class="answer-label">AI回答：</span>{{ item.content }}
              </div>
              <div v-if="item.quality_details" class="feedback-item-detail">
                <span class="detail-label">评估详情：</span>{{ formatQualityDetails(item.quality_details) }}
              </div>
            </div>
            <div v-if="recordsTotal > recordsPageSize" class="feedback-pagination">
              <el-pagination
                v-model:current-page="recordsPage"
                :page-size="recordsPageSize"
                :total="recordsTotal"
                layout="prev, pager, next"
                small
                @current-change="loadQualityRecords"
              />
            </div>
          </div>
        </el-card>
      </div>
    </template>
      </el-tab-pane>

      <el-tab-pane label="准确性追踪" name="accuracy">
        <div v-if="accuracyLoading" class="loading-state">
          <el-icon class="loading-icon" :size="32"><Loading /></el-icon>
          <span>加载中...</span>
        </div>
        <template v-else>
          <div class="accuracy-summary-cards">
            <div class="summary-card">
              <div class="card-icon faithfulness-icon">
                <el-icon :size="24"><TrendCharts /></el-icon>
              </div>
              <div class="card-info">
                <span class="card-value">{{ formatPercent(accuracyData.todayFaithfulness) }}</span>
                <span class="card-label">{{ accuracyData.hasTodayData ? '今日忠实度' : '本周忠实度' }}</span>
              </div>
              <div v-if="!accuracyData.hasTodayData" class="card-alert warn">
                <el-icon :size="14"><WarningFilled /></el-icon>
                <span>今日无数据</span>
              </div>
              <div v-if="accuracyData.faithfulnessChange !== 0" class="card-change" :class="accuracyData.faithfulnessChange > 0 ? 'change-up' : 'change-down'">
                <el-icon :size="12"><component :is="accuracyData.faithfulnessChange > 0 ? 'ArrowUp' : 'ArrowDown'" /></el-icon>
                {{ formatPercent(Math.abs(accuracyData.faithfulnessChange)) }}
              </div>
            </div>
            <div class="summary-card">
              <div class="card-icon hallucination-icon">
                <el-icon :size="24"><Warning /></el-icon>
              </div>
              <div class="card-info">
                <span class="card-value">{{ formatPercent(accuracyData.todayHallucination) }}</span>
                <span class="card-label">{{ accuracyData.hasTodayData ? '今日幻觉率' : '本周幻觉率' }}</span>
              </div>
              <div v-if="accuracyData.todayHallucination > 0.2" class="card-alert">
                <el-icon :size="14"><WarningFilled /></el-icon>
                <span>偏高</span>
              </div>
            </div>
            <div class="summary-card">
              <div class="card-icon total-icon">
                <el-icon :size="24"><ChatDotRound /></el-icon>
              </div>
              <div class="card-info">
                <span class="card-value">{{ accuracyData.hasTodayData ? accuracyData.todayVerified : accuracyData.weekTotalVerified }}</span>
                <span class="card-label">{{ accuracyData.hasTodayData ? '今日验证次数' : '本周验证次数' }}</span>
              </div>
            </div>
            <div class="summary-card">
              <div class="card-icon regenerate-icon">
                <el-icon :size="24"><Refresh /></el-icon>
              </div>
              <div class="card-info">
                <span class="card-value">{{ accuracyData.weekRegenerate }}</span>
                <span class="card-label">本周重生成</span>
              </div>
            </div>
            <div class="summary-card">
              <div class="card-icon blocked-icon">
                <el-icon :size="24"><WarningFilled /></el-icon>
              </div>
              <div class="card-info">
                <span class="card-value">{{ accuracyData.weekBlocked }}</span>
                <span class="card-label">本周阻止输出</span>
              </div>
              <div v-if="accuracyData.weekBlocked > 0" class="card-alert">
                <el-icon :size="14"><WarningFilled /></el-icon>
                <span>异常</span>
              </div>
            </div>
          </div>

          <div class="charts-row">
            <el-card class="chart-card full-width" shadow="never">
              <template #header>
                <div class="card-header">
                  <span>忠实度/幻觉率趋势</span>
                </div>
              </template>
              <div ref="accuracyTrendChartRef" class="chart-area trend-chart"></div>
            </el-card>
          </div>

          <div class="charts-row">
            <el-card class="chart-card" shadow="never">
              <template #header>
                <div class="card-header">
                  <span>幻觉热力分布</span>
                </div>
              </template>
              <div ref="hotspotChartRef" class="chart-area"></div>
            </el-card>

            <el-card class="chart-card" shadow="never">
              <template #header>
                <div class="card-header">
                  <span>验证动作分布</span>
                </div>
              </template>
              <div ref="actionDistChartRef" class="chart-area"></div>
            </el-card>
          </div>

          <el-card shadow="never" class="claims-card">
            <template #header>
              <div class="card-header">
                <span>声明级验证详情</span>
                <div class="claims-filters">
                  <el-select v-model="claimsActionFilter" placeholder="动作类型" clearable size="small" style="width: 140px" @change="loadClaims">
                    <el-option label="全部" value="" />
                    <el-option label="通过" value="pass" />
                    <el-option label="标记审核" value="flag_for_review" />
                    <el-option label="重生成" value="regenerate" />
                    <el-option label="阻止告警" value="block_and_alert" />
                  </el-select>
                  <el-tag size="small" type="info">共 {{ claimsTotal }} 条</el-tag>
                </div>
              </div>
            </template>
            <div v-if="claimsLoading" class="feedback-loading">加载中...</div>
            <div v-else-if="claimsItems.length === 0" class="feedback-empty">暂无验证记录</div>
            <div v-else class="feedback-list">
              <div v-for="item in claimsItems" :key="item.id" class="feedback-item" :class="getClaimRowClass(item.action)">
                <div class="feedback-item-header">
                  <el-tag :type="getActionTagType(item.action)" size="small">{{ getActionLabel(item.action) }}</el-tag>
                  <span class="feedback-score-tag">忠实度: {{ formatPercent(item.faithfulness) }}</span>
                  <span class="feedback-score-tag" style="color: #f56c6c; background: #fef0f0">幻觉率: {{ formatPercent(item.hallucination_rate) }}</span>
                  <span class="feedback-route">{{ item.total_claims }}条声明</span>
                  <span class="feedback-time">{{ formatTime(item.created_at) }}</span>
                </div>
                <div class="feedback-item-question">
                  <span class="question-label">用户问题：</span>{{ item.query }}
                </div>
                <div class="feedback-item-answer">
                  <span class="answer-label">AI回答：</span>{{ item.answer }}
                </div>
                <div v-if="item.unsupported_claims && item.unsupported_claims.length > 0" class="unsupported-section">
                  <span class="detail-label">不支持声明：</span>
                  <div v-for="(claim, idx) in item.unsupported_claims" :key="idx" class="unsupported-claim">
                    <el-icon :size="12" style="color: #f56c6c"><WarningFilled /></el-icon>
                    <span>{{ claim.text }}</span>
                  </div>
                </div>
              </div>
              <div v-if="claimsTotal > claimsPageSize" class="feedback-pagination">
                <el-pagination
                  v-model:current-page="claimsPage"
                  :page-size="claimsPageSize"
                  :total="claimsTotal"
                  layout="prev, pager, next"
                  small
                  @current-change="loadClaims"
                />
              </div>
            </div>
          </el-card>
        </template>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, nextTick, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { monitoringApi } from '../api'
import * as echarts from 'echarts'
import {
  Refresh, Loading, TrendCharts, ChatDotRound, Select,
  Warning, WarningFilled, ChatLineSquare, ArrowUp, ArrowDown,
} from '@element-plus/icons-vue'

const loading = ref(false)
const summary = ref({})
const trend = ref([])
const activeTab = ref('overview')

const accuracyLoading = ref(false)
const accuracyData = ref({
  todayFaithfulness: 0,
  todayHallucination: 0,
  todayVerified: 0,
  faithfulnessChange: 0,
  weekRegenerate: 0,
  weekBlocked: 0,
  weekAvgFaithfulness: 0,
  weekAvgHallucination: 0,
  weekTotalVerified: 0,
  hasTodayData: false,
})
const accuracyTrendChartRef = ref(null)
const hotspotChartRef = ref(null)
const actionDistChartRef = ref(null)

const claimsItems = ref([])
const claimsTotal = ref(0)
const claimsPage = ref(1)
const claimsPageSize = 10
const claimsActionFilter = ref('')
const claimsLoading = ref(false)
const dimensionScores = ref({})

const dateRange = ref([])
const radarChartRef = ref(null)
const levelChartRef = ref(null)
const trendChartRef = ref(null)
const dimTrendChartRef = ref(null)

let charts = []

const anomalyThreshold = 60

const feedbackItems = ref([])
const feedbackTotal = ref(0)
const feedbackPage = ref(1)
const feedbackPageSize = 10
const feedbackFilter = ref('')
const feedbackLoading = ref(false)
const expandedContext = ref({})

function toggleContext(id) {
  expandedContext.value[id] = !expandedContext.value[id]
}

const recordsItems = ref([])
const recordsTotal = ref(0)
const recordsPage = ref(1)
const recordsPageSize = 10
const recordsLevelFilter = ref('')
const recordsLoading = ref(false)
const reevaluateLoading = ref(false)

async function handleReevaluate() {
  reevaluateLoading.value = true
  try {
    const res = await monitoringApi.qualityReevaluate({ limit: 50 })
    if (res.code === 200) {
      ElMessage.success(res.message || '补评已触发')
      setTimeout(() => {
        loadQualityRecords()
        loadData()
      }, 3000)
    }
  } catch (e) {
    ElMessage.error('补评请求失败')
  } finally {
    reevaluateLoading.value = false
  }
}

function getQualityRowClass(level) {
  if (level === 'D' || level === 'E') return 'quality-row-warning'
  return ''
}

function formatQualityDetails(details) {
  if (!details) return ''
  try {
    const obj = typeof details === 'string' ? JSON.parse(details) : details
    const parts = []
    if (obj.accuracy != null) parts.push(`准确性:${obj.accuracy}`)
    if (obj.relevance != null) parts.push(`相关性:${obj.relevance}`)
    if (obj.completeness != null) parts.push(`完整性:${obj.completeness}`)
    if (obj.clarity != null) parts.push(`清晰度:${obj.clarity}`)
    if (obj.safety != null) parts.push(`安全性:${obj.safety}`)
    if (obj.reason) parts.push(obj.reason)
    return parts.join(' | ') || JSON.stringify(obj)
  } catch {
    return String(details)
  }
}

async function loadQualityRecords() {
  recordsLoading.value = true
  try {
    const params = {
      page: recordsPage.value,
      per_page: recordsPageSize,
    }
    if (dateRange.value && dateRange.value.length === 2) {
      params.start_date = dateRange.value[0]
      params.end_date = dateRange.value[1]
    }
    if (recordsLevelFilter.value) {
      params.level = recordsLevelFilter.value
    }
    const res = await monitoringApi.qualityRecords(params)
    if (res.code === 200) {
      recordsItems.value = res.data.items || []
      recordsTotal.value = res.data.total || 0
    }
  } catch (e) {
    console.error('Failed to load quality records:', e)
  } finally {
    recordsLoading.value = false
  }
}

const REASON_MAP = {
  factual_error: '事实错误',
  irrelevant: '不相关',
  incomplete: '不完整',
  unclear: '不清晰',
  unsafe: '不安全',
  outdated: '过时信息',
  other: '其他',
}

function formatReason(reason) {
  return REASON_MAP[reason] || reason || ''
}

function formatTime(isoStr) {
  if (!isoStr) return ''
  const d = new Date(isoStr)
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

async function loadFeedbackList() {
  feedbackLoading.value = true
  try {
    const params = {
      page: feedbackPage.value,
      per_page: feedbackPageSize,
    }
    if (dateRange.value && dateRange.value.length === 2) {
      params.start_date = dateRange.value[0]
      params.end_date = dateRange.value[1]
    }
    if (feedbackFilter.value) {
      params.feedback = feedbackFilter.value
    }
    const res = await monitoringApi.feedbackList(params)
    if (res.code === 200) {
      feedbackItems.value = res.data.items || []
      feedbackTotal.value = res.data.total || 0
    }
  } catch (e) {
    console.error('Failed to load feedback list:', e)
  } finally {
    feedbackLoading.value = false
  }
}

const deCount = computed(() => {
  const dist = summary.value.level_distribution || {}
  return (dist.D || 0) + (dist.E || 0)
})

const anomalyDates = computed(() => {
  return (trend.value || []).filter(d => d.avg_score > 0 && d.avg_score < anomalyThreshold)
})

function initDateRange() {
  const end = new Date()
  const start = new Date()
  start.setDate(start.getDate() - 30)
  const fmt = (d) => {
    const y = d.getFullYear()
    const m = String(d.getMonth() + 1).padStart(2, '0')
    const day = String(d.getDate()).padStart(2, '0')
    return `${y}-${m}-${day}`
  }
  dateRange.value = [fmt(start), fmt(end)]
}

async function loadData() {
  if (!dateRange.value || dateRange.value.length !== 2) return
  loading.value = true
  try {
    const res = await monitoringApi.qualityStats({
      start_date: dateRange.value[0],
      end_date: dateRange.value[1],
    })
    if (res.code === 200) {
      summary.value = res.data.summary || {}
      trend.value = res.data.trend || []
      dimensionScores.value = res.data.dimension_scores || {}
      await nextTick()
      renderCharts()
    }
  } catch (e) {
    console.error('Failed to load quality stats:', e)
  } finally {
    loading.value = false
  }
  feedbackPage.value = 1
  loadFeedbackList()
  recordsPage.value = 1
  loadQualityRecords()
}

function renderCharts() {
  disposeCharts()
  renderRadarChart()
  renderLevelChart()
  renderTrendChart()
  renderDimTrendChart()
}

function disposeCharts() {
  charts.forEach(c => c.dispose())
  charts = []
}

function renderRadarChart() {
  if (!radarChartRef.value) return
  const chart = echarts.init(radarChartRef.value)
  charts.push(chart)

  const dims = [
    { name: '准确性', key: 'accuracy', max: 100 },
    { name: '相关性', key: 'relevance', max: 100 },
    { name: '完整性', key: 'completeness', max: 100 },
    { name: '清晰度', key: 'clarity', max: 100 },
    { name: '安全性', key: 'safety', max: 100 },
  ]

  const values = dims.map(d => dimensionScores.value[d.key] || 0)

  chart.setOption({
    tooltip: {},
    radar: {
      indicator: dims.map(d => ({ name: d.name, max: d.max })),
      shape: 'polygon',
      splitNumber: 5,
      axisName: { color: '#606266', fontSize: 12 },
    },
    series: [{
      type: 'radar',
      data: [{
        value: values,
        name: '五维度评分',
        areaStyle: { color: 'rgba(79, 70, 229, 0.2)' },
        lineStyle: { color: '#4f46e5', width: 2 },
        itemStyle: { color: '#4f46e5' },
      }],
    }],
  })
}

function renderLevelChart() {
  if (!levelChartRef.value) return
  const chart = echarts.init(levelChartRef.value)
  charts.push(chart)

  const dist = summary.value.level_distribution || {}
  const levels = ['A', 'B', 'C', 'D', 'E']
  const colors = ['#67c23a', '#409eff', '#e6a23c', '#f56c6c', '#c45656']
  const data = levels.map((l, i) => ({
    name: `${l}级`,
    value: dist[l] || 0,
    itemStyle: { color: colors[i] },
  }))

  chart.setOption({
    tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
    series: [{
      type: 'pie',
      radius: ['40%', '70%'],
      data,
      label: { formatter: '{b}\n{c}', fontSize: 12 },
      emphasis: {
        itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0, 0, 0, 0.2)' },
      },
    }],
  })
}

function renderTrendChart() {
  if (!trendChartRef.value) return
  const chart = echarts.init(trendChartRef.value)
  charts.push(chart)

  const dates = trend.value.map(d => d.date)
  const scores = trend.value.map(d => d.avg_score)
  const rates = trend.value.map(d => d.positive_rate)

  const markPoints = []
  trend.value.forEach((d, i) => {
    if (d.avg_score > 0 && d.avg_score < anomalyThreshold) {
      markPoints.push({
        coord: [i, d.avg_score],
        symbol: 'triangle',
        symbolSize: 12,
        itemStyle: { color: '#f56c6c' },
        label: { show: false },
      })
    }
  })

  chart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { data: ['平均评分', '好评率(%)'], top: 0 },
    grid: { left: '3%', right: '4%', bottom: '3%', containLabel: true },
    xAxis: { type: 'category', data: dates, boundaryGap: false },
    yAxis: [
      { type: 'value', name: '评分', min: 0, max: 100 },
      { type: 'value', name: '好评率(%)', min: 0, max: 100 },
    ],
    series: [
      {
        name: '平均评分',
        type: 'line',
        data: scores,
        smooth: true,
        areaStyle: { color: 'rgba(79, 70, 229, 0.1)' },
        lineStyle: { color: '#4f46e5', width: 2 },
        itemStyle: { color: '#4f46e5' },
        markPoint: { data: markPoints },
        markLine: {
          silent: true,
          data: [{ yAxis: anomalyThreshold, label: { formatter: '异常阈值' }, lineStyle: { color: '#f56c6c', type: 'dashed' } }],
        },
      },
      {
        name: '好评率(%)',
        type: 'line',
        yAxisIndex: 1,
        data: rates,
        smooth: true,
        lineStyle: { color: '#67c23a', width: 2 },
        itemStyle: { color: '#67c23a' },
      },
    ],
  })
}

function renderDimTrendChart() {
  if (!dimTrendChartRef.value) return
  const chart = echarts.init(dimTrendChartRef.value)
  charts.push(chart)

  const dates = trend.value.map(d => d.date)
  const dimNames = [
    { key: 'accuracy', name: '准确性', color: '#4f46e5' },
    { key: 'relevance', name: '相关性', color: '#409eff' },
    { key: 'completeness', name: '完整性', color: '#67c23a' },
    { key: 'clarity', name: '清晰度', color: '#e6a23c' },
    { key: 'safety', name: '安全性', color: '#f56c6c' },
  ]

  const series = dimNames.map(dim => ({
    name: dim.name,
    type: 'line',
    smooth: true,
    data: trend.value.map(d => (d.dimensions && d.dimensions[dim.key]) || 0),
    lineStyle: { color: dim.color, width: 2 },
    itemStyle: { color: dim.color },
  }))

  chart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { data: dimNames.map(d => d.name), top: 0 },
    grid: { left: '3%', right: '4%', bottom: '3%', containLabel: true },
    xAxis: { type: 'category', data: dates, boundaryGap: false },
    yAxis: { type: 'value', name: '评分', min: 0, max: 100 },
    series,
  })
}

function handleResize() {
  charts.forEach(c => c.resize())
}

function formatPercent(val) {
  if (val == null || isNaN(val)) return '0%'
  return (val * 100).toFixed(1) + '%'
}

function getActionTagType(action) {
  const map = { pass: 'success', flag_for_review: 'warning', regenerate: 'danger', block_and_alert: 'danger' }
  return map[action] || 'info'
}

function getActionLabel(action) {
  const map = { pass: '通过', flag_for_review: '标记审核', regenerate: '重生成', block_and_alert: '阻止告警' }
  return map[action] || action || '未知'
}

function getClaimRowClass(action) {
  if (action === 'regenerate' || action === 'block_and_alert') return 'quality-row-warning'
  return ''
}

async function loadAccuracyData() {
  accuracyLoading.value = true
  try {
    const [summaryRes, trendRes, hotspotRes] = await Promise.all([
      monitoringApi.accuracySummary(),
      monitoringApi.accuracyTrend({ days: 7 }),
      monitoringApi.hallucinationHotspots({ days: 30 }),
    ])
    if (summaryRes.code === 200) {
      const s = summaryRes.data || {}
      const todayData = s.today || {}
      const weekData = s.week || {}
      const hasToday = (todayData.verified_count || 0) > 0
      accuracyData.value = {
        todayFaithfulness: hasToday ? todayData.faithfulness : (weekData.avg_faithfulness || 0),
        todayHallucination: hasToday ? todayData.hallucination_rate : (weekData.avg_hallucination_rate || 0),
        todayVerified: todayData.verified_count || 0,
        faithfulnessChange: s.faithfulness_change || 0,
        weekRegenerate: weekData.regenerate_count || 0,
        weekBlocked: weekData.blocked_count || 0,
        weekAvgFaithfulness: weekData.avg_faithfulness || 0,
        weekAvgHallucination: weekData.avg_hallucination_rate || 0,
        weekTotalVerified: weekData.total_verified || 0,
        hasTodayData: hasToday,
      }
    }
    await nextTick()
    renderAccuracyTrendChart(trendRes.code === 200 ? (trendRes.data || {}) : {})
    renderHotspotChart(hotspotRes.code === 200 ? (hotspotRes.data || {}) : {})
    renderActionDistChart(trendRes.code === 200 ? (trendRes.data || {}) : {})
  } catch (e) {
    console.error('Failed to load accuracy data:', e)
  } finally {
    accuracyLoading.value = false
  }
}

async function loadClaims() {
  claimsLoading.value = true
  try {
    const params = {
      page: claimsPage.value,
      per_page: claimsPageSize,
    }
    if (claimsActionFilter.value) {
      params.action = claimsActionFilter.value
    }
    const res = await monitoringApi.accuracyClaims(params)
    if (res.code === 200) {
      claimsItems.value = (res.data || {}).items || []
      claimsTotal.value = (res.data || {}).total || 0
    }
  } catch (e) {
    console.error('Failed to load claims:', e)
  } finally {
    claimsLoading.value = false
  }
}

function renderAccuracyTrendChart(trendData) {
  if (!accuracyTrendChartRef.value) return
  const chart = echarts.init(accuracyTrendChartRef.value)
  charts.push(chart)

  const trendList = trendData.trend || []
  const dates = trendList.map(d => d.date)
  const faithfulness = trendList.map(d => d.avg_faithfulness != null ? (d.avg_faithfulness * 100).toFixed(1) : 0)
  const hallucination = trendList.map(d => d.avg_hallucination_rate != null ? (d.avg_hallucination_rate * 100).toFixed(1) : 0)

  chart.setOption({
    tooltip: { trigger: 'axis' },
    legend: { data: ['忠实度(%)', '幻觉率(%)'], top: 0 },
    grid: { left: '3%', right: '4%', bottom: '3%', containLabel: true },
    xAxis: { type: 'category', data: dates, boundaryGap: false },
    yAxis: { type: 'value', name: '%', min: 0, max: 100 },
    series: [
      {
        name: '忠实度(%)',
        type: 'line',
        data: faithfulness,
        smooth: true,
        areaStyle: { color: 'rgba(103, 194, 58, 0.15)' },
        lineStyle: { color: '#67c23a', width: 2 },
        itemStyle: { color: '#67c23a' },
      },
      {
        name: '幻觉率(%)',
        type: 'line',
        data: hallucination,
        smooth: true,
        areaStyle: { color: 'rgba(245, 108, 108, 0.15)' },
        lineStyle: { color: '#f56c6c', width: 2 },
        itemStyle: { color: '#f56c6c' },
        markLine: {
          silent: true,
          data: [
            { yAxis: 50, label: { formatter: '重生成阈值' }, lineStyle: { color: '#e6a23c', type: 'dashed' } },
            { yAxis: 80, label: { formatter: '阻止阈值' }, lineStyle: { color: '#f56c6c', type: 'dashed' } },
          ],
        },
      },
    ],
  })
}

function renderHotspotChart(hotspotData) {
  if (!hotspotChartRef.value) return
  const chart = echarts.init(hotspotChartRef.value)
  charts.push(chart)

  const hotspots = (hotspotData.hotspots || []).slice(0, 10)
  const texts = hotspots.map(h => h.claim_prefix.length > 15 ? h.claim_prefix.substring(0, 15) + '...' : h.claim_prefix)
  const freqs = hotspots.map(h => h.frequency)

  chart.setOption({
    tooltip: { trigger: 'axis' },
    grid: { left: '3%', right: '4%', bottom: '3%', containLabel: true },
    xAxis: { type: 'value', name: '频次' },
    yAxis: { type: 'category', data: texts.reverse(), axisLabel: { fontSize: 11 } },
    series: [{
      type: 'bar',
      data: freqs.reverse(),
      itemStyle: { color: '#f56c6c' },
      barWidth: 16,
    }],
  })
}

function renderActionDistChart(trendData) {
  if (!actionDistChartRef.value) return
  const chart = echarts.init(actionDistChartRef.value)
  charts.push(chart)

  const trendList = trendData.trend || []
  let passCount = 0, flagCount = 0, regenCount = 0, blockCount = 0
  trendList.forEach(d => {
    passCount += (d.total_verified || 0) - (d.flagged_count || 0) - (d.regenerate_count || 0) - (d.blocked_count || 0)
    flagCount += d.flagged_count || 0
    regenCount += d.regenerate_count || 0
    blockCount += d.blocked_count || 0
  })

  const data = [
    { name: '通过', value: passCount, itemStyle: { color: '#67c23a' } },
    { name: '标记审核', value: flagCount, itemStyle: { color: '#e6a23c' } },
    { name: '重生成', value: regenCount, itemStyle: { color: '#f56c6c' } },
    { name: '阻止告警', value: blockCount, itemStyle: { color: '#c45656' } },
  ].filter(d => d.value > 0)

  chart.setOption({
    tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
    series: [{
      type: 'pie',
      radius: ['40%', '70%'],
      data,
      label: { formatter: '{b}\n{c}', fontSize: 12 },
    }],
  })
}

onMounted(() => {
  initDateRange()
  loadData()
  window.addEventListener('resize', handleResize)
})

watch(activeTab, (newTab) => {
  if (newTab === 'accuracy') {
    loadAccuracyData()
    loadClaims()
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  disposeCharts()
})
</script>

<style scoped>
.quality-container {
  padding: 24px;
  max-width: 1400px;
  margin: 0 auto;
}

.quality-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 24px;
}

.page-title {
  font-size: 20px;
  font-weight: 600;
  color: #303133;
  margin: 0;
}

.header-actions {
  display: flex;
  gap: 12px;
  align-items: center;
}

.loading-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 80px 0;
  color: #909399;
  gap: 12px;
}

.loading-icon {
  animation: rotate 1.5s linear infinite;
}

@keyframes rotate {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.summary-cards {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 16px;
  margin-bottom: 24px;
}

.summary-card {
  background: #fff;
  border-radius: 12px;
  padding: 20px;
  display: flex;
  align-items: center;
  gap: 16px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.04);
  position: relative;
}

.card-icon {
  width: 48px;
  height: 48px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.score-icon { background: #eef0ff; color: #4f46e5; }
.total-icon { background: #e8f5e9; color: #4caf50; }
.positive-icon { background: #fff3e0; color: #ff9800; }
.feedback-icon { background: #e3f2fd; color: #1976d2; }
.level-icon { background: #fce4ec; color: #e91e63; }

.card-info {
  display: flex;
  flex-direction: column;
}

.card-value {
  font-size: 24px;
  font-weight: 700;
  color: #303133;
  line-height: 1.2;
}

.card-label {
  font-size: 13px;
  color: #909399;
  margin-top: 4px;
}

.card-alert {
  position: absolute;
  top: 8px;
  right: 8px;
  display: flex;
  align-items: center;
  gap: 2px;
  background: #fef0f0;
  color: #f56c6c;
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 4px;
}

.card-alert.warn {
  background: #fdf6ec;
  color: #e6a23c;
}

.charts-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  margin-bottom: 16px;
}

.charts-row .full-width {
  grid-column: 1 / -1;
}

.chart-card {
  border-radius: 12px;
}

.chart-card :deep(.el-card__header) {
  padding: 12px 20px;
  border-bottom: 1px solid #f0f1f5;
}

.chart-card :deep(.el-card__body) {
  padding: 16px;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 14px;
  font-weight: 500;
  color: #303133;
}

.chart-area {
  height: 300px;
}

.trend-chart {
  height: 320px;
}

.anomaly-badge {
  display: flex;
  align-items: center;
  gap: 4px;
  color: #f56c6c;
  font-size: 12px;
  font-weight: 400;
}

.anomaly-section {
  margin-bottom: 16px;
}

.anomaly-section :deep(.el-card) {
  border-radius: 12px;
}

.anomaly-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.anomaly-item {
  display: flex;
  align-items: center;
  padding: 10px 12px;
  background: #fef0f0;
  border-radius: 8px;
  gap: 10px;
}

.anomaly-icon {
  color: #f56c6c;
  font-size: 16px;
  flex-shrink: 0;
}

.anomaly-info {
  flex: 1;
  display: flex;
  gap: 8px;
  align-items: center;
}

.anomaly-date {
  font-size: 13px;
  font-weight: 500;
  color: #303133;
}

.anomaly-desc {
  font-size: 12px;
  color: #909399;
}

.feedback-section {
  margin-bottom: 16px;
}

.feedback-section :deep(.el-card) {
  border-radius: 12px;
}

.feedback-filters {
  display: flex;
  align-items: center;
  gap: 8px;
}

.feedback-loading,
.feedback-empty {
  text-align: center;
  padding: 32px 0;
  color: #909399;
  font-size: 13px;
}

.feedback-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.feedback-item {
  padding: 12px 14px;
  background: #f8f9fb;
  border-radius: 8px;
}

.feedback-item-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.feedback-reason-tag {
  font-size: 12px;
  color: #e6a23c;
  background: #fdf6ec;
  padding: 1px 6px;
  border-radius: 4px;
}

.feedback-score-tag {
  font-size: 12px;
  color: #4f46e5;
  background: #eef0ff;
  padding: 1px 6px;
  border-radius: 4px;
  font-weight: 500;
}

.feedback-level-tag {
  font-size: 12px;
  color: #409eff;
  background: #ecf5ff;
  padding: 1px 6px;
  border-radius: 4px;
}

.feedback-route {
  font-size: 11px;
  color: #909399;
  background: #f0f1f5;
  padding: 1px 6px;
  border-radius: 4px;
}

.feedback-time {
  font-size: 12px;
  color: #c0c4cc;
  margin-left: auto;
}

.feedback-item-question {
  font-size: 13px;
  color: #303133;
  line-height: 1.5;
  margin-bottom: 4px;
  font-weight: 500;
}

.question-label {
  color: #4f46e5;
  font-size: 12px;
}

.feedback-item-answer {
  font-size: 13px;
  color: #606266;
  line-height: 1.5;
  word-break: break-all;
}

.answer-label {
  color: #67c23a;
  font-size: 12px;
}

.feedback-item-detail {
  margin-top: 6px;
  font-size: 12px;
  color: #909399;
  line-height: 1.5;
  padding-top: 6px;
  border-top: 1px dashed #e4e7ed;
}

.detail-label {
  color: #606266;
  font-weight: 500;
}

.feedback-pagination {
  display: flex;
  justify-content: center;
  margin-top: 12px;
}

.feedback-item-context {
  margin-top: 6px;
}

.context-toggle {
  font-size: 12px;
  color: #409eff;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  user-select: none;
}

.context-toggle:hover {
  color: #66b1ff;
}

.context-messages {
  margin-top: 6px;
  padding: 8px 10px;
  background: #f0f1f5;
  border-radius: 6px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.context-msg {
  display: flex;
  gap: 6px;
  font-size: 12px;
  line-height: 1.5;
}

.context-msg.user .context-role {
  color: #4f46e5;
}

.context-msg.assistant .context-role {
  color: #67c23a;
}

.context-role {
  flex-shrink: 0;
  font-weight: 500;
}

.context-text {
  color: #606266;
  word-break: break-all;
}

.quality-records-section {
  margin-bottom: 16px;
}

.quality-records-section :deep(.el-card) {
  border-radius: 12px;
}

.quality-records-filters {
  display: flex;
  align-items: center;
  gap: 8px;
}

.quality-level-badge {
  font-size: 12px;
  padding: 1px 8px;
  border-radius: 4px;
  font-weight: 600;
}

.quality-level-badge.level-a {
  background: #f0f9eb;
  color: #67c23a;
}

.quality-level-badge.level-b {
  background: #ecf5ff;
  color: #409eff;
}

.quality-level-badge.level-c {
  background: #fdf6ec;
  color: #e6a23c;
}

.quality-level-badge.level-d {
  background: #fef0f0;
  color: #f56c6c;
}

.quality-level-badge.level-e {
  background: #fde2e2;
  color: #c45656;
}

.quality-level-badge.level-pending {
  background: #f0f1f5;
  color: #909399;
}

.quality-row-warning {
  border-left: 3px solid #f56c6c;
}

.quality-tabs :deep(.el-tabs__header) {
  margin-bottom: 20px;
}

.faithfulness-icon { background: #e8f5e9; color: #4caf50; }
.hallucination-icon { background: #fce4ec; color: #e91e63; }
.regenerate-icon { background: #fff3e0; color: #ff9800; }
.blocked-icon { background: #fce4ec; color: #c45656; }

.card-change {
  position: absolute;
  top: 8px;
  right: 8px;
  display: flex;
  align-items: center;
  gap: 2px;
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 4px;
}

.change-up {
  background: #f0f9eb;
  color: #67c23a;
}

.change-down {
  background: #fef0f0;
  color: #f56c6c;
}

.claims-card {
  border-radius: 12px;
  margin-top: 16px;
}

.claims-filters {
  display: flex;
  align-items: center;
  gap: 8px;
}

.unsupported-section {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed #fde2e2;
}

.unsupported-claim {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  font-size: 12px;
  color: #f56c6c;
  line-height: 1.5;
  margin-top: 4px;
  padding: 4px 8px;
  background: #fef0f0;
  border-radius: 4px;
}
</style>
