<template>
  <div class="node-config-panel">
    <el-form label-position="top" size="small">
      <el-form-item :label="t('workflow.nodeName')">
        <el-input v-model="formData.label" @input="emitUpdate" />
      </el-form-item>

      <template v-if="node.type === 'llm'">
        <el-form-item :label="t('workflow.promptTemplate')">
          <el-input
            v-model="formData.prompt_template"
            type="textarea"
            :rows="4"
            :placeholder="t('workflow.promptPlaceholder')"
            @input="emitUpdate"
          />
        </el-form-item>
        <el-form-item :label="t('workflow.model')">
          <el-select v-model="formData.model" clearable :placeholder="t('workflow.defaultModel')" @change="emitUpdate">
            <el-option :label="t('workflow.defaultModel')" value="" />
            <el-option label="qwen-plus" value="qwen-plus" />
            <el-option label="qwen-turbo" value="qwen-turbo" />
            <el-option label="qwen-max" value="qwen-max" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t('workflow.temperature')">
          <el-slider v-model="formData.temperature" :min="0" :max="1" :step="0.1" @change="emitUpdate" />
        </el-form-item>
        <el-form-item :label="t('workflow.maxTokens')">
          <el-input-number v-model="formData.max_tokens" :min="100" :max="8000" :step="100" @change="emitUpdate" />
        </el-form-item>
      </template>

      <template v-if="node.type === 'retrieval'">
        <el-form-item :label="t('workflow.knowledgeBaseId')">
          <el-input v-model="formData.knowledge_base_id" :placeholder="t('workflow.knowledgeBaseId')" @input="emitUpdate" />
        </el-form-item>
        <el-form-item :label="t('workflow.topK')">
          <el-input-number v-model="formData.top_k" :min="1" :max="20" @change="emitUpdate" />
        </el-form-item>
        <el-form-item :label="t('workflow.scoreThreshold')">
          <el-slider v-model="formData.score_threshold" :min="0" :max="1" :step="0.05" @change="emitUpdate" />
        </el-form-item>
      </template>

      <template v-if="node.type === 'condition'">
        <el-form-item :label="t('workflow.conditions')">
          <div v-for="(cond, idx) in formData.conditions" :key="idx" class="condition-row">
            <el-input v-model="cond.field" :placeholder="t('workflow.field')" style="width: 80px" @input="emitUpdate" />
            <el-select v-model="cond.operator" style="width: 90px" @change="emitUpdate">
              <el-option :label="t('workflow.opEq')" value="eq" />
              <el-option :label="t('workflow.opNeq')" value="neq" />
              <el-option :label="t('workflow.opGt')" value="gt" />
              <el-option :label="t('workflow.opLt')" value="lt" />
              <el-option :label="t('workflow.opContains')" value="contains" />
            </el-select>
            <el-input v-model="cond.value" :placeholder="t('workflow.value')" style="width: 80px" @input="emitUpdate" />
            <el-select v-model="cond.branch" style="width: 90px" @change="emitUpdate">
              <el-option :label="t('workflow.trueBranch')" value="true" />
              <el-option :label="t('workflow.falseBranch')" value="false" />
            </el-select>
            <el-button :icon="Delete" type="danger" text @click="removeCondition(idx)" />
          </div>
          <el-button :icon="Plus" @click="addCondition">{{ t('workflow.addCondition') }}</el-button>
        </el-form-item>
        <el-form-item :label="t('workflow.defaultBranch')">
          <el-select v-model="formData.default_branch" @change="emitUpdate">
            <el-option :label="t('workflow.trueBranch')" value="true" />
            <el-option :label="t('workflow.falseBranch')" value="false" />
          </el-select>
        </el-form-item>
      </template>

      <template v-if="node.type === 'transform'">
        <el-form-item :label="t('workflow.transformType')">
          <el-select v-model="formData.transform_type" @change="emitUpdate">
            <el-option :label="t('workflow.transformMerge')" value="merge" />
            <el-option :label="t('workflow.transformExtract')" value="extract" />
            <el-option :label="t('workflow.transformTemplate')" value="template" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="formData.transform_type === 'extract'" :label="t('workflow.transformExtract')">
          <el-select
            v-model="formData.fields"
            multiple
            filterable
            allow-create
            :placeholder="t('workflow.field')"
            @change="emitUpdate"
          />
        </el-form-item>
        <el-form-item v-if="formData.transform_type === 'template'" :label="t('workflow.transformTemplate')">
          <el-input
            v-model="formData.template"
            type="textarea"
            :rows="3"
            :placeholder="t('workflow.promptPlaceholder')"
            @input="emitUpdate"
          />
        </el-form-item>
      </template>
    </el-form>
  </div>
</template>

<script setup>
import { reactive, watch } from 'vue'
import { Delete, Plus } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()

const props = defineProps({
  node: { type: Object, required: true },
})

const emit = defineEmits(['update'])

const formData = reactive({
  label: '',
  prompt_template: '{{input}}',
  model: '',
  temperature: 0.7,
  max_tokens: 2000,
  knowledge_base_id: '',
  top_k: 5,
  score_threshold: 0.5,
  conditions: [],
  default_branch: 'false',
  transform_type: 'merge',
  fields: [],
  template: '',
  ...props.node.data,
})

watch(
  () => props.node.data,
  (newData) => {
    Object.assign(formData, newData)
  },
  { deep: true }
)

function addCondition() {
  formData.conditions.push({ field: '', operator: 'eq', value: '', branch: 'true' })
  emitUpdate()
}

function removeCondition(idx) {
  formData.conditions.splice(idx, 1)
  emitUpdate()
}

function emitUpdate() {
  emit('update', { ...formData })
}
</script>

<style scoped>
.node-config-panel {
  padding: 0 8px;
}
.condition-row {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-bottom: 8px;
}
</style>
