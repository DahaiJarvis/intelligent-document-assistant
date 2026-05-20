import { defineStore } from 'pinia'
import { ref } from 'vue'
import { qaApi } from '../api'

export const useChatStore = defineStore('chat', () => {
  const sessions = ref([])
  const currentSessionId = ref(null)
  const messages = ref([])
  const isLoading = ref(false)
  const streamingContent = ref('')
  const agentSteps = ref([])
  const currentRoute = ref(null)
  const currentSources = ref([])
  const error = ref(null)
  const pendingFiles = ref([])

  async function loadSessions() {
    try {
      const res = await qaApi.listSessions()
      if (res.code === 200) {
        sessions.value = res.data.sessions || []
      }
    } catch (e) {
      console.error('Failed to load sessions:', e)
    }
  }

  async function createSession(knowledgeBaseId = null) {
    try {
      const res = await qaApi.createSession({
        knowledge_base_id: knowledgeBaseId,
        title: '新对话',
      })
      if (res.code === 200) {
        currentSessionId.value = res.data.id
        messages.value = []
        agentSteps.value = []
        await loadSessions()
        return res
      }
    } catch (e) {
      console.error('Failed to create session:', e)
    }
    return null
  }

  async function loadMessages(sessionId) {
    currentSessionId.value = sessionId
    try {
      const res = await qaApi.getMessages(sessionId)
      if (res.code === 200) {
        messages.value = (res.data || []).map(m => ({
          ...m,
          message_id: m.id || null,
          sources: typeof m.sources === 'string' ? safeParseJSON(m.sources) : (m.sources || []),
          agent_steps: m.agent_steps || [],
          _sourcesExpanded: false,
        }))
      }
    } catch (e) {
      console.error('Failed to load messages:', e)
    }
    agentSteps.value = []
  }

  async function sendMessage(query, options = {}) {
    if (!query.trim()) return

    if (!currentSessionId.value) {
      const sessionRes = await createSession(options.knowledgeBaseId)
      if (!sessionRes) {
        error.value = '创建会话失败，请重试'
        return
      }
    }

    messages.value.push({
      role: 'user',
      content: query,
      created_at: new Date().toISOString(),
    })

    isLoading.value = true
    streamingContent.value = ''
    agentSteps.value = []
    currentRoute.value = null
    currentSources.value = []
    error.value = null

    let messageFinalized = false
    let streamingDone = false
    let fileContexts = []

    if (options.pendingFiles && options.pendingFiles.length > 0) {
      try {
        const rawFiles = options.pendingFiles.map(f => f.file || f.raw).filter(Boolean)
        if (rawFiles.length > 0) {
          const parseRes = await qaApi.parseFiles(rawFiles)
          if (parseRes.code === 200 && parseRes.data) {
            fileContexts = parseRes.data.filter(item => item.success).map(item => ({
              filename: item.filename,
              content: item.content,
              file_type: item.file_type,
            }))
          }
        }
      } catch (e) {
        console.error('Failed to parse uploaded files:', e)
      }
    }

  try {
    const response = await qaApi.askStream({
      query,
      knowledge_base_id: options.knowledgeBaseId || null,
      document_ids: options.documentIds || [],
      session_id: currentSessionId.value,
      has_files: options.hasFiles || false,
      file_contexts: fileContexts,
    })

    if (!response.ok) {
      let errorMsg = `请求失败 (${response.status})`
      try {
        const errData = await response.json()
        errorMsg = errData.message || errData.msg || errorMsg
      } catch (_) {}
      if (response.status === 401) {
        errorMsg = '登录已过期，请重新登录'
        window.location.href = '/login'
        return
      }
      pushAssistantMessage(errorMsg, 'error')
      messageFinalized = true
      return
    }

    const reader = response.body?.getReader()
    if (!reader) {
      pushAssistantMessage('浏览器不支持流式读取，请使用现代浏览器', 'error')
      messageFinalized = true
      return
    }

    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''

      for (const line of lines) {
        if (messageFinalized) break
        const trimmed = line.trim()
        if (!trimmed || !trimmed.startsWith('data:')) continue

        const jsonStr = trimmed.startsWith('data: ') ? trimmed.slice(6) : trimmed.slice(5)
        if (!jsonStr.trim()) continue

        const event = safeParseJSON(jsonStr)
        if (!event) continue

        handleSSEEvent(event)
        if (event.type === 'error') {
          messageFinalized = true
        } else if (event.type === 'done') {
          streamingDone = true
        }
      }
    }

    if (!messageFinalized && buffer.trim()) {
      const trimmed = buffer.trim()
      if (trimmed.startsWith('data:')) {
        const jsonStr = trimmed.startsWith('data: ') ? trimmed.slice(6) : trimmed.slice(5)
        if (jsonStr.trim()) {
          const event = safeParseJSON(jsonStr)
          if (event) {
            handleSSEEvent(event)
            if (event.type === 'error') {
              messageFinalized = true
            } else if (event.type === 'done') {
              streamingDone = true
            }
          }
        }
      }
    }

    if (!messageFinalized && !streamingDone && streamingContent.value) {
      finalizeStreamingMessage()
    } else if (!messageFinalized && !streamingDone) {
      pushAssistantMessage('未收到有效回复，请重试', 'error')
    }
  } catch (err) {
    console.error('Stream error:', err)
    if (!messageFinalized && !streamingDone && streamingContent.value) {
      finalizeStreamingMessage()
    } else if (!messageFinalized && !streamingDone) {
      pushAssistantMessage('网络请求失败，请检查网络连接后重试', 'error')
    }
  } finally {
    isLoading.value = false
    loadSessions()
  }
  }

  function handleSSEEvent(event) {
    const eventType = event.type
    const eventData = event.data || {}

    switch (eventType) {
      case 'route':
        currentRoute.value = eventData.intent || 'rag'
        agentSteps.value = [{
          type: 'route',
          label: '意图识别',
          detail: formatRouteDetail(eventData),
          intent: eventData.intent,
          timestamp: Date.now(),
        }]
        break

      case 'sources':
        if (Array.isArray(eventData)) {
          currentSources.value = eventData
        }
        break

      case 'thinking':
        agentSteps.value.push({
          type: 'thinking',
          label: formatThinkingLabel(eventData.step),
          detail: eventData.text || '',
          step: eventData.step,
          timestamp: Date.now(),
        })
        break

      case 'thought':
        agentSteps.value.push({
          type: 'thought',
          label: eventData.status === 'fast_path' ? '快速推理' : '思考分析',
          detail: formatThoughtDetail(eventData),
          timestamp: Date.now(),
        })
        break

      case 'plan':
        agentSteps.value.push({
          type: 'plan',
          label: '制定计划',
          detail: formatPlanDetail(eventData),
          timestamp: Date.now(),
        })
        break

      case 'act':
        agentSteps.value.push({
          type: 'act',
          label: '执行工具',
          detail: formatActDetail(eventData),
          timestamp: Date.now(),
        })
        break

      case 'tool_result':
        agentSteps.value.push({
          type: 'tool_result',
          label: '工具结果',
          detail: formatToolResultDetail(eventData),
          timestamp: Date.now(),
        })
        break

      case 'observe':
        agentSteps.value.push({
          type: 'observe',
          label: '观察评估',
          detail: formatObserveDetail(eventData),
          timestamp: Date.now(),
        })
        break

      case 'respond':
        agentSteps.value.push({
          type: 'respond',
          label: '生成回答',
          detail: '正在组织语言生成回答...',
          timestamp: Date.now(),
        })
        break

      case 'content':
        if (eventData.text) {
          streamingContent.value += eventData.text
        }
        break

      case 'done':
        finalizeStreamingMessage(eventData)
        break

      case 'message_info':
        updateLastAssistantMessageId(eventData.message_id)
        break

      case 'error':
        pushAssistantMessage(
          eventData.message || '处理过程中出现错误',
          'error'
        )
        streamingContent.value = ''
        break
    }
  }

  function finalizeStreamingMessage(doneData = null) {
    const routeType = (doneData && doneData.route_type) || currentRoute.value || 'rag'
    const sources = (doneData && doneData.sources) || currentSources.value || []
    const finalContent = streamingContent.value || (doneData && doneData.response) || ''

    if (finalContent) {
      pushAssistantMessage(finalContent, routeType, sources)
    }

    streamingContent.value = ''
    currentSources.value = []
  }

  function pushAssistantMessage(content, routeType = 'rag', sources = []) {
    const sourceList = Array.isArray(sources) ? sources : []
    messages.value.push({
      role: 'assistant',
      content,
      route_type: routeType,
      sources: sourceList,
      agent_steps: [...agentSteps.value],
      created_at: new Date().toISOString(),
      _sourcesExpanded: false,
      message_id: null,
    })
  }

  function updateLastAssistantMessageId(messageId) {
    if (!messageId) return
    for (let i = messages.value.length - 1; i >= 0; i--) {
      if (messages.value[i].role === 'assistant') {
        messages.value[i].message_id = messageId
        break
      }
    }
  }

  function addPendingFile(file) {
    pendingFiles.value.push(file)
  }

  function removePendingFile(index) {
    if (pendingFiles.value[index]?.url) {
      URL.revokeObjectURL(pendingFiles.value[index].url)
    }
    pendingFiles.value.splice(index, 1)
  }

  function clearPendingFiles() {
    pendingFiles.value.forEach(f => {
      if (f.url) URL.revokeObjectURL(f.url)
    })
    pendingFiles.value = []
  }

  function formatThinkingLabel(step) {
    const labelMap = {
      retrieval: '文档检索',
      retrieval_done: '检索完成',
      generation: '答案生成',
      verification: '准确性验证',
      verified: '验证通过',
      regenerating: '重新生成',
    }
    return labelMap[step] || '处理中'
  }

  function formatRouteDetail(data) {
    const intentMap = {
      knowledge_qa: '知识库检索',
      tool_call: '工具调用',
      chitchat: '闲聊',
      unknown: '未知',
    }
    const intent = intentMap[data.intent] || data.intent || ''
    const info = data.info || {}
    const reason = info.reason || ''
    const toolName = info.tool_name || ''
    let detail = `路由到: ${intent}`
    if (reason) detail += ` (${reason})`
    if (toolName) detail += ` → 工具: ${toolName}`
    return detail
  }

  function formatThoughtDetail(data) {
    if (data.status === 'fast_path') {
      const tools = data.suggested_tools || []
      return `快速路径: ${tools.join(', ')} - ${data.reason || ''}`
    }
    if (data.status === 'thinking') return '正在分析问题...'
    const parts = []
    if (data.needs_tool !== undefined) parts.push(data.needs_tool ? '需要工具' : '无需工具')
    if (data.suggested_tools?.length) parts.push(`建议: ${data.suggested_tools.join(', ')}`)
    if (data.reason) parts.push(data.reason.substring(0, 80))
    return parts.join(' | ') || '分析完成'
  }

  function formatPlanDetail(data) {
    if (data.status === 'planning') return '正在制定执行计划...'
    if (data.status === 'replanning') return '正在重新规划...'
    if (data.steps?.length) {
      return data.steps.map((s, i) => `${i + 1}. ${s.tool || s.id}${s.purpose ? ` - ${s.purpose}` : ''}`).join('\n')
    }
    return '计划制定完成'
  }

  function formatActDetail(data) {
    if (data.status === 'executing') {
      const step = data.step !== undefined ? `步骤${data.step + 1}` : ''
      const tool = data.tool || ''
      return [step, tool, data.purpose].filter(Boolean).join(' - ') || '正在执行...'
    }
    return data.tool_name || '执行完成'
  }

  function formatToolResultDetail(data) {
    const tool = data.tool || ''
    const success = data.success
    const preview = data.result_preview || ''
    if (success) {
      return `${tool}: 成功${preview ? ' - ' + preview.substring(0, 100) : ''}`
    }
    return `${tool}: 失败`
  }

  function formatObserveDetail(data) {
    if (data.status === 'observing') return '正在评估工具结果...'
    if (data.content) return data.content.substring(0, 100)
    if (data.observation) return String(data.observation).substring(0, 100)
    return '评估完成'
  }

  async function deleteSession(sessionId) {
    try {
      await qaApi.deleteSession(sessionId)
      if (currentSessionId.value === sessionId) {
        currentSessionId.value = null
        messages.value = []
        agentSteps.value = []
      }
      await loadSessions()
    } catch (e) {
      console.error('Failed to delete session:', e)
    }
  }

  function safeParseJSON(str) {
    try {
      return JSON.parse(str)
    } catch (_) {
      return null
    }
  }

  return {
    sessions,
    currentSessionId,
    messages,
    isLoading,
    streamingContent,
    agentSteps,
    currentRoute,
    currentSources,
    error,
    pendingFiles,
    loadSessions,
    createSession,
    loadMessages,
    sendMessage,
    deleteSession,
    addPendingFile,
    removePendingFile,
    clearPendingFiles,
  }
})
