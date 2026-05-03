<template>
  <div class="prompts-container">
    <el-card shadow="hover">
      <template #header>
        <div style="display: flex; justify-content: space-between; align-items: center;">
          <span>Prompt模板管理</span>
          <div>
            <el-button type="primary" size="small" @click="loadPrompts" :loading="loading">刷新</el-button>
            <el-button size="small" @click="reloadPrompts" :loading="reloading">热重载</el-button>
          </div>
        </div>
      </template>
      <el-table :data="prompts" stripe v-loading="loading" style="width: 100%">
        <el-table-column prop="prompt_id" label="模板ID" width="200" />
        <el-table-column prop="name" label="名称" width="160" />
        <el-table-column prop="description" label="描述" min-width="200" />
        <el-table-column prop="version" label="版本" width="80" />
        <el-table-column prop="variable_count" label="变量数" width="80" />
        <el-table-column prop="tags" label="标签" width="160">
          <template #default="{ row }">
            <el-tag v-for="tag in (row.tags || [])" :key="tag" size="small" style="margin-right: 4px;">{{ tag }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="200">
          <template #default="{ row }">
            <el-button text size="small" type="primary" @click="viewPrompt(row.prompt_id)">查看</el-button>
            <el-button text size="small" @click="renderPrompt(row.prompt_id)">渲染</el-button>
            <el-button text size="small" type="warning" @click="editPrompt(row.prompt_id)">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="detailVisible" :title="`Prompt模板: ${currentPrompt?.name || ''}`" width="700px" destroy-on-close>
      <el-descriptions :column="2" border v-if="currentPrompt">
        <el-descriptions-item label="模板ID">{{ currentPrompt.prompt_id }}</el-descriptions-item>
        <el-descriptions-item label="名称">{{ currentPrompt.name }}</el-descriptions-item>
        <el-descriptions-item label="版本">{{ currentPrompt.version }}</el-descriptions-item>
        <el-descriptions-item label="变量数">{{ (currentPrompt.variables || []).length }}</el-descriptions-item>
        <el-descriptions-item label="描述" :span="2">{{ currentPrompt.description }}</el-descriptions-item>
        <el-descriptions-item label="变量列表" :span="2">
          <el-tag v-for="v in (currentPrompt.variables || [])" :key="v" size="small" style="margin-right: 4px;">{{ v }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="模板内容" :span="2">
          <pre style="white-space: pre-wrap; word-break: break-all; max-height: 300px; overflow-y: auto; background: #f5f7fa; padding: 12px; border-radius: 4px; font-size: 13px;">{{ currentPrompt.template }}</pre>
        </el-descriptions-item>
      </el-descriptions>
    </el-dialog>

    <el-dialog v-model="renderVisible" title="渲染Prompt模板" width="700px" destroy-on-close>
      <div v-if="renderPromptId">
        <el-form label-width="100px" style="margin-bottom: 16px;">
          <el-form-item v-for="v in renderVariables" :key="v" :label="v">
            <el-input v-model="renderValues[v]" :placeholder="`请输入${v}`" />
          </el-form-item>
        </el-form>
        <el-button type="primary" @click="doRender" :loading="rendering" style="margin-bottom: 16px;">渲染</el-button>
        <div v-if="renderResult">
          <div style="font-weight: 600; margin-bottom: 8px;">渲染结果:</div>
          <pre style="white-space: pre-wrap; word-break: break-all; background: #f5f7fa; padding: 12px; border-radius: 4px; font-size: 13px;">{{ renderResult }}</pre>
        </div>
      </div>
    </el-dialog>

    <el-dialog v-model="editVisible" title="编辑Prompt模板" width="700px" destroy-on-close>
      <el-form label-width="100px">
        <el-form-item label="模板内容">
          <el-input v-model="editTemplate" type="textarea" :rows="15" placeholder="请输入模板内容" />
        </el-form-item>
        <el-form-item label="变更说明">
          <el-input v-model="editChangelog" placeholder="请输入变更说明" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="savePrompt">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { promptsApi } from '../api'
import { ElMessage } from 'element-plus'

const prompts = ref([])
const loading = ref(false)
const reloading = ref(false)

const detailVisible = ref(false)
const currentPrompt = ref(null)

const renderVisible = ref(false)
const renderPromptId = ref('')
const renderVariables = ref([])
const renderValues = ref({})
const rendering = ref(false)
const renderResult = ref('')

const editVisible = ref(false)
const editPromptId = ref('')
const editTemplate = ref('')
const editChangelog = ref('')
const saving = ref(false)

onMounted(() => {
  loadPrompts()
})

async function loadPrompts() {
  loading.value = true
  try {
    const res = await promptsApi.list()
    if (res.code === 200) {
      prompts.value = res.prompts || []
    }
  } catch (e) {
    ElMessage.error('加载Prompt列表失败: ' + (e.message || ''))
  } finally {
    loading.value = false
  }
}

async function reloadPrompts() {
  reloading.value = true
  try {
    const res = await promptsApi.reload()
    if (res.code === 200) {
      ElMessage.success('热重载成功')
      await loadPrompts()
    }
  } catch (e) {
    ElMessage.error('热重载失败: ' + (e.message || ''))
  } finally {
    reloading.value = false
  }
}

async function viewPrompt(promptId) {
  try {
    const res = await promptsApi.get(promptId)
    currentPrompt.value = res
    detailVisible.value = true
  } catch (e) {
    ElMessage.error('加载模板详情失败: ' + (e.message || ''))
  }
}

async function renderPrompt(promptId) {
  try {
    const res = await promptsApi.get(promptId)
    renderPromptId.value = promptId
    renderVariables.value = res.variables || []
    renderValues.value = {}
    renderResult.value = ''
    renderVisible.value = true
  } catch (e) {
    ElMessage.error('加载模板信息失败: ' + (e.message || ''))
  }
}

async function doRender() {
  rendering.value = true
  try {
    const res = await promptsApi.render(renderPromptId.value, renderValues.value)
    renderResult.value = res.rendered || ''
  } catch (e) {
    ElMessage.error('渲染失败: ' + (e.message || ''))
  } finally {
    rendering.value = false
  }
}

async function editPrompt(promptId) {
  try {
    const res = await promptsApi.get(promptId)
    editPromptId.value = promptId
    editTemplate.value = res.template || ''
    editChangelog.value = ''
    editVisible.value = true
  } catch (e) {
    ElMessage.error('加载模板信息失败: ' + (e.message || ''))
  }
}

async function savePrompt() {
  if (!editTemplate.value) {
    ElMessage.warning('请输入模板内容')
    return
  }
  saving.value = true
  try {
    const res = await promptsApi.update(editPromptId.value, editTemplate.value, editChangelog.value)
    if (res.code === 200) {
      ElMessage.success('更新成功')
      editVisible.value = false
      await loadPrompts()
    }
  } catch (e) {
    ElMessage.error('更新失败: ' + (e.message || ''))
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.prompts-container {
  padding: 28px 32px;
  height: 100%;
  overflow-y: auto;
  background: #f8f9fc;
}
</style>
