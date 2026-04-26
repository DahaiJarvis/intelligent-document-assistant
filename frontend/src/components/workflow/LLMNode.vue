<template>
  <div class="wf-node wf-node-llm">
    <Handle type="target" :position="Position.Top" />
    <div class="node-body">
      <div class="node-header">
        <span class="node-icon">🤖</span>
        <span class="node-label">{{ data.label || 'LLM调用' }}</span>
      </div>
      <div class="node-detail">
        <span v-if="data.model" class="detail-tag">{{ data.model }}</span>
        <span class="detail-tag">T={{ data.temperature ?? 0.7 }}</span>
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
.wf-node-llm {
  background: #ecf5ff;
  border: 2px solid #409eff;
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
  background: rgba(64, 158, 255, 0.1);
  color: #409eff;
}
</style>
