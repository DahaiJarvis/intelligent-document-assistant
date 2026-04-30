<template>
  <div class="wf-node wf-node-retrieval">
    <Handle type="target" :position="Position.Top" />
    <div class="node-body">
      <div class="node-header">
        <span class="node-icon">📚</span>
        <span class="node-label">{{ data.label || '知识检索' }}</span>
      </div>
      <div class="node-detail">
        <span class="detail-tag">Top {{ data.top_k ?? 5 }}</span>
        <span class="detail-tag">≥{{ data.score_threshold ?? 0.5 }}</span>
      </div>
    </div>
    <Handle type="source" :position="Position.Bottom" />
  </div>
</template>

<script setup>
import { Handle, Position } from '@vue-flow/core'
defineProps({ data: { type: Object, default: () => ({}) } })
</script>

<style scoped>
.wf-node-retrieval {
  background: #fffbeb;
  border: 2px solid #f59e0b;
  border-radius: 8px;
  padding: 10px 16px;
  min-width: 140px;
}
.node-header {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
}
.node-icon { font-size: 14px; }
.node-label { font-size: 13px; font-weight: 600; color: #1e293b; }
.node-detail {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}
.detail-tag {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 3px;
  background: rgba(245, 158, 11, 0.1);
  color: #f59e0b;
}
</style>
