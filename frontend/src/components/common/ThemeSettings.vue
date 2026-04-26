<template>
  <div class="theme-settings">
    <div class="setting-item">
      <span class="setting-label">暗色模式</span>
      <el-switch v-model="themeStore.isDark" active-text="暗色" inactive-text="亮色" />
    </div>

    <div class="setting-item">
      <span class="setting-label">主题色</span>
      <div class="color-options">
        <div
          v-for="color in presetColors"
          :key="color"
          class="color-dot"
          :class="{ active: themeStore.primaryColor === color }"
          :style="{ background: color }"
          @click="themeStore.setPrimaryColor(color)"
        />
        <el-color-picker
          :model-value="themeStore.primaryColor"
          @update:model-value="themeStore.setPrimaryColor"
          size="small"
        />
      </div>
    </div>

    <div class="setting-item">
      <span class="setting-label">侧边栏</span>
      <el-switch
        v-model="themeStore.sidebarCollapsed"
        active-text="收起"
        inactive-text="展开"
      />
    </div>

    <el-divider />

    <div class="setting-item">
      <el-button size="small" @click="resetTheme">恢复默认</el-button>
    </div>
  </div>
</template>

<script setup>
import { useThemeStore } from '../../stores/theme'

const themeStore = useThemeStore()

const presetColors = [
  '#409eff',
  '#2563eb',
  '#7c3aed',
  '#db2777',
  '#ea580c',
  '#16a34a',
  '#0891b2',
  '#475569',
]

function resetTheme() {
  themeStore.setDarkMode(false)
  themeStore.setPrimaryColor('#409eff')
  themeStore.setSidebarCollapsed(false)
}
</script>

<style scoped>
.theme-settings {
  padding: 12px 16px;
}

.setting-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 0;
}

.setting-label {
  font-size: 13px;
  color: var(--ida-text-regular);
}

.color-options {
  display: flex;
  align-items: center;
  gap: 6px;
}

.color-dot {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  cursor: pointer;
  border: 2px solid transparent;
  transition: border-color 0.2s, transform 0.2s;
}

.color-dot:hover {
  transform: scale(1.15);
}

.color-dot.active {
  border-color: var(--ida-text-primary);
}
</style>
