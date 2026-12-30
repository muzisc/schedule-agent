<template>
  <div class="page">
    <!-- 左：输入 -->
    <div class="panel input-panel">
      <div class="panel-title">
        <el-icon><ChatDotRound /></el-icon>
        <span>跟助手说一句</span>
      </div>

      <el-input
        v-model="goal"
        type="textarea"
        :rows="4"
        maxlength="500"
        show-word-limit
        placeholder="例如：明天15:30去天目湖考试，持续90分钟"
        @keydown.ctrl.enter="run()"
      />

      <div class="row">
        <span class="label">规划天数</span>
        <el-radio-group v-model="horizonDays" size="small" :disabled="running || applying">
          <el-radio-button :value="1">1 天</el-radio-button>
          <el-radio-button :value="3">3 天</el-radio-button>
          <el-radio-button :value="5">5 天</el-radio-button>
          <el-radio-button :value="7">7 天</el-radio-button>
          <el-radio-button :value="14">14 天</el-radio-button>
        </el-radio-group>
      </div>
      <div class="range-hint">{{ rangeHint }}</div>

      <el-button
        type="primary"
        class="run-btn"
        :loading="running"
        :disabled="applying"
        :icon="MagicStick"
        @click="run()"
      >
        {{ running ? '正在规划…' : '生成计划' }}
      </el-button>

      <el-button v-if="running" @click="stopRun">停止生成</el-button>

      <div v-if="queued.length" class="queue-card">
        <strong>待重排 · {{ queued.length }} 项</strong>
        <div v-for="row in queued.slice(0, 3)" :key="row.id">{{ row.title }} · 剩余 {{ row.remaining_min }} 分钟</div>
        <el-button type="primary" plain :disabled="running || applying" @click="rescheduler.open(queued)">预览待排任务</el-button>
      </div>
      <RescheduleDialog ref="rescheduler" @applied="refreshActive" />
      <div class="examples">
        <div class="label">试试这些</div>
        <div v-for="item in examples" :key="item" class="example" @click="goal = item">
          {{ item }}
        </div>
      </div>

      <div class="qa-hint">
        只想查课程/班车？
        <el-button link type="primary" @click="$router.push('/assistant')">去助手问答</el-button>
      </div>

      <el-alert
        v-if="error"
        :title="error"
        type="error"
        show-icon
        :closable="false"
        class="error"
      />
    </div>

    <!-- 中：计划 -->
    <div class="panel plan-panel">
      <div class="panel-title">
        <el-icon><Calendar /></el-icon>
        <span>{{ answer ? '助手回答' : isSwap ? '替换安排' : plan?.metrics?.fixed ? '固定日程' : plan?.cancelled?.length ? '取消安排' : plan?.status === 'active' ? '生效计划' : '计划草稿' }}</span>
        <el-tag v-if="plan" size="small" effect="plain">v{{ plan.version }}</el-tag>
        <el-tag v-if="plan && ['active', 'confirmed'].includes(plan.status)" size="small" type="success" effect="plain">
          已采用
        </el-tag>
        <el-tag v-else-if="plan && plan.mode" size="small" type="info" effect="plain">
          {{ plan.mode === 'mock' ? '离线 mock' : '真实模型' }} · {{ plan.latency_ms }}ms
        </el-tag>
        <el-tag v-else-if="plan" size="small" type="info" effect="plain">已保存</el-tag>
      </div>

      <el-empty v-if="!plan && !answer" description="还没有生成计划" :image-size="90" />

      <!-- 用户问的是日程/课程/班车：图里走 responder 分支，不排时间 -->
      <template v-else-if="answer">
        <div class="answer-card">
          <div class="answer-title">{{ answerTitle }}</div>
          <div class="answer-text">{{ answer.answer }}</div>
          <div v-if="answer.citations?.length" class="citations">
            <div class="citations-title">依据</div>
            <div v-for="(cite, index) in answer.citations" :key="index" class="citation">
              · {{ cite }}
            </div>
          </div>
          <div v-if="answer.answer_kind === 'duration'" class="actions">
            <el-button v-for="minutes in [60, 90, 120]" :key="minutes"
              :disabled="goal.trim() !== submittedGoal" @click="setDuration(minutes)">
              {{ minutes }} 分钟
            </el-button>
          </div>
          <p v-if="['duration', 'clarify', 'blocked'].includes(answer.answer_kind)">
            可在左侧修改原句后重新生成。当前尚未写入日历。
          </p>
          <div v-else-if="answer.answer_kind === 'duplicate'" class="actions">
            <el-button type="primary" @click="$router.push('/tasks')">查看我的事项</el-button>
          </div>
          <div v-else class="actions">
            <el-button type="primary" @click="$router.push('/assistant')">
              去助手问答继续聊
            </el-button>
          </div>
        </div>
      </template>

      <template v-else-if="plan">
        <div class="summary-card">
          <div class="plan-range">
            {{ dayLabel(displayRange[0]) }}<template v-if="displayRange[0] !== displayRange[1]"> 至 {{ dayLabel(displayRange[1]) }}</template>
            <span v-if="plan.metrics.keep_active && !plan.cancelled?.length"> · 保留已有安排</span>
          </div>
          <div class="summary-text">{{ plan.explanation || plan.summary || '已生成计划' }}</div>
          <div v-if="!plan.cancelled?.length || shownItems.length" class="metrics">
            <span>{{ shownItems.length }} 条安排</span>
            <span>{{ hours(shownMinutes) }}</span>
            <span :class="{ danger: plan.metrics.hard_conflict_count > 0 }">
              冲突 {{ plan.metrics.conflict_count }}
            </span>
            <span v-if="plan.metrics.unplaced_count">未排入 {{ plan.metrics.unplaced_count }}</span>
          </div>
        </div>

        <el-alert
          v-if="plan.diff"
          type="info"
          :closable="false"
          show-icon
          class="diff-banner"
          :title="`和上一版相比：${plan.diff.summary}`"
        />

        <el-alert
          v-if="plan.cancelled?.length && !plan.metrics.keep_active"
          type="success"
          :closable="false"
          show-icon
          class="diff-banner"
          :title="`${plan.status === 'active' ? '已取消' : '将取消'}：${plan.cancelled.join('、')}`"
          :description="
            plan.status === 'active'
              ? '已从日历移除，并停止这条任务的提醒。'
              : '这是调整稿，点「确认取消」后才会真正从日历移除并停止提醒。'
          "
        />

        <div v-if="plan.warnings?.length" class="warnings">
          <el-icon><WarningFilled /></el-icon>
          <div>
            <div v-for="(warning, index) in plan.warnings.slice(0, 4)" :key="index">
              {{ warning }}
            </div>
          </div>
        </div>

        <div v-if="freeSlot" class="slot-editor">
          <div>在 {{ dayLabel(freeSlot.start.slice(0, 10)) }} {{ freeSlot.start.slice(11) }}–{{ freeSlot.end.slice(11) }} 安排新事项</div>
          <div class="slot-row">
            <el-input
              v-model="slotActivity"
              placeholder="例如开会、去图书馆，或写明新的时长"
              aria-label="原时段的新事项"
              clearable
              :disabled="running || applying"
              maxlength="120"
              @keyup.enter="previewSlot"
            />
            <el-button type="primary" plain :disabled="!slotActivity.trim() || running || applying" @click="previewSlot">
              {{ plan.status === 'draft' ? '预览替换' : '预览新增' }}
            </el-button>
          </div>
        </div>

        <div v-if="hasSplit && !plan.metrics.reschedule_ids && plan.status === 'draft'" class="select-hint">
          同一件事被拆成了几段，不想采用的时段可以取消勾选。
        </div>

        <div class="items">
          <div v-for="group in grouped" :key="group.date" class="day-group">
            <div class="day-head">
              <span>{{ group.label }}</span>
              <span class="day-total">{{ group.total }} 分钟</span>
            </div>
            <div
              v-for="item in group.items"
              :key="item.id || `${item.start}-${item.title}`"
              class="item"
              :class="{
                changed: changedKeys.has(item.start + item.title),
                excluded: excludedIds.has(item.id),
              }"
            >
              <el-checkbox
                v-if="plan.status === 'draft' && !isSwap && !plan.metrics.reschedule_ids && !item.locked && item.id"
                class="item-check"
                :disabled="applying"
                :model-value="!excludedIds.has(item.id)"
                :aria-label="`采用 ${item.title}`"
                @change="toggleItem(item.id, $event)"
              />
              <div class="item-time">{{ item.start.slice(11, 16) }}<br />{{ item.end.slice(11, 16) }}</div>
              <div class="item-body">
                <div class="item-title">
                  <el-tag v-if="item.locked" size="small" type="info">固定</el-tag>
                  {{ item.title }}
                  <el-tag v-if="item.campus" size="small" effect="plain">{{ item.campus }}</el-tag>
                </div>
                <div class="item-reason">{{ item.reason }}</div>
              </div>
            </div>
          </div>
        </div>

        <div v-if="plan.metrics.unplaced?.length" class="unplaced">
          <div class="unplaced-title">没排进去（{{ plan.metrics.unplaced.length }}）</div>
          <div v-for="(task, index) in plan.metrics.unplaced" :key="index" class="unplaced-item">
            · {{ task.title }}（P{{ task.priority }}，{{ task.estimate_min }} 分钟）
          </div>
        </div>

        <div v-if="plan.citations?.length" class="citations">
          <div class="citations-title">依据</div>
          <div v-for="(cite, index) in plan.citations" :key="index" class="citation">· {{ cite }}</div>
        </div>

        <div class="actions">
          <el-button
            v-if="plan.status === 'draft'"
            type="primary"
            :icon="Check"
            :loading="applying"
            :disabled="plan.items.length ? selectedCount === 0 : !plan.cancelled?.length || !!slotActivity.trim()"
            @click="apply"
          >
            {{
              plan.metrics.reschedule_ids ? '确认重排' :
              isSwap ? '确认替换' :
              plan.metrics.fixed ? '一起加入日历' :
              plan.cancelled?.length && !plan.items.length
                ? '确认取消'
                : selectedCount < plan.items.length
                  ? `采用选中的 ${selectedCount} 条安排`
                  : '采用这份计划'
            }}
          </el-button>
          <el-button v-if="!plan.metrics.fixed && !plan.metrics.reschedule_ids && !plan.cancelled?.length" :icon="ChatLineSquare" :disabled="applying" @click="feedbackVisible = true">提意见重排</el-button>
          <el-button v-if="plan.status === 'draft'" :icon="Close" :disabled="applying" @click="discard">放弃</el-button>
          <el-button v-if="plan.status !== 'draft' && (plan.cancelled?.length || plan.metrics.replacement || plan.metrics.reschedule_ids)" @click="$router.push('/week')">查看日历</el-button>
        </div>
      </template>
    </div>

    <!-- 右：Agent 链路 -->
    <div class="panel trace-panel">
      <div class="panel-title">
        <el-icon><Cpu /></el-icon>
        <span>Agent 执行链路</span>
        <el-tag v-if="running" size="small" type="warning" effect="dark">运行中</el-tag>
      </div>
      <AgentTrace :events="steps" :finished="finished" />
    </div>
  </div>

  <el-dialog v-model="feedbackVisible" title="哪里不满意？" width="420px">
    <el-form label-width="70px">
      <el-form-item label="评分">
        <el-rate v-model="feedbackForm.rating" />
      </el-form-item>
      <el-form-item label="问题">
        <el-checkbox-group v-model="feedbackTags">
          <el-checkbox value="太满">排得太满</el-checkbox>
          <el-checkbox value="晚上">排到了晚上</el-checkbox>
          <el-checkbox value="太早">排得太早</el-checkbox>
          <el-checkbox value="睡午觉">中午要午休</el-checkbox>
          <el-checkbox value="顺序">先后顺序不对</el-checkbox>
          <el-checkbox value="跨校区">跨校区没留时间</el-checkbox>
        </el-checkbox-group>
      </el-form-item>
      <el-form-item label="补充">
        <el-input v-model="feedbackForm.comment" type="textarea" :rows="2" placeholder="例如：这周事情太多，每天最多两小时" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="feedbackVisible = false">取消</el-button>
      <el-button type="primary" @click="submitFeedback">提交并记住</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import {
  Calendar,
  ChatDotRound,
  ChatLineSquare,
  Check,
  Close,
  Cpu,
  MagicStick,
  WarningFilled,
} from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'

import {
  applyPlan,
  discardPlan,
  generatePlanStream,
  getActivePlan,
  getDraftPlan,
  listTasks,
  sendFeedback,
} from '@/api'
import RescheduleDialog from '@/components/RescheduleDialog.vue'
import AgentTrace from '@/components/AgentTrace.vue'

const examples = [
  '下周三前把课设需求文档写完，每天最多两小时',
  '这周把六级真题刷完，别排晚上',
  '明天15:30去天目湖考试，持续90分钟',
]

const rescheduler = ref(null)
const queued = ref([])

async function refreshQueue() {
  try {
    queued.value = (await listTasks()).filter(task => task.queued)
  } catch {
    // 接口已提示
  }
}

async function refreshActive() {
  await refreshQueue()
  plan.value = await getActivePlan()
  answer.value = null
  steps.value = []
  finished.value = true
  resetSelection()
}

const goal = ref('')
const submittedGoal = ref('')
const answerTitle = computed(() => ({
  duration: '还需要确认时长',
  clarify: '请补充日程信息',
  blocked: '暂时无法安排',
  duplicate: '这个时段已安排',
}[answer.value?.answer_kind] || '查询结果'))

function setDuration(minutes) {
  goal.value = submittedGoal.value + '，持续' + minutes + '分钟'
  run()
}
const horizonDays = ref(7)
const rangeHint = computed(() => {
  const text = goal.value.replace(/\s+/g, '')
  const matches = text.match(/大后天|后天|明[天日]|今[天日夜晚]|[下这本]?(?:周|星期)[一二三四五六日天]/g) || []
  const offset = { 今天: 0, 今日: 0, 今晚: 0, 明天: 1, 明日: 1, 后天: 2, 大后天: 3 }[matches[0]]
  if (matches.length !== 1 || offset == null || /截止|最晚|前|期限|以内|为止|不晚于|月\d+/.test(text)) {
    return '指定活动日期时从当天算起，未指定或只说截止时间时从今天算起。'
  }
  const start = new Date()
  start.setDate(start.getDate() + offset)
  const end = new Date(start)
  end.setDate(start.getDate() + horizonDays.value - 1)
  const label = date => (date.getMonth() + 1) + ' 月 ' + date.getDate() + ' 日'
  return horizonDays.value === 1
    ? '只规划' + matches[0] + '（' + label(start) + '）'
    : '从' + matches[0] + '起，' + label(start) + ' 至 ' + label(end)
})
const running = ref(false)
const applying = ref(false)
let controller
onBeforeUnmount(() => controller?.abort())

function stopRun() {
  controller?.abort()
}
const finished = ref(false)
const error = ref('')
const plan = ref(null)
const slotActivity = ref('')
const isSwap = computed(() => plan.value?.metrics.replacement && plan.value.cancelled?.length)
const freeSlot = computed(() => {
  const slot = plan.value?.metrics.freed_slot
  return slot?.start && new Date(slot.start) > new Date() ? slot : null
})

function previewSlot() {
  if (!freeSlot.value || !slotActivity.value.trim() || running.value || applying.value) return
  const pending = plan.value.status === 'draft'
  const prefix = pending ? plan.value.goal + '，改成' : '在刚取消的时段安排'
  if (prefix.length + slotActivity.value.trim().length > 500) {
    ElMessage.warning('请缩短描述，整句最多 500 字')
    return
  }
  goal.value = prefix + slotActivity.value.trim()
  run(pending ? null : plan.value.id)
}

const answer = ref(null)
const steps = ref([])
const excludedIds = ref(new Set())

// 日历需要完整生效计划，规划页只展示本次提交的安排。
const displayRange = computed(() => plan.value.metrics.request_range || [
  plan.value.horizon_start, plan.value.horizon_end,
])
const shownItems = computed(() => {
  const retained = new Set(plan.value?.metrics?.retained_item_ids || [])
  return (plan.value?.items || []).filter(item => !retained.has(item.id))
})
const shownMinutes = computed(() => shownItems.value.reduce((sum, item) =>
  sum + minutes(item.start, item.end), 0))

const selectedCount = computed(() => {
  if (!plan.value) return 0
  return plan.value.items.filter((item) => !excludedIds.value.has(item.id)).length
})

const hasSplit = computed(() => {
  if (!plan.value?.items?.length) return false
  const counts = new Map()
  for (const item of shownItems.value) {
    const key = item.task_id == null ? 'new:' + item.title : 'task:' + item.task_id
    counts.set(key, (counts.get(key) || 0) + 1)
  }
  return [...counts.values()].some((count) => count > 1)
})

function resetSelection() {
  excludedIds.value = new Set()
}

function toggleItem(id, checked) {
  const next = new Set(excludedIds.value)
  if (checked) next.delete(id)
  else next.add(id)
  excludedIds.value = next
}

const feedbackVisible = ref(false)
const feedbackTags = ref([])
const feedbackForm = reactive({ rating: 3, comment: '' })

const changedKeys = computed(() => {
  const keys = new Set()
  if (!plan.value?.diff) return keys
  for (const item of [...plan.value.diff.added, ...plan.value.diff.moved]) {
    keys.add(item.start + item.title)
  }
  return keys
})

const grouped = computed(() => {
  if (!plan.value) return []
  const map = new Map()
  for (const item of shownItems.value) {
    const date = item.start.slice(0, 10)
    if (!map.has(date)) map.set(date, [])
    map.get(date).push(item)
  }
  return [...map.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([date, items]) => ({
      date,
      label: dayLabel(date),
      items,
      total: items.reduce((sum, item) => sum + minutes(item.start, item.end), 0),
    }))
})

function dayLabel(date) {
  const value = new Date(`${date}T00:00:00`)
  const names = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
  return `${value.getMonth() + 1} 月 ${value.getDate()} 日 ${names[value.getDay()]}`
}

function minutes(start, end) {
  return Math.round((new Date(end) - new Date(start)) / 60000)
}

function hours(total) {
  return `${Math.floor(total / 60)} 小时 ${total % 60} 分`
}

async function run(parentPlanId = null) {
  if (running.value || applying.value) return
  if (goal.value.trim().length < 2) {
    ElMessage.warning('先说说要安排什么')
    return
  }
  const previousPlan = plan.value
  const previousActivity = slotActivity.value
  slotActivity.value = ''
  submittedGoal.value = goal.value.trim()
  controller = new AbortController()
  running.value = true
  finished.value = false
  error.value = ''
  steps.value = []
  plan.value = null
  answer.value = null

  const pending = new Map()
  try {
    await generatePlanStream(
      {
        goal: goal.value.trim(),
        horizon_days: horizonDays.value,
        parent_plan_id: parentPlanId,
      },
      (event, data) => {
        if (event === 'run_started') {
          steps.value = []
        } else if (event === 'step_started') {
          pending.set(data.seq, steps.value.length)
          steps.value.push({ agent: data.agent, summary: data.summary, status: 'running' })
        } else if (event === 'step_finished') {
          const index = pending.get(data.seq)
          if (index !== undefined && steps.value[index]) {
            steps.value[index] = {
              ...steps.value[index],
              summary: data.summary,
              status: data.status,
              latency_ms: data.latency_ms,
              tool: data.tool,
            }
          }
        } else if (event === 'done') {
          // 查询、追问或冲突提示都可返回 kind=answer，页面按回答展示
          if (data.kind === 'answer') {
            answer.value = data
          } else {
            plan.value = data
            resetSelection()
          }
          finished.value = true
        } else if (event === 'error') {
          error.value = data.message || '规划失败，请重试'
        }
      },
      controller.signal,
    )
  } catch (exc) {
    error.value = controller.signal.aborted ? '已停止接收规划，请刷新确认最新草稿' : exc.message || '生成失败'
  } finally {
    if (error.value) {
      for (const step of steps.value) {
        if (step.status === 'running') {
          step.status = 'error'
          step.summary = error.value
        }
      }
      if (previousPlan) {
        plan.value = previousPlan
        slotActivity.value = previousActivity
        error.value += '。当前显示的是上次的计划。'
      }
    }
    controller = null
    running.value = false
  }
}

async function apply() {
  if (!plan.value || applying.value || running.value) return
  const itemIds = plan.value.items
    .filter((item) => item.id && !excludedIds.value.has(item.id))
    .map((item) => item.id)
  if (plan.value.items.length && !itemIds.length) {
    ElMessage.warning('至少保留一条安排')
    return
  }
  applying.value = true
  try {
    const result = await applyPlan(plan.value.id, itemIds.length ? itemIds : null)
    ElMessage.success(isSwap.value
      ? '已替换安排，日历和提醒已同步更新'
      : result.plan.cancelled?.length
      ? '已取消选定安排，相关待发提醒已停止'
      : `已采用，创建了 ${result.reminders} 条提醒`)
    plan.value = result.plan
    resetSelection()
    refreshQueue()
  } catch {
    // 拦截器已提示
  } finally {
    applying.value = false
  }
}

async function discard() {
  if (!plan.value) return
  try {
    await ElMessageBox.confirm('放弃这份草稿？已排的时间不会写入日历。', '提示', {
      type: 'warning',
    })
  } catch {
    return
  }
  await discardPlan(plan.value.id)
  ElMessage.success('已放弃')
  plan.value = null
  steps.value = []
}

async function submitFeedback() {
  if (!plan.value) return
  const parentId = plan.value.id
  const payload = {
    rating: feedbackForm.rating,
    tags: feedbackTags.value.join('、'),
    comment: feedbackForm.comment,
  }
  const result = await sendFeedback(parentId, payload)
  feedbackVisible.value = false
  ElMessage.success(`记住了：${result.learned.join('；') || '你的反馈'}`)
  if (result.suggested_goal) {
    goal.value = result.suggested_goal
    await run(parentId)
  }
}

onMounted(async () => {
  refreshQueue()
  // 刷新页面后恢复：优先草稿；没有草稿就展示当前生效计划，仍可提意见重排
  try {
    const draft = await getDraftPlan()
    if (running.value || finished.value) return
    if (draft) {
      goal.value = draft.goal || ''
      const span = Math.round((Date.parse(draft.horizon_end) - Date.parse(draft.horizon_start)) / 86400000) + 1
      if (!draft.metrics.fixed && [1, 3, 5, 7, 14].includes(span)) horizonDays.value = span
      if (draft.needs_regeneration) {
        ElMessage.info('排程规则已更新，已保留原话和规划天数，请重新生成。')
        return
      }
      plan.value = draft
      resetSelection()
      finished.value = true
      return
    }
  } catch {
    // 忽略
  }
  try {
    const active = await getActivePlan()
    if (running.value || finished.value) return
    if (active) {
      plan.value = active
      resetSelection()
      finished.value = true
    }
  } catch {
    // 忽略
  }
})
</script>

<style scoped>
.queue-card {
  display: grid;
  gap: 8px;
  margin-top: 14px;
  padding: 12px;
  background: #f2f6ff;
  border-radius: 10px;
  color: #526481;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.queue-card strong { color: #2349a4; }

.slot-editor {
  margin: 14px 0;
  padding: 14px;
  background: var(--app-surface);
  border: 1px solid var(--app-border);
  border-radius: 10px;
  font-size: 14px;
}
.slot-row {
  display: flex;
  gap: 10px;
  margin-top: 10px;
}
.slot-row .el-input { min-width: 0; }

.page {
  display: grid;
  grid-template-columns: 320px minmax(0, 1fr) 300px;
  gap: 16px;
  align-items: start;
}

.panel {
  background: var(--app-surface);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-md);
  padding: 18px;
  box-shadow: var(--app-shadow-card);
}

.input-panel,
.trace-panel {
  position: sticky;
  top: 0;
}

.panel-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
  color: var(--app-text);
  margin-bottom: 14px;
  font-size: 15px;
}

.panel-title .el-icon {
  width: 26px;
  height: 26px;
  border-radius: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--app-primary-soft);
  color: var(--app-primary);
  font-size: 15px;
}

.row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 14px 0;
}

.label {
  font-size: 12px;
  color: var(--app-text-muted);
}

.range-hint {
  font-size: 12px;
  margin: -4px 0 14px;
  line-height: 1.6;
  color: var(--app-text-secondary);
}
.plan-range { margin-bottom: 6px; font-size: 12px; color: var(--app-primary); font-weight: 500; }

.run-btn {
  width: 100%;
  height: 40px;
  font-weight: 500;
}

.examples {
  margin-top: 18px;
  border-top: 1px dashed var(--app-border-soft);
  padding-top: 12px;
}

.example {
  font-size: 12px;
  color: var(--app-text-secondary);
  background: var(--app-surface-soft);
  border: 1px solid transparent;
  border-radius: 8px;
  padding: 9px 10px;
  margin-top: 7px;
  cursor: pointer;
  line-height: 1.55;
  transition:
    background 0.15s ease,
    border-color 0.15s ease,
    color 0.15s ease;
}

.example:hover {
  background: var(--app-primary-soft);
  border-color: var(--app-primary-border);
  color: var(--app-primary);
}

.qa-hint {
  margin-top: 12px;
  font-size: 12px;
  color: var(--app-text-muted);
}

.qa-hint .el-button {
  font-size: 12px;
}

.error {
  margin-top: 12px;
}

.answer-card {
  background: var(--app-surface-soft);
  border: 1px solid var(--app-border-soft);
  border-radius: 10px;
  padding: 14px 16px;
}

.answer-title {
  font-size: 12px;
  color: var(--app-text-muted);
  margin-bottom: 8px;
}

.answer-text {
  font-size: 13.5px;
  line-height: 1.85;
  color: var(--app-text);
  white-space: pre-wrap;
}

.summary-card {
  background: linear-gradient(135deg, var(--app-primary-soft), #f8fbff);
  border: 1px solid var(--app-primary-border);
  border-radius: 10px;
  padding: 12px 14px;
}

.summary-text {
  font-size: 13px;
  color: var(--app-text);
  line-height: 1.75;
}

.metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin-top: 8px;
  font-size: 12px;
  color: var(--app-text-secondary);
}

.metrics .danger {
  color: var(--app-danger);
}

.diff-banner {
  margin-top: 10px;
}

.warnings {
  display: flex;
  gap: 8px;
  margin-top: 12px;
  padding: 9px 11px;
  background: #fffaeb;
  border-radius: 8px;
  color: #b54708;
  font-size: 12px;
  line-height: 1.7;
}

.select-hint {
  margin-top: 10px;
  padding: 7px 10px;
  border-radius: 7px;
  background: var(--app-primary-soft);
  color: var(--app-primary);
  font-size: 12px;
}

.items {
  margin-top: 14px;
}

.day-group {
  margin-bottom: 14px;
}

.day-head {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: var(--app-text-secondary);
  padding: 6px 0;
  border-bottom: 1px solid var(--app-border-soft);
}

.day-total {
  color: var(--app-text-muted);
}

.item {
  display: flex;
  gap: 10px;
  padding: 8px;
  border-radius: 8px;
  border-left: 2px solid transparent;
  transition: background 0.15s ease;
}

.item-check {
  margin-top: 2px;
  flex: 0 0 auto;
}

.item.excluded {
  opacity: 0.45;
}

.item:hover {
  background: var(--app-surface-soft);
}

.item.changed {
  background: #f0fdf4;
  border-left-color: var(--app-success);
}

.item-time {
  width: 46px;
  font-size: 11px;
  color: var(--app-text-muted);
  text-align: right;
  font-variant-numeric: tabular-nums;
  line-height: 1.5;
}

.item-body {
  flex: 1;
  min-width: 0;
}

.item-title {
  font-size: 13px;
  font-weight: 500;
  color: var(--app-text);
  display: flex;
  align-items: center;
  gap: 6px;
}

.item-reason {
  font-size: 11px;
  color: var(--app-text-muted);
  margin-top: 2px;
  line-height: 1.6;
}

.unplaced,
.citations {
  margin-top: 12px;
  padding: 9px 11px;
  background: var(--app-surface-soft);
  border-radius: 8px;
  font-size: 12px;
  color: var(--app-text-secondary);
  line-height: 1.8;
}

.unplaced-title,
.citations-title {
  color: var(--app-text-muted);
  margin-bottom: 2px;
}

.actions {
  display: flex;
  gap: 10px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--app-border-soft);
}

@media (max-width: 1280px) {
  .page {
    grid-template-columns: 1fr;
  }

  .input-panel,
  .trace-panel {
    position: static;
  }
}
</style>
