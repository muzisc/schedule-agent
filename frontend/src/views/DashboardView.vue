<template>
  <div v-loading="loading" class="page">
    <div class="page-head">
      <div class="page-date">{{ dateText }}</div>
      <el-button type="primary" :icon="MagicStick" @click="$router.push('/planning')">
        让助手排计划
      </el-button>
    </div>

    <!-- 顶部四个指标 -->
    <el-row :gutter="14" class="stats">
      <el-col :span="6" v-for="card in statCards" :key="card.label">
        <div
          class="stat-card"
          :class="`tone-${card.tone}`"
          role="button"
          tabindex="0"
          @click="$router.push(card.to)"
          @keydown.enter="$router.push(card.to)"
        >
          <div class="stat-top">
            <span class="stat-label">{{ card.label }}</span>
            <span class="stat-icon">
              <el-icon :size="16"><component :is="card.icon" /></el-icon>
            </span>
          </div>
          <div class="stat-value">{{ card.value }}</div>
          <div class="stat-hint">{{ card.hint }}</div>
        </div>
      </el-col>
    </el-row>

    <section v-if="unfinished.length && !dismissed" class="panel recovery">
      <div class="recovery-head">
        <div>
          <strong>还有 {{ unfinished.length }} 项往日任务未完成</strong>
          <div class="recovery-note">预计剩余 {{ duration(remaining) }}。勾选后可预览新时段，原截止时间不变。</div>
        </div>
        <el-button text @click="dismissed = true">暂不处理</el-button>
      </div>
      <div class="recovery-list">
        <div v-for="task in unfinished" :key="task.id" class="recovery-item">
          <el-checkbox v-model="selected" :value="task.id" :disabled="task.expired">{{ task.title }}</el-checkbox>
          <span>{{ duration(task.remaining_min) }}</span>
          <el-button v-if="task.expired" link type="danger" @click="$router.push({ path: '/tasks', query: { edit: task.id } })">
            已逾期 · 修改截止时间
          </el-button>
          <span v-else>{{ task.deadline ? '截止 ' + shortDeadline(task.deadline) : '无截止时间' }}</span>
        </div>
      </div>
      <div class="recovery-actions">
        <span>已选 {{ picked.length }} 项 · {{ duration(pickedMinutes) }}</span>
        <el-button :disabled="!picked.length" @click="rescheduler.open(picked, 'tomorrow')">延期至明天</el-button>
        <el-button type="primary" :disabled="!picked.length" :icon="MagicStick" @click="rescheduler.open(picked)">智能重排</el-button>
      </div>
    </section>
    <RescheduleDialog ref="rescheduler" @applied="load" />

    <el-row :gutter="14" class="row">
      <!-- 今日时间轴 -->
      <el-col :span="16">
        <div class="panel">
          <div class="panel-head">
            <span>今天的安排</span>
            <span class="panel-sub">{{ timeline.length }} 段</span>
          </div>
          <div v-if="timeline.length === 0" class="empty">今天没有课和日程，适合安排点自己的事</div>
          <div v-for="item in timeline" :key="item.key" class="tl-item">
            <div class="tl-time">{{ item.start }}<span class="tl-end">{{ item.end }}</span></div>
            <div class="tl-bar" :style="{ background: item.color }"></div>
            <div class="tl-body">
              <div class="tl-title">{{ item.title }}</div>
              <div class="tl-sub">{{ item.sub }}</div>
            </div>
            <el-tag size="small" effect="plain">{{ item.type }}</el-tag>
          </div>
        </div>

        <!-- 本周负荷 -->
        <div class="panel">
          <div class="panel-head">
            <span>本周上课负荷</span>
            <span class="panel-sub">单位：分钟 / 天</span>
          </div>
          <div class="load-chart">
            <div v-for="day in data.week_load" :key="day.date" class="load-col">
              <div class="load-bar-wrap">
                <div class="load-bar" :style="{ height: barHeight(day.course_min) }"></div>
              </div>
              <div class="load-value">{{ day.course_min }}</div>
              <div class="load-label">{{ day.weekday }}</div>
            </div>
          </div>
        </div>
      </el-col>

      <!-- 计划 + 校车 + 待办 -->
      <el-col :span="8">
        <div class="panel">
          <div class="panel-head">
            <span>今天的计划</span>
            <span class="panel-sub">{{ planInfo ? `v${planInfo.version}` : '' }}</span>
          </div>
          <div v-if="!todayPlan.length" class="empty">
            今天还没有安排
            <el-button link type="primary" @click="$router.push('/planning')">让助手排一下</el-button>
          </div>
          <div v-for="item in todayPlan" :key="item.id" class="plan-line">
            <span class="plan-time">{{ item.start.slice(11, 16) }}</span>
            <span class="plan-title">{{ item.title }}</span>
            <el-tag v-if="item.campus" size="small" effect="plain">{{ item.campus }}</el-tag>
          </div>
        </div>

        <div class="panel">
          <div class="panel-head"><span>下一班校车</span></div>
          <template v-if="data.next_bus">
            <div class="bus-main">
              <span class="bus-day">{{ data.next_bus.day }}</span>
              {{ data.next_bus.depart_at }}<span class="bus-arrow">→</span>{{ data.next_bus.arrive_at }}
            </div>
            <div class="bus-route">{{ data.next_bus.from_campus }} → {{ data.next_bus.to_campus }}</div>
            <div class="bus-meta">路上约 {{ data.next_bus.duration_min }} 分钟 · {{ data.next_bus.route }}</div>
          </template>
          <div v-else class="empty">今天没有更多班次了</div>
        </div>

        <div class="panel">
          <div class="panel-head"><span>近期待办</span></div>
          <div v-if="data.todo_tasks.length === 0" class="empty">没有待办，轻松一下</div>
          <div v-for="task in data.todo_tasks" :key="task.id" class="task-line">
            <el-tag :type="priorityType(task.priority)" size="small" effect="dark" round>
              P{{ task.priority }}
            </el-tag>
            <span class="task-title">{{ task.title }}</span>
            <span class="task-ddl">{{ shortDeadline(task.deadline) }}</span>
          </div>
        </div>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { CircleCheck, List, MagicStick, Notebook, Warning } from '@element-plus/icons-vue'
import { computed, markRaw, onMounted, ref } from 'vue'

import RescheduleDialog from '@/components/RescheduleDialog.vue'
import { fetchDashboard, getActivePlan } from '@/api'

const loading = ref(false)
const planInfo = ref(null)
const planItems = ref([])
const data = ref({
  today: '',
  courses: [],
  events: [],
  todo_tasks: [],
  stats: { total: 0, done: 0, overdue: 0, pending: 0 },
  next_bus: null,
  week_load: [],
})

const dismissed = ref(false)
const selected = ref([])
const rescheduler = ref(null)
const unfinished = computed(() => data.value.unfinished || [])
const picked = computed(() => unfinished.value.filter(row => selected.value.includes(row.id)))
const sumMinutes = rows => rows.reduce((sum, row) => sum + row.remaining_min, 0)
const remaining = computed(() => sumMinutes(unfinished.value))
const pickedMinutes = computed(() => sumMinutes(picked.value))

function duration(minutes) {
  const hours = Math.floor(minutes / 60)
  const extra = minutes % 60
  return [hours && hours + ' 小时', extra && extra + ' 分钟'].filter(Boolean).join(' ') || '0 分钟'
}

const dateText = computed(() => {
  if (!data.value.today) return '今天'
  const date = new Date(`${data.value.today}T00:00:00`)
  const names = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']
  return `今天 · ${date.getMonth() + 1} 月 ${date.getDate()} 日 ${names[date.getDay()]}`
})

const statCards = computed(() => [
  {
    label: '待办',
    value: data.value.stats.pending,
    hint: '还没到期的任务',
    tone: 'blue',
    icon: markRaw(List),
    to: '/tasks',
  },
  {
    label: '已完成',
    value: data.value.stats.done,
    hint: '累计完成',
    tone: 'green',
    icon: markRaw(CircleCheck),
    to: '/tasks',
  },
  {
    label: '已逾期',
    value: data.value.stats.overdue,
    hint: '截止时间已过',
    tone: 'red',
    icon: markRaw(Warning),
    to: '/tasks',
  },
  {
    label: '今日课程',
    value: data.value.courses.length,
    hint: '门',
    tone: 'amber',
    icon: markRaw(Notebook),
    to: '/week',
  },
])

// 把课程和固定日程合并成一条时间轴
const timeline = computed(() => {
  const items = []

  for (const course of data.value.courses) {
    items.push({
      key: `c-${course.id}`,
      start: course.start_time,
      end: course.end_time,
      startMin: toMinutes(course.start_time),
      title: course.name,
      sub: `${course.location || '未填地点'} · ${course.campus || ''}`,
      color: course.color || '#409eff',
      type: '课程',
    })
  }

  for (const event of data.value.events) {
    items.push({
      key: `e-${event.id}`,
      start: clock(event.start_at),
      end: clock(event.end_at),
      startMin: toMinutes(clock(event.start_at)),
      title: event.title,
      sub: event.campus || '日程',
      color: '#909399',
      type: '日程',
    })
  }

  return items.sort((a, b) => a.startMin - b.startMin)
})

function toMinutes(hhmm) {
  const [h, m] = hhmm.split(':').map(Number)
  return h * 60 + m
}

function clock(iso) {
  const date = new Date(iso)
  return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`
}

function priorityType(priority) {
  if (priority >= 5) return 'danger'
  if (priority === 4) return 'warning'
  if (priority === 3) return 'primary'
  return 'info'
}

function shortDeadline(iso) {
  if (!iso) return '无截止'
  const date = new Date(iso)
  return `${date.getMonth() + 1}/${date.getDate()} ${clock(iso)}`
}

function barHeight(minutes) {
  if (!minutes) return '4px'
  const max = Math.max(...data.value.week_load.map((d) => d.course_min), 1)
  return `${Math.max(4, (minutes / max) * 90)}px`
}

// 今天计划里的安排（来自当前生效的周计划）
const todayPlan = computed(() => {
  const today = data.value.today
  return planItems.value.filter((item) => item.start.slice(0, 10) === today)
})

async function load() {
  loading.value = true
  try {
    data.value = await fetchDashboard()
    selected.value = unfinished.value.filter(row => !row.expired).map(row => row.id)
    const active = await getActivePlan()
    if (active) {
      planInfo.value = active
      planItems.value = active.items
    } else {
      planInfo.value = null
      planItems.value = []
    }
  } catch {
    // 拦截器已提示
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.recovery { border-left: 3px solid #3265ec; }
.recovery-head, .recovery-item, .recovery-actions { display: flex; align-items: center; gap: 12px; }
.recovery-head { justify-content: space-between; }
.recovery-head strong { color: var(--app-text); font-size: 16px; }
.recovery-note, .recovery-item, .recovery-actions { color: #64748b; font-size: 13px; }
.recovery-note { margin-top: 6px; line-height: 1.6; }
.recovery-list { max-height: 186px; overflow: auto; margin: 12px 0; }
.recovery-item { border-top: 1px solid #eef2f8; padding: 6px 2px; }
.recovery-item .el-checkbox { flex: 1; margin: 0; min-width: 0; height: auto; padding: 7px 0; }
.recovery-item :deep(.el-checkbox__label) { white-space: normal; overflow-wrap: anywhere; }
.recovery-item > :last-child { width: 150px; text-align: right; justify-content: end; }
.recovery-actions { flex-wrap: wrap; }
.recovery-actions span { margin-right: auto; }
.recovery-actions .el-button { margin-left: 0; }
@media (max-width: 700px) {
  .recovery-item { flex-wrap: wrap; gap: 4px; }
  .recovery-item .el-checkbox { flex-basis: 100%; }
  .recovery-item > :last-child { margin-left: auto; }
  .recovery-actions span { flex-basis: 100%; }
}

.page {
  min-height: 200px;
}

.page-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
  gap: 16px;
}

.page-date {
  font-size: 20px;
  font-weight: 650;
  letter-spacing: -0.2px;
  color: var(--app-text);
}

.row {
  margin-top: 0;
}

.stat-card {
  background: var(--app-surface);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-md);
  padding: 16px 18px;
  box-shadow: var(--app-shadow-card);
  cursor: pointer;
  transition:
    transform 0.18s ease,
    box-shadow 0.18s ease,
    border-color 0.18s ease;
}

.stat-card:hover {
  transform: translateY(-1px);
  border-color: var(--app-primary-border);
  box-shadow: var(--app-shadow-hover);
}

.stat-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.stat-label {
  font-size: 13px;
  color: var(--app-text-secondary);
}

.stat-icon {
  width: 32px;
  height: 32px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.tone-blue .stat-icon {
  background: #eef4ff;
  color: #2563eb;
}

.tone-green .stat-icon {
  background: #ecfdf3;
  color: #067647;
}

.tone-red .stat-icon {
  background: #fef3f2;
  color: #b42318;
}

.tone-amber .stat-icon {
  background: #fffaeb;
  color: #b54708;
}

.stat-value {
  font-size: 30px;
  font-weight: 700;
  line-height: 1.2;
  margin-top: 10px;
  letter-spacing: -0.5px;
  font-variant-numeric: tabular-nums;
  color: var(--app-text);
}

.tone-blue .stat-value {
  color: #1d4ed8;
}

.tone-green .stat-value {
  color: #067647;
}

.tone-red .stat-value {
  color: #b42318;
}

.tone-amber .stat-value {
  color: #b54708;
}

.stat-hint {
  font-size: 12px;
  color: var(--app-text-muted);
  margin-top: 2px;
}

.panel {
  background: var(--app-surface);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-md);
  padding: 18px;
  margin-top: 16px;
  box-shadow: var(--app-shadow-card);
}

.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  font-weight: 600;
  font-size: 15px;
  color: var(--app-text);
  margin-bottom: 14px;
}

.panel-sub {
  font-size: 12px;
  color: var(--app-text-muted);
  font-weight: 400;
}

.empty {
  color: var(--app-text-muted);
  font-size: 13px;
  padding: 16px 0;
}

.tl-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px dashed var(--app-border-soft);
}

.tl-item:last-child {
  border-bottom: none;
}

.tl-time {
  width: 96px;
  font-size: 12px;
  color: var(--app-text-secondary);
  font-variant-numeric: tabular-nums;
}

.tl-end {
  color: var(--app-text-muted);
  margin-left: 4px;
  font-size: 12px;
}

.tl-bar {
  width: 3px;
  height: 34px;
  border-radius: 999px;
}

.tl-body {
  flex: 1;
  min-width: 0;
}

.tl-title {
  font-size: 14px;
  font-weight: 500;
  color: var(--app-text);
}

.tl-sub {
  font-size: 12px;
  color: var(--app-text-muted);
  margin-top: 2px;
}

.bus-main {
  font-size: 28px;
  font-weight: 700;
  color: var(--app-primary);
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.3px;
}

.plan-line {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 0;
  border-bottom: 1px dashed var(--app-border-soft);
}

.plan-line:last-child {
  border-bottom: none;
}

.plan-time {
  width: 44px;
  font-size: 12px;
  color: var(--app-primary);
  font-variant-numeric: tabular-nums;
}

.plan-title {
  flex: 1;
  min-width: 0;
  font-size: 13px;
  color: var(--app-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bus-day {
  font-size: 13px;
  font-weight: 500;
  color: var(--app-text-secondary);
  margin-right: 8px;
  vertical-align: middle;
}

.bus-arrow {
  font-size: 18px;
  margin: 0 8px;
  color: var(--app-text-muted);
}

.bus-route {
  color: var(--app-text-secondary);
  font-size: 13px;
  margin-top: 4px;
}

.bus-meta {
  color: var(--app-text-muted);
  font-size: 12px;
  margin-top: 2px;
}

.task-line {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 0;
  border-bottom: 1px dashed var(--app-border-soft);
}

.task-line:last-child {
  border-bottom: none;
}

.task-title {
  flex: 1;
  font-size: 13px;
  color: var(--app-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.task-ddl {
  font-size: 12px;
  color: var(--app-text-muted);
}

.load-chart {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  height: 140px;
  padding: 0 4px;
}

.load-col {
  flex: 1;
  text-align: center;
}

.load-bar-wrap {
  height: 96px;
  display: flex;
  align-items: flex-end;
  justify-content: center;
}

.load-bar {
  width: 58%;
  background: linear-gradient(180deg, #93c5fd, #2563eb);
  border-radius: 6px 6px 0 0;
  transition: height 0.3s;
}

.load-value {
  font-size: 12px;
  color: var(--app-text-secondary);
  margin-top: 4px;
}

.load-label {
  font-size: 12px;
  color: var(--app-text-muted);
}
</style>
