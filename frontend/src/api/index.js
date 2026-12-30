/**
 * 所有后端接口调用集中在这里。
 * 好处：接口路径只写一次，后端改路径时只改这个文件。
 */
import http from './http'

// ---------- 认证 ----------
export const register = (payload) => http.post('/auth/register', payload)
export const login = (payload) => http.post('/auth/login', payload)
export const fetchMe = () => http.get('/auth/me')
export const updatePreferences = (payload) => http.put('/auth/me/preferences', payload)

// ---------- 课程 ----------
export const listCourses = () => http.get('/courses')
export const createCourse = (payload) => http.post('/courses', payload)
export const updateCourse = (id, payload) => http.put(`/courses/${id}`, payload)
export const deleteCourse = (id) => http.delete(`/courses/${id}`)

/** 上传教务系统导出的 .xls（其实是 HTML 表格），由后端解析并填补课表。 */
export const importCourses = (file, replace = false) => {
  const form = new FormData()
  form.append('file', file)
  if (replace) form.append('replace', 'true')
  return http.post('/courses/import', form)
}

// ---------- 日程 ----------
export const listEvents = (params) => http.get('/events', { params })
export const createEvent = (payload) => http.post('/events', payload)
export const updateEvent = (id, payload) => http.put(`/events/${id}`, payload)
export const deleteEvent = (id) => http.delete(`/events/${id}`)

// ---------- 任务 ----------
export const listTasks = (params) => http.get('/tasks', { params })
export const createTask = (payload) => http.post('/tasks', payload)
export const updateTask = (id, payload) => http.patch(`/tasks/${id}`, payload)
export const completeTaskSlot = (id, slot) => http.post(`/tasks/${id}/slots/${slot}/complete`)
export const previewReschedule = (payload) => http.post('/plans/reschedule', payload)
export const deleteTask = (id) => http.delete(`/tasks/${id}`)

// ---------- 看板 / 周视图 / 元数据 ----------
export const fetchDashboard = () => http.get('/dashboard')
export const fetchMeta = () => http.get('/meta')
export const fetchWeek = (start) => http.get('/schedule/week', { params: { start } })

// ---------- 计划 ----------
export const generatePlan = (payload) => http.post('/plans/generate', payload)
export const getPlan = (id) => http.get(`/plans/${id}`)
export const listPlans = () => http.get('/plans')
export const getActivePlan = () => http.get('/plans/active')
export const getDraftPlan = () => http.get('/plans/draft')
export const applyPlan = (id, itemIds = null) =>
  http.post(`/plans/${id}/apply`, itemIds ? { item_ids: itemIds } : undefined)
export const discardPlan = (id) => http.post(`/plans/${id}/discard`)
export const sendFeedback = (id, payload) => http.post(`/plans/${id}/feedback`, payload)

// ---------- Agent 运行记录 ----------
export const listRuns = () => http.get('/runs')
export const getRun = (id) => http.get(`/runs/${id}`)

// ---------- 记忆与知识库 ----------
export const askAssistant = (question) => http.post('/assistant/ask', { question })
export const listMemories = () => http.get('/memories')
export const addMemory = (payload) => http.post('/memories', payload)
export const deleteMemory = (id) => http.delete(`/memories/${id}`)
export const searchKnowledge = (q) => http.get('/knowledge/search', { params: { q } })
export const listKnowledgeDocs = () => http.get('/knowledge/docs')
export const getKnowledgeDoc = (id) => http.get(`/knowledge/docs/${id}`)
export const createKnowledgeDoc = (payload) => http.post('/knowledge/docs', payload)
export const deleteKnowledgeDoc = (id) => http.delete(`/knowledge/docs/${id}`)

// ---------- 提醒与通知 ----------
export const listReminders = () => http.get('/reminders')
export const listNotifications = () => http.get('/notifications')
export const tickReminders = () => http.post('/reminders/tick')
export const demoFireReminder = () => http.post('/reminders/demo-fire')

// ---------- 演示模式 ----------
export const getDemoStatus = () => http.get('/demo/status')
export const setMockMode = (enabled) => http.post('/demo/mock-mode', { enabled })

/**
 * 流式生成计划（SSE）。
 *
 * 为什么不用 EventSource：它不能带 Authorization 头。这里用 fetch + ReadableStream，
 * 自己按 SSE 的 "event:" / "data:" 行解析。
 */
export async function generatePlanStream(payload, onEvent, signal) {
  const token = localStorage.getItem('token')
  const response = await fetch('/api/plans/generate/stream', {
    signal,
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(payload),
  })

  if (!response.ok) {
    let message = `生成失败（${response.status}）`
    try {
      const body = await response.json()
      if (body?.message) message = body.message
    } catch {
      // 忽略解析失败
    }
    throw new Error(message)
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  let terminal = false
  const dispatch = (frame) => {
    let event = 'message'
    const dataLines = []
    for (const line of frame.split(/\r?\n/)) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
    }
    if (!dataLines.length) return
    let data
    try {
      data = JSON.parse(dataLines.join('\n'))
    } catch {
      return
    }
    if (event === 'done' || event === 'error') terminal = true
    onEvent(event, data)
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      buffer += decoder.decode(value, { stream: true })
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop()

      for (const frame of frames) {
        dispatch(frame)
        if (terminal) return
      }
    }
    // 服务端理论上以空行结尾；这里兜底处理最后一个不完整的帧
    if (buffer.trim()) dispatch(buffer)
    if (!terminal) throw new Error('规划连接中断，请刷新查看结果')
  } finally {
    // 提前 break（收到 done/error）时释放连接，避免后台 worker 白跑
    try {
      await reader.cancel()
    } catch {
      // 已关闭或不可取消，忽略
    }
  }
}
