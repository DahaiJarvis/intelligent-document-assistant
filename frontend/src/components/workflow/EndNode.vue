<template>
  <div class="wf-node wf-node-end">
    <Handle type="target" :position="Position.Top" />
    <div class="node-body">
      <div class="node-icon">⏹️</div>
      <div class="node-label">{{ data.label || '结束' }}</div>
    </div>
  </div>
</template>

<script setup>
import { Handle, Position } from '@vue-flow/core'
defineProps({ data: { type: Object, default: () => ({}) } })
</script>

<style scoped>
.wf-node-end {
  background: #fef2f2;
  border: 2px solid #ef4444;
  border-radius: 20px;
  padding: 8px 20px;
}
.node-body {
  display: flex;
  align-items: center;
  gap: 6px;
}
.node-icon { font-size: 14px; }
.node-label { font-size: 13px; font-weight: 600; color: #1e293b; }
</style>
