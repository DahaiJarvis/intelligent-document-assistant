<template>
  <router-view />
</template>

<script setup>
</script>

<style>
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

html, body, #app {
  height: 100%;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'PingFang SC', 'Microsoft YaHei', sans-serif;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}

::-webkit-scrollbar {
  width: 6px;
  height: 6px;
}

::-webkit-scrollbar-track {
  background: transparent;
}

::-webkit-scrollbar-thumb {
  background: #d0d3da;
  border-radius: 3px;
}

::-webkit-scrollbar-thumb:hover {
  background: #b0b3ba;
}

:root {
  --el-color-primary: #4f46e5;
  --el-color-primary-light-3: #7c73e8;
  --el-color-primary-light-5: #a09bf0;
  --el-color-primary-light-7: #c4c1f5;
  --el-color-primary-light-9: #ededcf9;
  --el-color-primary-dark-2: #3f38b7;
  --el-border-radius-base: 8px;
  --el-border-radius-small: 6px;
}

.el-button--primary {
  --el-button-bg-color: #4f46e5;
  --el-button-border-color: #4f46e5;
  --el-button-hover-bg-color: #5b52eb;
  --el-button-hover-border-color: #5b52eb;
  --el-button-active-bg-color: #3f38b7;
  --el-button-active-border-color: #3f38b7;
}

.el-dialog {
  border-radius: 16px !important;
}

.el-dialog__header {
  border-bottom: 1px solid #f0f1f5;
  padding-bottom: 16px !important;
}

.el-dialog__footer {
  border-top: 1px solid #f0f1f5;
  padding-top: 16px !important;
}
</style>
