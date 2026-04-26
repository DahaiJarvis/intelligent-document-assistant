<template>
  <div class="wf-node wf-node-condition">
    <Handle type="target" :position="Position.Top" />
    <div class="node-body">
      <div class="node-header">
        <span class="node-icon">🔀</span>
        <span class="node-label">{{ data.label || '条件分支' }}</span>
      </div>
      <div class="node-detail">
        <span class="detail-tag">{{ (data.conditions || []).length }}个条件</span>
      </div>
    </div>
    <Handle type="source" :position="Position.Bottom" id="true" :style="{ left: '30%' }" />
    <Handle type="source" :position="Position.Bottom" id="false" :style="{ left: '70%' }" />
  </div>
</template>

<script setup>
import { Handle, Position } from '@vue-flow/core'
defineProps({ data: { type: Object, default: () => ({}) } })
</script>

<style scoped>
.wf-node-condition {
  background: #fef0f0;
  border: 2px solid #f56c6c;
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
.node-label { font-size: 13px; font-weight: 600; color: #303133; }
.node-detail {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}
.detail-tag {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 3px;
  background: rgba(245, 108, 108, 0.1);
  color: #f56c6c;
}
</style>
