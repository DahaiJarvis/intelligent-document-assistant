<template>
  <div class="qa-container">
    <div class="qa-sidebar">
      <div class="sidebar-header">
        <el-button class="new-chat-btn" @click="handleNewChat">
          <el-icon style="margin-right: 6px"><Plus /></el-icon>
          新对话
        </el-button>
      </div>
      <div class="session-list">
        <div
          v-for="session in chatStore.sessions"
          :key="session.id"
          class="session-item"
          :class="{ active: chatStore.currentSessionId === session.id }"
          @click="chatStore.loadMessages(session.id)"
        >
          <el-icon class="session-icon"><ChatDotRound /></el-icon>
          <span class="session-title">{{ session.title }}</span>
          <el-button text size="small" class="session-del" @click.stop="handleDeleteSession(session.id)">
            <el-icon><Delete /></el-icon>
          </el-button>
        </div>
      </div>
    </div>

    <div class="qa-main">
      <div class="chat-area" ref="chatAreaRef">
        <div v-if="chatStore.messages.length === 0 && !chatStore.isLoading" class="empty-state">
          <div class="empty-icon">AI</div>
          <h2 class="empty-title">你好，有什么可以帮你的？</h2>
          <p class="empty-desc">使用 @ 引用文档，# 引用知识库，或直接输入问题</p>
          <div class="empty-suggestions">
            <div class="suggestion-chip" @click="handleSuggestion('帮我总结一下文档的核心内容')">
              <el-icon class="chip-icon"><Document /></el-icon>
              总结文档核心内容
            </div>
            <div class="suggestion-chip" @click="handleSuggestion('明天天气如何')">
              <el-icon class="chip-icon"><Sunny /></el-icon>
              查询天气信息
            </div>
            <div class="suggestion-chip" @click="handleSuggestion('对比两份文档的差异')">
              <el-icon class="chip-icon"><CopyDocument /></el-icon>
              对比文档差异
            </div>
          </div>
        </div>

        <div v-for="(msg, index) in chatStore.messages" :key="index" class="message" :class="[msg.role, { 'error-msg': msg.route_type === 'error' }]">
          <div class="message-avatar" :class="msg.role">
            <span v-if="msg.role === 'user'">我</span>
            <span v-else>AI</span>
          </div>
          <div class="message-content">
            <div v-if="msg.route_type && msg.route_type !== 'error'" class="message-route-badge">
              <el-icon class="route-icon"><Cpu /></el-icon>
              <span>{{ getRouteLabel(msg.route_type) }}</span>
            </div>

            <div class="message-bubble" :class="[msg.role, { 'error-bubble': msg.route_type === 'error' }]">
              <div v-if="msg.route_type === 'error'" class="error-indicator">
                <el-icon><WarningFilled /></el-icon>
              </div>
              <div class="message-text" v-html="renderMarkdown(msg.content)"></div>
            </div>

            <div class="message-actions">
              <el-tooltip :content="msg._copied ? '已复制' : '复制内容'" placement="top">
                <el-button
                  text
                  size="small"
                  class="copy-btn"
                  :class="{ copied: msg._copied }"
                  @click="copyMessage(msg)"
                >
                  <el-icon><CopyDocument /></el-icon>
                  <span class="copy-label">{{ msg._copied ? '已复制' : '复制' }}</span>
                </el-button>
              </el-tooltip>
            </div>

            <div v-if="msg.sources && msg.sources.length" class="message-sources">
              <div class="sources-header" @click="toggleSourcesExpand(msg)">
                <el-icon><Folder /></el-icon>
                <span>参考来源</span>
                <span class="sources-count">{{ msg.sources.length }}个来源</span>
                <el-icon class="sources-expand-icon" :class="{ expanded: msg._sourcesExpanded }"><ArrowDown /></el-icon>
              </div>
              <div v-show="msg._sourcesExpanded" class="sources-list">
                <div
                  v-for="(src, i) in msg.sources"
                  :key="i"
                  class="source-item"
                  @click="handleSourceClick(src, i)"
                >
                  <div class="source-left">
                    <div class="source-index">{{ i + 1 }}</div>
                    <div class="source-info">
                      <span class="source-filename">{{ getSourceFilename(src) }}</span>
                      <span v-if="getSourceChapter(src)" class="source-chapter">{{ getSourceChapter(src) }}</span>
                    </div>
                  </div>
                  <div class="source-right">
                    <span v-if="src.score && src.source !== 'direct_load' && src.source !== 'kb_metadata'" class="source-score">{{ (src.score * 100).toFixed(0) }}%</span>
                    <el-icon class="source-preview-icon"><View /></el-icon>
                  </div>
                </div>
              </div>
            </div>

            <div v-if="msg.agent_steps && msg.agent_steps.length" class="agent-steps">
              <el-collapse class="steps-collapse">
                <el-collapse-item>
                  <template #title>
                    <div class="steps-title">
                      <el-icon class="steps-title-icon"><Connection /></el-icon>
                      <span>推理过程</span>
                      <span class="steps-count">{{ msg.agent_steps.length }}步</span>
                    </div>
                  </template>
                  <div class="step-timeline">
                    <div v-for="(step, si) in msg.agent_steps" :key="si" class="step-item" :class="step.type">
                      <div class="step-connector">
                        <div class="step-dot" :class="step.type"></div>
                        <div v-if="si < msg.agent_steps.length - 1" class="step-line"></div>
                      </div>
                      <div class="step-body">
                        <div class="step-header">
                          <span class="step-label">{{ step.label }}</span>
                          <span class="step-time">{{ formatStepTime(step.timestamp) }}</span>
                        </div>
                        <div class="step-detail">{{ truncateStep(step.detail) }}</div>
                      </div>
                    </div>
                  </div>
                </el-collapse-item>
              </el-collapse>
            </div>

            <div v-if="msg.role === 'assistant' && msg.route_type !== 'error' && msg.message_id" class="message-feedback">
              <div class="feedback-actions">
                <el-tooltip content="有帮助" placement="top">
                  <el-button
                    text
                    size="small"
                    class="feedback-btn"
                    :class="{ active: msg._feedback === 'positive' }"
                    @click="handleFeedback(msg, 'positive')"
                  >
                    <el-icon><Select /></el-icon>
                  </el-button>
                </el-tooltip>
                <el-tooltip content="需改进" placement="top">
                  <el-button
                    text
                    size="small"
                    class="feedback-btn"
                    :class="{ active: msg._feedback === 'negative' }"
                    @click="handleFeedback(msg, 'negative')"
                  >
                    <el-icon><CloseBold /></el-icon>
                  </el-button>
                </el-tooltip>
              </div>
            </div>
          </div>
        </div>

        <div v-if="chatStore.isLoading && !chatStore.streamingContent && chatStore.agentSteps.length === 0" class="message assistant">
          <div class="message-avatar assistant">AI</div>
          <div class="message-content">
            <div class="message-bubble assistant">
              <div class="thinking-indicator">
                <div class="thinking-dots">
                  <span></span><span></span><span></span>
                </div>
                <span class="thinking-text">正在思考...</span>
              </div>
            </div>
          </div>
        </div>

        <div v-if="chatStore.isLoading && chatStore.agentSteps.length > 0 && !chatStore.streamingContent" class="message assistant">
          <div class="message-avatar assistant">AI</div>
          <div class="message-content">
            <div class="agent-steps live">
              <div class="step-timeline">
                <div v-for="(step, si) in chatStore.agentSteps" :key="si" class="step-item" :class="step.type">
                  <div class="step-connector">
                    <div class="step-dot" :class="step.type">
                      <div v-if="si === chatStore.agentSteps.length - 1" class="dot-pulse"></div>
                    </div>
                    <div v-if="si < chatStore.agentSteps.length - 1" class="step-line"></div>
                  </div>
                  <div class="step-body">
                    <div class="step-header">
                      <span class="step-label">{{ step.label }}</span>
                    </div>
                    <div class="step-detail">{{ truncateStep(step.detail) }}</div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div v-if="chatStore.streamingContent" class="message assistant">
          <div class="message-avatar assistant">AI</div>
          <div class="message-content">
            <div v-if="chatStore.agentSteps.length" class="agent-steps live streaming-steps">
              <div class="steps-mini-bar" @click="showLiveSteps = !showLiveSteps">
                <el-icon><Connection /></el-icon>
                <span>推理过程 ({{ chatStore.agentSteps.length }}步)</span>
                <el-icon class="expand-icon" :class="{ expanded: showLiveSteps }"><ArrowDown /></el-icon>
              </div>
              <div v-if="showLiveSteps" class="step-timeline">
                <div v-for="(step, si) in chatStore.agentSteps" :key="si" class="step-item" :class="step.type">
                  <div class="step-connector">
                    <div class="step-dot" :class="step.type"></div>
                    <div v-if="si < chatStore.agentSteps.length - 1" class="step-line"></div>
                  </div>
                  <div class="step-body">
                    <div class="step-header">
                      <span class="step-label">{{ step.label }}</span>
                    </div>
                    <div class="step-detail">{{ truncateStep(step.detail) }}</div>
                  </div>
                </div>
              </div>
            </div>
            <div class="message-bubble assistant streaming">
              <div class="message-text" v-html="renderMarkdown(chatStore.streamingContent)"></div>
              <span class="typing-cursor"></span>
            </div>
          </div>
        </div>
      </div>

      <div class="input-area">
        <div v-if="chatStore.pendingFiles.length > 0" class="pending-files-bar">
          <div v-for="(file, idx) in chatStore.pendingFiles" :key="idx" class="pending-file-item">
            <div class="file-icon-wrap" :class="getFileIconClass(file.name)">
              <el-icon :size="18"><Document /></el-icon>
            </div>
            <div class="file-info">
              <span class="file-name">{{ file.name }}</span>
              <span class="file-size">{{ formatFileSize(file.size) }}</span>
            </div>
            <el-button text size="small" class="file-remove" @click="chatStore.removePendingFile(idx)">
              <el-icon><Close /></el-icon>
            </el-button>
          </div>
        </div>

        <div class="input-row">
          <div class="input-left-tools">
            <el-upload
              :auto-upload="false"
              :show-file-list="false"
              :multiple="true"
              :on-change="handleFileSelect"
            >
              <el-tooltip content="上传文件" placement="top">
                <el-button :icon="Paperclip" text class="tool-icon-btn" />
              </el-tooltip>
            </el-upload>
          </div>
          <div class="input-wrapper" ref="inputWrapperRef">
            <div
              ref="editableInputRef"
              class="editable-input"
              contenteditable="true"
              :data-placeholder="inputPlaceholder"
              @input="handleInputChange"
              @keydown="handleInputKeydown"
              @compositionstart="isComposing = true"
              @compositionend="handleCompositionEnd"
            ></div>

            <div v-if="mentionPicker.show" class="mention-picker" ref="mentionPickerRef">
              <div class="mention-picker-header">
                <span class="mention-picker-title">
                  {{ mentionPicker.type === 'doc' ? '选择文档' : '选择知识库' }}
                </span>
                <el-input
                  v-model="mentionPicker.search"
                  placeholder="搜索..."
                  size="small"
                  class="mention-search"
                  :prefix-icon="Search"
                  @input="handleMentionSearch"
                />
              </div>
              <div class="mention-picker-list">
                <div
                  v-for="item in mentionPicker.filteredItems"
                  :key="item.id"
                  class="mention-item"
                  @click="selectMentionItem(item)"
                >
                  <el-icon class="mention-item-icon" :size="16">
                    <Document v-if="mentionPicker.type === 'doc'" />
                    <Folder v-else />
                  </el-icon>
                  <div class="mention-item-info">
                    <span class="mention-item-name">{{ item.name }}</span>
                    <span v-if="item.knowledge_base_name" class="mention-item-kb">{{ item.knowledge_base_name }}</span>
                  </div>
                </div>
                <div v-if="mentionPicker.filteredItems.length === 0" class="mention-empty">
                  无匹配结果
                </div>
              </div>
            </div>
          </div>
          <el-button class="send-btn" :loading="chatStore.isLoading" @click="handleSend">
            <el-icon v-if="!chatStore.isLoading"><Promotion /></el-icon>
          </el-button>
        </div>
      </div>
    </div>

    <el-dialog
      v-model="sourcePreviewVisible"
      :title="sourcePreviewTitle"
      width="640px"
      class="source-preview-dialog"
      :append-to-body="true"
      destroy-on-close
    >
      <div class="source-preview-content">
        <div v-if="sourcePreviewMeta" class="source-preview-meta">
          <span v-if="sourcePreviewMeta.filename" class="meta-item">
            <el-icon><Document /></el-icon>
            {{ sourcePreviewMeta.filename }}
          </span>
          <span v-if="sourcePreviewMeta.chapter_title" class="meta-item">
            <el-icon><Folder /></el-icon>
            {{ sourcePreviewMeta.chapter_title }}
          </span>
          <span v-if="sourcePreviewMeta.chunk_index !== undefined" class="meta-item">
            <el-icon><CopyDocument /></el-icon>
            第 {{ sourcePreviewMeta.chunk_index + 1 }} 段
          </span>
        </div>
        <el-alert
          v-if="sourcePreviewQuality !== 'normal'"
          :title="sourcePreviewQualityTip"
          type="warning"
          :closable="false"
          show-icon
          class="source-quality-alert"
        />
        <div class="source-preview-text" v-html="renderMarkdown(sourcePreviewContent)"></div>
      </div>
    </el-dialog>

    <el-dialog
      v-model="feedbackDialogVisible"
      title="反馈原因"
      width="420px"
      class="feedback-dialog"
      :append-to-body="true"
      destroy-on-close
    >
      <div class="feedback-reason-list">
        <div
          v-for="option in feedbackReasonOptions"
          :key="option.value"
          class="feedback-reason-item"
          :class="{ selected: feedbackReason === option.value }"
          @click="feedbackReason = option.value"
        >
          <el-icon class="reason-icon"><component :is="option.icon" /></el-icon>
          <div class="reason-info">
            <span class="reason-label">{{ option.label }}</span>
            <span class="reason-desc">{{ option.desc }}</span>
          </div>
          <el-icon v-if="feedbackReason === option.value" class="reason-check"><Select /></el-icon>
        </div>
      </div>
      <el-input
        v-model="feedbackDetail"
        type="textarea"
        :rows="2"
        placeholder="补充说明（可选）"
        class="feedback-detail-input"
      />
      <template #footer>
        <el-button @click="feedbackDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submitNegativeFeedback" :disabled="!feedbackReason">提交反馈</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted, nextTick, watch, computed, onBeforeUnmount } from 'vue'
import { useChatStore } from '../stores/chat'
import { kbApi, qaApi } from '../api'
import { ElMessageBox, ElMessage } from 'element-plus'
import {
  Delete, Cpu, Connection, Plus, Promotion, ChatDotRound,
  Document, Folder, WarningFilled, ArrowDown, Sunny, CopyDocument,
  Paperclip, Close, Search, View, Select, CloseBold,
  Warning, ChatLineSquare, Reading, EditPen,
} from '@element-plus/icons-vue'
import MarkdownIt from 'markdown-it'

const md = new MarkdownIt({ html: false, linkify: true, breaks: true })

const chatStore = useChatStore()
const chatAreaRef = ref(null)
const editableInputRef = ref(null)
const inputWrapperRef = ref(null)
const mentionPickerRef = ref(null)
const showLiveSteps = ref(false)
const isComposing = ref(false)

const sourcePreviewVisible = ref(false)
const sourcePreviewTitle = ref('')
const sourcePreviewContent = ref('')
const sourcePreviewMeta = ref(null)
const sourcePreviewQuality = ref('normal')

// 根据内容质量等级生成提示文案
const sourcePreviewQualityTip = computed(() => {
  const quality = sourcePreviewQuality.value
  if (quality === 'encrypted') {
    return '该内容可能未正确解密，显示的文本为加密数据，请联系管理员检查加密配置'
  }
  if (quality === 'garbled') {
    return '该内容可能存在编码异常（如PDF字体解析问题），部分文字无法正常显示'
  }
  if (quality === 'suspicious') {
    return '该内容可能存在显示异常，实际内容与展示内容可能不一致'
  }
  return ''
})

const feedbackDialogVisible = ref(false)
const feedbackReason = ref('')
const feedbackDetail = ref('')
const feedbackTargetMsg = ref(null)

const feedbackReasonOptions = [
  { value: 'factual_error', label: '事实错误', desc: '回答中包含不准确的事实', icon: 'Warning' },
  { value: 'irrelevant', label: '答非所问', desc: '回答与问题不相关', icon: 'ChatLineSquare' },
  { value: 'incomplete', label: '内容不完整', desc: '回答缺少重要信息', icon: 'Reading' },
  { value: 'unclear', label: '表述不清', desc: '回答难以理解', icon: 'EditPen' },
  { value: 'unsafe', label: '包含不当内容', desc: '回答包含不安全或不适当的内容', icon: 'CloseBold' },
]

const selectedMentions = ref([])
const knowledgeBases = ref([])
const allDocuments = ref([])

const mentionPicker = ref({
  show: false,
  type: 'doc',
  search: '',
  items: [],
  filteredItems: [],
  triggerStart: -1,
})

const inputPlaceholder = computed(() => {
  return '输入问题，@ 引用文档，# 引用知识库'
})

onMounted(async () => {
  await chatStore.loadSessions()
  await loadKnowledgeBases()
  await loadAllDocuments()
  document.addEventListener('click', handleDocumentClick)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', handleDocumentClick)
})

watch(() => chatStore.messages.length, () => {
  nextTick(scrollToBottom)
})

watch(() => chatStore.streamingContent, () => {
  nextTick(scrollToBottom)
})

watch(() => chatStore.agentSteps.length, () => {
  nextTick(scrollToBottom)
})

async function loadKnowledgeBases() {
  try {
    const res = await kbApi.listAll()
    if (res.code === 200) {
      knowledgeBases.value = res.data.knowledge_bases || []
    }
  } catch (_) {}
}

async function loadAllDocuments() {
  try {
    const res = await kbApi.listAllDocuments('', 1, 200)
    if (res.code === 200) {
      allDocuments.value = (res.data.documents || []).map(d => ({
        id: d.id,
        name: d.original_filename || d.filename,
        knowledge_base_id: d.knowledge_base_id,
        knowledge_base_name: d.knowledge_base_name || '',
      }))
    }
  } catch (_) {}
}

function handleNewChat() {
  chatStore.currentSessionId = null
  chatStore.messages = []
  selectedMentions.value = []
  chatStore.clearPendingFiles()
}

async function handleDeleteSession(sessionId) {
  try {
    await ElMessageBox.confirm('确定要删除该对话吗？删除后不可恢复。', '删除确认', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
      confirmButtonClass: 'el-button--danger',
    })
    await chatStore.deleteSession(sessionId)
  } catch {
    // 用户取消
  }
}

function handleSuggestion(text) {
  if (editableInputRef.value) {
    editableInputRef.value.textContent = text
  }
  handleSend()
}

function handleInputChange() {
  if (!editableInputRef.value || isComposing.value) return

  const text = editableInputRef.value.textContent
  const sel = window.getSelection()
  if (!sel.rangeCount) return

  const range = sel.getRangeAt(0)
  const node = range.startContainer

  if (node.nodeType === Node.TEXT_NODE) {
    const textBeforeCursor = node.textContent.substring(0, range.startOffset)
    const atMatch = textBeforeCursor.match(/@([^\s@#]*)$/)
    const hashMatch = textBeforeCursor.match(/#([^\s@#]*)$/)

    if (atMatch) {
      openMentionPicker('doc', atMatch[1])
      return
    } else if (hashMatch) {
      openMentionPicker('kb', hashMatch[1])
      return
    }
  }

  mentionPicker.value.show = false
}

function handleCompositionEnd() {
  isComposing.value = false
  handleInputChange()
}

function openMentionPicker(type, search = '') {
  mentionPicker.value.type = type
  mentionPicker.value.search = search
  mentionPicker.value.show = true

  if (type === 'doc') {
    mentionPicker.value.items = allDocuments.value
  } else {
    mentionPicker.value.items = knowledgeBases.value.map(kb => ({
      id: kb.id,
      name: kb.name,
    }))
  }

  filterMentionItems(search)
}

function filterMentionItems(search) {
  const s = search.toLowerCase()
  mentionPicker.value.filteredItems = mentionPicker.value.items.filter(item =>
    item.name.toLowerCase().includes(s)
  )
}

function handleMentionSearch() {
  filterMentionItems(mentionPicker.value.search)
}

function selectMentionItem(item) {
  const type = mentionPicker.value.type
  const prefix = type === 'doc' ? '@' : '#'

  const exists = selectedMentions.value.some(m => m.type === type && m.id === item.id)
  if (!exists) {
    selectedMentions.value.push({
      type,
      id: item.id,
      name: item.name,
      knowledge_base_id: item.knowledge_base_id,
    })
  }

  const inputEl = editableInputRef.value
  if (inputEl) {
    const currentText = inputEl.textContent || ''
    const mentionText = `【${prefix}${item.name}】 `
    const cleaned = currentText.replace(new RegExp(`【?[${prefix}][^\\s${prefix === '@' ? '#' : '@'}]*】?$`), '')
    inputEl.textContent = cleaned + mentionText

    inputEl.focus()

    const sel = window.getSelection()
    const newRange = document.createRange()
    const textNode = inputEl.firstChild
    if (textNode && textNode.nodeType === Node.TEXT_NODE) {
      newRange.setStart(textNode, (cleaned + mentionText).length)
      newRange.collapse(true)
    } else {
      newRange.selectNodeContents(inputEl)
      newRange.collapse(false)
    }
    sel.removeAllRanges()
    sel.addRange(newRange)
  }

  mentionPicker.value.show = false
}

function removeMention(idx) {
  selectedMentions.value.splice(idx, 1)
}

function handleDocumentClick(e) {
  if (mentionPicker.value.show) {
    const pickerEl = mentionPickerRef.value
    const wrapperEl = inputWrapperRef.value
    if (pickerEl && !pickerEl.contains(e.target) && wrapperEl && !wrapperEl.contains(e.target)) {
      mentionPicker.value.show = false
    }
  }
}

function handleInputKeydown(e) {
  if (e.key === 'Enter' && !e.shiftKey && !isComposing.value) {
    if (mentionPicker.value.show) {
      e.preventDefault()
      if (mentionPicker.value.filteredItems.length > 0) {
        selectMentionItem(mentionPicker.value.filteredItems[0])
      }
      return
    }
    e.preventDefault()
    handleSend()
  }
  if (e.key === 'Escape') {
    mentionPicker.value.show = false
  }
}

function handleFileSelect(file) {
  if (!file?.raw) return
  const url = URL.createObjectURL(file.raw)
  chatStore.addPendingFile({
    file: file.raw,
    name: file.name,
    size: file.raw.size,
    url,
  })
}

async function handleSend() {
  const query = (editableInputRef.value?.textContent || '').trim()
  if (!query && chatStore.pendingFiles.length === 0) return
  if (chatStore.isLoading) return

  const kbId = getSelectedKnowledgeBaseId()
  const documentIds = selectedMentions.value.filter(m => m.type === 'doc').map(m => m.id)
  const hasFiles = chatStore.pendingFiles.length > 0 || documentIds.length > 0
  const pendingFiles = [...chatStore.pendingFiles]
  editableInputRef.value.textContent = ''
  showLiveSteps.value = false

  const fullQuery = buildFullQuery(query)
  await chatStore.sendMessage(fullQuery, { knowledgeBaseId: kbId, documentIds, hasFiles, pendingFiles })
  selectedMentions.value = []
  chatStore.clearPendingFiles()
}

function getSelectedKnowledgeBaseId() {
  const kbMention = selectedMentions.value.find(m => m.type === 'kb')
  if (kbMention) return kbMention.id
  const docMention = selectedMentions.value.find(m => m.type === 'doc')
  if (docMention) return docMention.knowledge_base_id
  return null
}

function buildFullQuery(query) {
  let parts = []
  if (chatStore.pendingFiles.length > 0) {
    const fileNames = chatStore.pendingFiles.map(f => f.name).join('、')
    parts.push(`[上传文件：${fileNames}]`)
  }
  if (query) {
    parts.push(query)
  }
  return parts.join(' ')
}

function scrollToBottom() {
  if (chatAreaRef.value) {
    chatAreaRef.value.scrollTop = chatAreaRef.value.scrollHeight
  }
}

function renderMarkdown(text) {
  return md.render(text || '')
}

function getRouteLabel(routeType) {
  const map = {
    rag: '知识库检索',
    agent: 'Agent推理',
    chitchat: '闲聊',
    multimodal: '多模态',
  }
  return map[routeType] || routeType
}

function truncateStep(detail) {
  if (!detail) return ''
  return detail.length > 150 ? detail.substring(0, 150) + '...' : detail
}

function formatStepTime(timestamp) {
  if (!timestamp) return ''
  const d = new Date(timestamp)
  return `${d.getMinutes().toString().padStart(2, '0')}:${d.getSeconds().toString().padStart(2, '0')}`
}

function formatFileSize(bytes) {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / (1024 * 1024)).toFixed(1) + ' MB'
}

function getFileIconClass(name) {
  const ext = (name || '').split('.').pop().toLowerCase()
  if (['pdf'].includes(ext)) return 'file-pdf'
  if (['doc', 'docx'].includes(ext)) return 'file-word'
  if (['xls', 'xlsx'].includes(ext)) return 'file-excel'
  if (['ppt', 'pptx'].includes(ext)) return 'file-ppt'
  if (['jpg', 'jpeg', 'png', 'gif', 'webp', 'svg'].includes(ext)) return 'file-image'
  if (['md', 'txt'].includes(ext)) return 'file-text'
  return 'file-default'
}

function getSourceFilename(src) {
  if (!src) return ''
  const meta = src.metadata || {}
  return meta.filename || src.filename || src.title || '未知文档'
}

function getSourceChapter(src) {
  if (!src) return ''
  const meta = src.metadata || {}
  return meta.chapter_title || ''
}

function toggleSourcesExpand(msg) {
  msg._sourcesExpanded = !msg._sourcesExpanded
}

function handleSourceClick(src, index) {
  if (!src) return
  const meta = src.metadata || {}
  const filename = meta.filename || src.filename || src.title || '未知文档'
  const chapter = meta.chapter_title || ''
  const chunkIndex = meta.chunk_index

  sourcePreviewTitle.value = chapter ? `${filename} - ${chapter}` : filename
  sourcePreviewContent.value = src.content || '暂无内容'
  sourcePreviewMeta.value = {
    filename,
    chapter_title: chapter,
    chunk_index: chunkIndex,
  }

  // 提取内容质量检测结果
  const contentQuality = meta.content_quality || {}
  sourcePreviewQuality.value = contentQuality.quality || 'normal'

  sourcePreviewVisible.value = true
}

async function copyMessage(msg) {
  try {
    await navigator.clipboard.writeText(msg.content)
    msg._copied = true
    setTimeout(() => { msg._copied = false }, 2000)
  } catch {
    try {
      const textarea = document.createElement('textarea')
      textarea.value = msg.content
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand('copy')
      document.body.removeChild(textarea)
      msg._copied = true
      setTimeout(() => { msg._copied = false }, 2000)
    } catch {
      ElMessage.error('复制失败，请手动复制')
    }
  }
}

async function handleFeedback(msg, type) {
  if (msg._feedback === type) return
  if (type === 'positive') {
    try {
      await qaApi.submitFeedback({
        message_id: msg.message_id,
        feedback: 'positive',
      })
      msg._feedback = 'positive'
      ElMessage.success('感谢您的反馈')
    } catch (e) {
      ElMessage.error('反馈提交失败，请重试')
    }
  } else {
    feedbackTargetMsg.value = msg
    feedbackReason.value = ''
    feedbackDetail.value = ''
    feedbackDialogVisible.value = true
  }
}

async function submitNegativeFeedback() {
  if (!feedbackReason.value || !feedbackTargetMsg.value) return
  try {
    await qaApi.submitFeedback({
      message_id: feedbackTargetMsg.value.message_id,
      feedback: 'negative',
      reason: feedbackReason.value,
      detail: feedbackDetail.value,
    })
    feedbackTargetMsg.value._feedback = 'negative'
    feedbackDialogVisible.value = false
    ElMessage.success('感谢您的反馈，我们会持续改进')
  } catch (e) {
    ElMessage.error('反馈提交失败，请重试')
  }
}
</script>

<style scoped>
.qa-container {
  display: flex;
  height: 100%;
  background: #f7f8fa;
}

.qa-sidebar {
  width: 260px;
  background: #fff;
  border-right: 1px solid #eef0f4;
  display: flex;
  flex-direction: column;
}

.sidebar-header {
  padding: 16px;
}

.new-chat-btn {
  width: 100%;
  height: 44px;
  border-radius: 12px;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  color: white;
  border: none;
  font-size: 14px;
  font-weight: 500;
  transition: all 0.25s;
}

.new-chat-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 6px 20px rgba(79, 70, 229, 0.35);
}

.session-list {
  flex: 1;
  overflow-y: auto;
  padding: 0 8px;
}

.session-item {
  display: flex;
  align-items: center;
  padding: 10px 12px;
  border-radius: 10px;
  cursor: pointer;
  margin-bottom: 2px;
  transition: all 0.15s;
}

.session-item:hover {
  background: #f0f1f5;
}

.session-item.active {
  background: #eef0ff;
  color: #4f46e5;
}

.session-icon {
  font-size: 16px;
  color: #909399;
  margin-right: 8px;
  flex-shrink: 0;
}

.session-item.active .session-icon {
  color: #4f46e5;
}

.session-title {
  font-size: 13px;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}

.session-del {
  opacity: 0;
  transition: opacity 0.15s;
}

.session-item:hover .session-del {
  opacity: 1;
}

.qa-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: #f7f8fa;
}

.chat-area {
  flex: 1;
  overflow-y: auto;
  padding: 32px 24px;
  scroll-behavior: smooth;
}

.empty-state {
  text-align: center;
  padding-top: 120px;
  max-width: 520px;
  margin: 0 auto;
}

.empty-icon {
  width: 68px;
  height: 68px;
  border-radius: 20px;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 26px;
  font-weight: 700;
  color: white;
  margin: 0 auto 24px;
  box-shadow: 0 8px 28px rgba(79, 70, 229, 0.3);
}

.empty-title {
  font-size: 24px;
  color: #1a1a2e;
  font-weight: 600;
  margin-bottom: 8px;
}

.empty-desc {
  color: #909399;
  font-size: 14px;
  margin-bottom: 32px;
  line-height: 1.6;
}

.empty-suggestions {
  display: flex;
  gap: 12px;
  justify-content: center;
  flex-wrap: wrap;
}

.suggestion-chip {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 10px 20px;
  border-radius: 12px;
  background: #fff;
  border: 1px solid #e4e7ed;
  font-size: 13px;
  color: #606266;
  cursor: pointer;
  transition: all 0.2s;
}

.suggestion-chip:hover {
  border-color: #4f46e5;
  color: #4f46e5;
  background: #f5f3ff;
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(79, 70, 229, 0.12);
}

.chip-icon {
  font-size: 16px;
}

.message {
  display: flex;
  gap: 12px;
  margin-bottom: 24px;
  max-width: 840px;
  margin-left: auto;
  margin-right: auto;
  animation: fadeInUp 0.3s ease;
}

@keyframes fadeInUp {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

.message.user {
  flex-direction: row-reverse;
}

.message-avatar {
  width: 36px;
  height: 36px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 700;
  flex-shrink: 0;
}

.message-avatar.user {
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  color: white;
}

.message-avatar.assistant {
  background: linear-gradient(135deg, #10b981, #059669);
  color: white;
}

.message-content {
  max-width: 72%;
  min-width: 0;
}

.message-route-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 10px;
  border-radius: 10px;
  background: #f0f1f5;
  font-size: 11px;
  color: #909399;
  margin-bottom: 6px;
}

.route-icon {
  font-size: 12px;
}

.message-bubble {
  padding: 14px 18px;
  border-radius: 16px;
  line-height: 1.7;
  font-size: 14px;
  word-break: break-word;
}

.message-bubble.user {
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  color: white;
  border-bottom-right-radius: 4px;
}

.message-bubble.assistant {
  background: #fff;
  color: #303133;
  border: 1px solid #eef0f4;
  border-bottom-left-radius: 4px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.04);
}

.message-bubble.error-bubble {
  background: #fef0f0;
  border-color: #fde2e2;
  color: #c45656;
}

.message-bubble.streaming {
  min-height: 40px;
}

.message-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 4px;
  opacity: 0;
  transition: opacity 0.2s;
}

.message:hover .message-actions {
  opacity: 1;
}

.copy-btn {
  padding: 2px 8px;
  color: #c0c4cc;
  font-size: 12px;
  border-radius: 6px;
  transition: all 0.2s;
  display: inline-flex;
  align-items: center;
  gap: 3px;
}

.copy-btn:hover {
  color: #606266;
  background: #f0f1f5;
}

.copy-btn.copied {
  color: #67c23a;
}

.copy-btn .copy-label {
  font-size: 12px;
}

.copy-btn .el-icon {
  font-size: 13px;
}

.error-indicator {
  display: inline-flex;
  align-items: center;
  margin-right: 6px;
  color: #f56c6c;
  font-size: 16px;
}

.error-msg .message-avatar.assistant {
  background: linear-gradient(135deg, #f56c6c, #e04040);
}

.message-text :deep(p) {
  margin: 0 0 8px;
}

.message-text :deep(p:last-child) {
  margin-bottom: 0;
}

.message-text :deep(code) {
  background: rgba(0, 0, 0, 0.06);
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 13px;
}

.message-bubble.user .message-text :deep(code) {
  background: rgba(255, 255, 255, 0.2);
}

.message-text :deep(pre) {
  background: #1e1e2e;
  color: #cdd6f4;
  padding: 14px;
  border-radius: 10px;
  overflow-x: auto;
  margin: 8px 0;
}

.message-text :deep(pre code) {
  background: none;
  padding: 0;
  color: inherit;
}

.message-text :deep(ul),
.message-text :deep(ol) {
  padding-left: 20px;
  margin: 4px 0;
}

.message-text :deep(li) {
  margin: 2px 0;
}

.thinking-indicator {
  display: flex;
  align-items: center;
  gap: 10px;
}

.thinking-dots {
  display: flex;
  gap: 5px;
}

.thinking-dots span {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #4f46e5;
  animation: dotPulse 1.4s infinite ease-in-out both;
}

.thinking-dots span:nth-child(1) { animation-delay: 0s; }
.thinking-dots span:nth-child(2) { animation-delay: 0.2s; }
.thinking-dots span:nth-child(3) { animation-delay: 0.4s; }

@keyframes dotPulse {
  0%, 80%, 100% { transform: scale(0.6); opacity: 0.4; }
  40% { transform: scale(1); opacity: 1; }
}

.thinking-text {
  font-size: 13px;
  color: #909399;
}

.typing-cursor {
  display: inline-block;
  width: 2px;
  height: 16px;
  background: #4f46e5;
  margin-left: 2px;
  vertical-align: text-bottom;
  animation: cursorBlink 1s infinite;
}

@keyframes cursorBlink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}

.message-sources {
  margin-top: 10px;
  border-radius: 10px;
  background: #fafbfc;
  border: 1px solid #eef0f4;
}

.sources-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  font-size: 12px;
  font-weight: 600;
  color: #606266;
  background: #f5f6f8;
  border-bottom: 1px solid #eef0f4;
  cursor: pointer;
  user-select: none;
  transition: background 0.15s;
}

.sources-header:hover {
  background: #eef0f4;
}

.sources-count {
  margin-left: auto;
  font-weight: 400;
  font-size: 11px;
  color: #909399;
  background: #eef0f4;
  padding: 1px 8px;
  border-radius: 8px;
}

.sources-expand-icon {
  font-size: 12px;
  color: #909399;
  transition: transform 0.2s;
  transform: rotate(-90deg);
}

.sources-expand-icon.expanded {
  transform: rotate(0deg);
}

.sources-list {
  padding: 4px 0;
}

.source-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 14px;
  cursor: pointer;
  transition: background 0.15s;
  gap: 8px;
}

.source-item:hover {
  background: #f5f3ff;
}

.source-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex: 1;
}

.source-index {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: #eef0f4;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  font-weight: 600;
  color: #606266;
  flex-shrink: 0;
}

.source-item:hover .source-index {
  background: #4f46e5;
  color: #fff;
}

.source-info {
  display: flex;
  flex-direction: column;
  min-width: 0;
  gap: 2px;
}

.source-filename {
  font-size: 13px;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 500;
}

.source-chapter {
  font-size: 11px;
  color: #909399;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.source-score {
  color: #4f46e5;
  font-weight: 600;
  font-size: 11px;
}

.source-preview-icon {
  color: #c0c4cc;
  font-size: 14px;
  transition: color 0.15s;
}

.source-item:hover .source-preview-icon {
  color: #4f46e5;
}

.agent-steps {
  margin-top: 10px;
}

.steps-collapse :deep(.el-collapse-item__header) {
  background: transparent;
  border: none;
  height: 32px;
  line-height: 32px;
}

.steps-collapse :deep(.el-collapse-item__wrap) {
  border: none;
  background: transparent;
}

.steps-collapse :deep(.el-collapse-item__content) {
  padding: 0;
}

.steps-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: #909399;
}

.steps-title-icon {
  color: #4f46e5;
}

.steps-count {
  background: #f0f1f5;
  padding: 1px 8px;
  border-radius: 8px;
  font-size: 11px;
}

.step-timeline {
  padding: 4px 0;
}

.step-item {
  display: flex;
  gap: 10px;
}

.step-connector {
  display: flex;
  flex-direction: column;
  align-items: center;
  width: 16px;
  flex-shrink: 0;
}

.step-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  flex-shrink: 0;
  position: relative;
}

.step-dot.route { background: #4f46e5; }
.step-dot.thought { background: #8b5cf6; }
.step-dot.thinking { background: #3b82f6; }
.step-dot.plan { background: #f59e0b; }
.step-dot.act { background: #10b981; }
.step-dot.tool_result { background: #06b6d4; }
.step-dot.observe { background: #ec4899; }
.step-dot.respond { background: #10b981; }

.dot-pulse {
  position: absolute;
  inset: -3px;
  border-radius: 50%;
  border: 2px solid currentColor;
  animation: dotPulseRing 1.5s infinite;
}

.step-dot.route .dot-pulse { color: #4f46e5; }
.step-dot.thought .dot-pulse { color: #8b5cf6; }
.step-dot.thinking .dot-pulse { color: #3b82f6; }
.step-dot.act .dot-pulse { color: #10b981; }
.step-dot.respond .dot-pulse { color: #10b981; }

@keyframes dotPulseRing {
  0% { transform: scale(1); opacity: 0.8; }
  100% { transform: scale(1.8); opacity: 0; }
}

.step-line {
  width: 2px;
  flex: 1;
  min-height: 12px;
  background: #e4e7ed;
}

.step-body {
  padding-bottom: 12px;
  min-width: 0;
}

.step-header {
  display: flex;
  align-items: center;
  gap: 8px;
}

.step-label {
  font-size: 12px;
  font-weight: 600;
  color: #303133;
}

.step-time {
  font-size: 11px;
  color: #c0c4cc;
}

.step-detail {
  font-size: 12px;
  color: #909399;
  margin-top: 2px;
  line-height: 1.5;
  word-break: break-all;
}

.streaming-steps .steps-mini-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 8px;
  background: #f5f3ff;
  font-size: 12px;
  color: #4f46e5;
  cursor: pointer;
  margin-bottom: 8px;
  transition: background 0.15s;
}

.streaming-steps .steps-mini-bar:hover {
  background: #ede9fe;
}

.expand-icon {
  transition: transform 0.2s;
  margin-left: auto;
}

.expand-icon.expanded {
  transform: rotate(180deg);
}

.input-area {
  border-top: 1px solid #eef0f4;
  background: #fff;
  padding: 12px 24px 16px;
}

.pending-files-bar {
  display: flex;
  gap: 8px;
  padding: 8px 0;
  overflow-x: auto;
  flex-wrap: wrap;
}

.pending-file-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border-radius: 10px;
  background: #f5f6f8;
  border: 1px solid #eef0f4;
  min-width: 0;
  max-width: 220px;
}

.file-icon-wrap {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: white;
}

.file-icon-wrap.file-pdf { background: #ef4444; }
.file-icon-wrap.file-word { background: #3b82f6; }
.file-icon-wrap.file-excel { background: #22c55e; }
.file-icon-wrap.file-ppt { background: #f97316; }
.file-icon-wrap.file-image { background: #a855f7; }
.file-icon-wrap.file-text { background: #6b7280; }
.file-icon-wrap.file-default { background: #94a3b8; }

.file-info {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.file-name {
  font-size: 12px;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 120px;
}

.file-size {
  font-size: 11px;
  color: #909399;
}

.file-remove {
  color: #909399;
  padding: 2px;
  flex-shrink: 0;
}

.file-remove:hover {
  color: #f56c6c;
}

.input-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.input-left-tools {
  display: flex;
  align-items: center;
  flex-shrink: 0;
}

.tool-icon-btn {
  font-size: 20px;
  color: #909399;
  padding: 6px;
}

.tool-icon-btn:hover {
  color: #4f46e5;
}

.input-wrapper {
  flex: 1;
  position: relative;
  min-width: 0;
}

.editable-input {
  min-height: 44px;
  max-height: 120px;
  padding: 10px 14px;
  border: 1px solid #dcdfe6;
  border-radius: 12px;
  font-size: 14px;
  line-height: 1.5;
  outline: none;
  overflow-y: auto;
  word-break: break-word;
  transition: border-color 0.2s;
  background: #fafbfc;
}

.editable-input:focus {
  border-color: #4f46e5;
  background: #fff;
  box-shadow: 0 0 0 2px rgba(79, 70, 229, 0.1);
}

.editable-input:empty::before {
  content: attr(data-placeholder);
  color: #c0c4cc;
  pointer-events: none;
}

.mention-picker {
  position: absolute;
  bottom: 100%;
  left: 0;
  right: 0;
  margin-bottom: 8px;
  background: #fff;
  border: 1px solid #e4e7ed;
  border-radius: 12px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.12);
  z-index: 100;
  max-height: 280px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.mention-picker-header {
  padding: 10px 12px;
  border-bottom: 1px solid #f0f1f5;
  display: flex;
  align-items: center;
  gap: 8px;
}

.mention-picker-title {
  font-size: 12px;
  font-weight: 600;
  color: #303133;
  white-space: nowrap;
}

.mention-search {
  flex: 1;
}

.mention-search :deep(.el-input__wrapper) {
  border-radius: 8px;
  box-shadow: none;
  background: #f5f6f8;
}

.mention-picker-list {
  overflow-y: auto;
  max-height: 200px;
  padding: 4px 0;
}

.mention-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 14px;
  cursor: pointer;
  transition: background 0.15s;
}

.mention-item:hover {
  background: #f5f3ff;
}

.mention-item-icon {
  color: #4f46e5;
  flex-shrink: 0;
}

.mention-item-info {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.mention-item-name {
  font-size: 13px;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mention-item-kb {
  font-size: 11px;
  color: #909399;
}

.mention-empty {
  padding: 20px;
  text-align: center;
  color: #c0c4cc;
  font-size: 13px;
}

.send-btn {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  background: linear-gradient(135deg, #4f46e5, #7c3aed);
  color: white;
  border: none;
  font-size: 18px;
  flex-shrink: 0;
  transition: all 0.25s;
}

.send-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 4px 16px rgba(79, 70, 229, 0.35);
}
</style>

<style>
.source-preview-dialog .el-dialog__header {
  border-bottom: 1px solid #eef0f4;
  padding-bottom: 12px;
}

.source-preview-dialog .el-dialog__body {
  padding: 0;
  max-height: 60vh;
  overflow-y: auto;
}

.source-preview-content {
  padding: 16px 20px;
}

.source-preview-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 16px;
  padding-bottom: 12px;
  border-bottom: 1px solid #f0f1f5;
}

.source-preview-meta .meta-item {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: #909399;
  background: #f5f6f8;
  padding: 3px 10px;
  border-radius: 6px;
}

.source-preview-meta .meta-item .el-icon {
  font-size: 13px;
}

.source-quality-alert {
  margin-bottom: 12px;
}

.source-preview-text {
  font-size: 14px;
  line-height: 1.8;
  color: #303133;
  word-break: break-word;
}

.source-preview-text p {
  margin: 0 0 8px 0;
}

.source-preview-text p:last-child {
  margin-bottom: 0;
}

.message-feedback {
  margin-top: 6px;
}

.feedback-actions {
  display: flex;
  gap: 2px;
}

.feedback-btn {
  padding: 4px 8px;
  color: #c0c4cc;
  font-size: 16px;
  border-radius: 6px;
  transition: all 0.2s;
}

.feedback-btn:hover {
  color: #606266;
  background: #f0f1f5;
}

.feedback-btn.active.is-positive,
.feedback-btn.active {
  color: #4f46e5;
  background: #eef0ff;
}

.feedback-reason-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 16px;
}

.feedback-reason-item {
  display: flex;
  align-items: center;
  padding: 10px 12px;
  border: 1px solid #eef0f4;
  border-radius: 10px;
  cursor: pointer;
  transition: all 0.2s;
}

.feedback-reason-item:hover {
  border-color: #c0c4cc;
  background: #fafafa;
}

.feedback-reason-item.selected {
  border-color: #4f46e5;
  background: #f5f3ff;
}

.reason-icon {
  font-size: 18px;
  color: #909399;
  margin-right: 10px;
  flex-shrink: 0;
}

.feedback-reason-item.selected .reason-icon {
  color: #4f46e5;
}

.reason-info {
  flex: 1;
}

.reason-label {
  display: block;
  font-size: 14px;
  color: #303133;
  font-weight: 500;
}

.reason-desc {
  display: block;
  font-size: 12px;
  color: #909399;
  margin-top: 2px;
}

.reason-check {
  color: #4f46e5;
  font-size: 16px;
  flex-shrink: 0;
}

.feedback-detail-input {
  margin-top: 4px;
}
</style>
