<template>
  <div class="wf-node wf-node-start">
    <Handle type="source" :position="Position.Bottom" />
    <div class="node-body">
      <div class="node-icon">▶️</div>
      <div class="node-label">{{ data.label || '开始' }}</div>
    </div>
  </div>
</template>

<script setup>
import { Handle, Position } from '@vue-flow/core'
defineProps({ data: { type: Object, default: () => ({}) } })
</script>

<style scoped>
.wf-node-start {
  background: #f0f9eb;
  border: 2px solid #67c23a;
  border-radius: 20px;
  padding: 8px 20px;
}
.node-body {
  display: flex;
  align-items: center;
  gap: 6px;
}
.node-icon { font-size: 14px; }
.node-label { font-size: 13px; font-weight: 600; color: #303133; }
</style>
