<template>
  <div ref="page" class="task-page">
    <header class="toolbar">
      <div class="heading">
        <h2>我的事项</h2>
        <span class="progress" v-if="taskCount">
          <span class="track"><span :style="{ width: doneCount / taskCount * 100 + '%' }"></span></span>
          任务已完成 {{ doneCount }} / {{ taskCount }}
        </span>
      </div>
      <el-input v-model="keyword" class="search" placeholder="搜索事项或校区" clearable :prefix-icon="Search" />
      <el-select v-model="sort" class="sort" aria-label="事项排序">
        <el-option label="最新创建" value="new" />
        <el-option label="按时间先后" value="deadline" />
        <el-option label="优先级高" value="priority" />
      </el-select>
      <el-button type="primary" :icon="Plus" @click="openDialog()">新建任务</el-button>
    </header>

    <div class="filters" role="group" aria-label="事项类型">
      <button v-for="item in TYPES" :key="item.value"
        :aria-pressed="typeFilter === item.value" @click="selectType(item.value)">
        {{ item.label }} <span>{{ typeCounts[item.value] }}</span>
      </button>
      <el-select v-model="statusFilter" aria-label="筛选状态" class="status-filter" placeholder="全部状态">
        <el-option v-for="item in statusOptions" :key="item.value" :value="item.value"
          :label="item.label + ' (' + counts[item.value] + ')'" />
      </el-select>
    </div>

    <div v-if="queued.length" class="queue">
      <span>已选 {{ queued.length }} 项加入下次排程</span>
      <el-button link type="primary" @click="rescheduler.open(queued)">智能重排</el-button>
    </div>
    <RescheduleDialog ref="rescheduler" @applied="load" />
    <el-alert v-if="loadError" type="warning" :closable="false" show-icon>
      <template #title>{{ loadError }} <el-button link type="primary" @click="load">重试</el-button></template>
    </el-alert>
    <div v-loading="loading" class="list">
      <div class="grid labels" aria-hidden="true">
        <span>事项名称</span><span>优先级 / 类型</span><span>时长</span>
        <span>截止 / 安排时间</span><span>状态</span><span>操作</span>
      </div>
      <article v-for="row in visibleItems" :key="row.key" class="grid task"
        :class="{ latest: row.key === latestKey, closed: row.kind === 'task' && isClosed(row) }">
        <div class="identity">
          <span v-if="row.kind !== 'task'" class="event-icon" :class="row.kind" aria-hidden="true">
            <el-icon><Van v-if="row.kind === 'travel'" /><Calendar v-else /></el-icon>
          </span>
          <button v-else class="check" :class="{ checked: row.status === 'done' }"
            :disabled="pending.has(row.id) || row.status === 'cancelled'"
            :aria-label="(row.status === 'done' ? '重新打开' : '完成') + row.title"
            :title="row.status === 'done' ? '重新打开' : '标为已完成'"
            @click="changeStatus(row, row.status === 'done' ? 'todo' : 'done')">
            <el-icon v-if="row.status === 'done'"><Check /></el-icon>
          </button>
          <div class="description">
            <div class="title">
              <strong>{{ row.title }}</strong>
              <span v-if="row.queued" class="badge">待重排</span>
              <span v-if="row.key === latestKey" class="badge">最新</span>
              <el-tag v-for="tag in row.tags" :key="tag" size="small" effect="plain">{{ tag }}</el-tag>
            </div>
            <div class="meta">
              <span v-if="row.kind === 'task'">创建于 {{ formatTime(row.created_at) }}</span>
              <span v-if="row.campus">{{ row.campus }}</span>
              <span v-if="row.location">{{ row.location }}</span>
              <span v-for="other in row.related" :key="other.id" class="linked">
                <router-link :to="calendarLink(other)" :title="'查看日历中的' + other.title">
                  {{ row.kind === 'travel' ? '关联日程' : '出行' }} · {{ other.title }} {{ clock(other.start_at) }}
                </router-link>
              </span>
              <span v-if="!row.related?.length && row.note" class="note" :title="row.note">{{ row.note }}</span>
            </div>
          </div>
        </div>
        <span v-if="row.kind === 'task'" class="priority" :class="priorityType(row.priority)">
          <el-icon><Flag /></el-icon> P{{ row.priority }}
        </span>
        <span v-else class="priority" :class="row.kind">
          <el-icon><Lock /></el-icon>{{ row.kind === 'travel' ? '出行' : '固定' }}
        </span>
        <span class="duration"><el-icon><Clock /></el-icon>
          <span v-if="row.completed_min && !isClosed(row)">剩 {{ row.remaining_min }} / {{ row.estimate_min }} 分</span>
          <span v-else>{{ row.estimate_min }} 分钟</span>
        </span>
        <div v-if="row.start_at" class="deadline time-range">
          <b>{{ dateLabel(row.start_at) }}</b>
          <span>{{ clock(row.start_at) }}–{{ sameDate(row) ? '' : dateLabel(row.end_at) + ' ' }}{{ clock(row.end_at) }}</span>
          <details v-if="row.slots?.length && (row.slots.length > 1 || row.completed_min || slotMinutes(row.slots[0]) < row.remaining_min)">
            <summary>查看分段（{{ row.slots.length }}）</summary>
            <div v-for="slot in row.slots" :key="slot.id" class="slot-line">
              {{ dateLabel(slot.start) }} {{ clock(slot.start) }}–{{ clock(slot.end) }}
              <el-button v-if="!isClosed(row)" link type="primary" :disabled="pending.has(row.id)"
                @click="finishSlot(row, slot)">完成此段</el-button>
            </div>
          </details>
          <span v-if="row.deadline" :class="{ overdue: isOverdue(row) }">
            截止 {{ formatTime(row.deadline) }}{{ isOverdue(row) ? ' · 逾期' : '' }}
          </span>
        </div>
        <span v-else class="deadline" :class="{ overdue: isOverdue(row), muted: !row.deadline || isClosed(row) }">
          {{ row.deadline ? formatTime(row.deadline) : '未设置' }}
          <small v-if="isOverdue(row)">逾期</small>
        </span>
        <span v-if="row.kind !== 'task'" class="status event-status" :class="eventStatus(row)">
          {{ eventLabels[eventStatus(row)] }}
        </span>
        <el-select v-else class="status" :class="row.status" :model-value="row.status"
          :aria-label="row.title + '状态'" :disabled="pending.has(row.id)"
          @change="value => changeStatus(row, value)">
          <el-option v-for="item in STATUS_OPTIONS" :disabled="isClosed(row) && ['doing', 'planned'].includes(item.value)" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
        <div v-if="row.kind !== 'task'" class="actions">
          <router-link class="calendar-link" :to="calendarLink(row)" :aria-label="'在日历查看' + row.title">
            查看日历
          </router-link>
        </div>
        <div v-else class="actions">
          <el-button text circle :icon="EditPen" title="编辑" :aria-label="'编辑' + row.title"
            :disabled="pending.has(row.id)" @click="openDialog(row)" />
          <el-dropdown trigger="click" placement="bottom-end" :disabled="pending.has(row.id)"
            @command="action => handleAction(row, action)">
            <el-button text circle :icon="MoreFilled" title="更多操作" :aria-label="'更多操作 ' + row.title"
              :disabled="pending.has(row.id)" />
            <template #dropdown>
              <el-dropdown-menu>
                <template v-if="!isClosed(row)">
                  <el-dropdown-item command="tomorrow">延期至明天</el-dropdown-item>
                  <el-dropdown-item command="date">延期至指定日期</el-dropdown-item>
                  <el-dropdown-item command="smart">智能重排</el-dropdown-item>
                  <el-dropdown-item command="queue">{{ row.queued ? '移出下次排程' : '加入下次智能排程' }}</el-dropdown-item>
                  <el-dropdown-item command="done" divided>标为已完成</el-dropdown-item>
                  <el-dropdown-item command="cancelled">取消任务</el-dropdown-item>
                </template>
                <el-dropdown-item v-else command="todo">{{ row.status === 'cancelled' ? '恢复为待办' : '重新打开' }}</el-dropdown-item>
                <el-dropdown-item command="delete" divided :icon="Delete"><span class="danger-text">删除任务</span></el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </article>
      <el-empty v-if="!loading && !loadError && !visibleItems.length" :image-size="84"
        :description="items.length ? '没有符合条件的事项' : '还没有事项'">
        <el-button v-if="items.length" @click="resetFilters">查看全部事项</el-button>
        <el-button v-else type="primary" @click="openDialog()">新建任务</el-button>
      </el-empty>
    </div>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑任务' : '新建任务'" width="min(480px, 94vw)">
      <el-form :model="form" label-width="80px">
        <el-form-item label="标题" required>
          <el-input v-model="form.title" placeholder="例如：写需求规格说明书" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.note" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="优先级">
          <el-rate v-model="form.priority" :max="5" show-score score-template="P{value}" />
        </el-form-item>
        <el-form-item label="预计耗时">
          <el-input-number v-model="form.estimate_min" :min="5" :max="600" :step="15" />
          <span class="unit">分钟</span>
        </el-form-item>
        <el-form-item label="截止时间">
          <el-date-picker
            v-model="form.deadline"
            type="datetime"
            value-format="YYYY-MM-DDTHH:mm:ss"
            placeholder="可以不填"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="校区">
          <el-select v-model="form.campus" clearable placeholder="选填" style="width: 100%">
            <el-option v-for="item in campuses" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { Calendar, Check, Clock, Delete, EditPen, Flag, Lock, MoreFilled, Plus, Search, Van } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'

import { useRoute, useRouter } from 'vue-router'
import RescheduleDialog from '@/components/RescheduleDialog.vue'
import { completeTaskSlot, createTask, deleteTask, fetchMeta, getActivePlan, listEvents, listTasks, updateTask } from '@/api'

const STATUS_OPTIONS = [
  { value: 'todo', label: '待办' },
  { value: 'planned', label: '已排期' },
  { value: 'doing', label: '进行中' },
  { value: 'done', label: '已完成' },
  { value: 'cancelled', label: '已取消' },
]

const TYPES = [
  { value: '', label: '全部事项' },
  { value: 'task', label: '普通任务' },
  { value: 'fixed', label: '固定日程' },
  { value: 'travel', label: '出行安排' },
]
const eventLabels = { upcoming: '待开始', doing: '进行中', ended: '已结束' }
const statusOptions = computed(() => {
  const options = [{ value: 'all', label: '全部状态' }]
  if (!typeFilter.value || typeFilter.value === 'task') {
    options.push(...STATUS_OPTIONS, { value: 'overdue', label: '已逾期' })
  }
  if (typeFilter.value !== 'task') {
    for (const [value, label] of Object.entries(eventLabels)) {
      if (!options.some(option => option.value === value)) options.push({ value, label })
    }
  }
  return options
})

const events = ref([])
const typeFilter = ref('')
const loadError = ref('')
const tasks = ref([])
const loading = ref(false)
const saving = ref(false)
const statusFilter = ref('all')
const keyword = ref('')
const campuses = ref(['将军路校区', '明故宫校区', '其他'])

const dialogVisible = ref(false)
const editingId = ref(null)
const form = reactive({
  title: '',
  note: '',
  priority: 3,
  estimate_min: 60,
  deadline: null,
  campus: '',
})

const route = useRoute()
const router = useRouter()
const rescheduler = ref(null)
const queued = computed(() => tasks.value.filter(row => row.queued && !isClosed(row)))
const taskCount = computed(() => tasks.value.filter(row => row.status !== 'cancelled').length)
const page = ref(null)
const sort = ref('new')
const pending = reactive(new Set())
const now = ref(Date.now())
const timer = setInterval(() => { now.value = Date.now() }, 30000)
onUnmounted(() => clearInterval(timer))

const doneCount = computed(() => tasks.value.filter(row => row.status === 'done').length)
// 两张表的主键可能相同。保留任务对象本身，避免乐观更新时改到副本。
const items = computed(() => [...tasks.value, ...events.value])
const matches = computed(() => {
  const text = keyword.value.trim().toLowerCase()
  return items.value.filter(row => [row.title, row.campus, row.location]
    .some(value => value?.toLowerCase().includes(text)))
})
const typeCounts = computed(() => Object.fromEntries(TYPES.map(({ value }) =>
  [value, matches.value.filter(row => !value || row.kind === value).length]
)))
const byType = computed(() => matches.value.filter(row => !typeFilter.value || row.kind === typeFilter.value))

function eventStatus(row) {
  if (Date.parse(row.end_at) <= now.value) return 'ended'
  return Date.parse(row.start_at) <= now.value ? 'doing' : 'upcoming'
}

function inGroup(row, group) {
  if (group === 'all') return true
  if (row.kind !== 'task') return eventStatus(row) === group
  return group === 'overdue' ? isOverdue(row) : row.status === group
}

const counts = computed(() => Object.fromEntries(statusOptions.value.map(({ value }) =>
  [value, byType.value.filter(row => inGroup(row, value)).length]
)))
const visibleItems = computed(() => {
  const rows = byType.value.filter(row => inGroup(row, statusFilter.value))
  const when = row => row.start_at || row.deadline || 'Z'
  return rows.sort((a, b) => {
    // 未完成事项始终在前，用户选择的排序只在各组内生效。
    const group = Number(isClosed(a)) - Number(isClosed(b))
    if (group) return group
    if (sort.value === 'priority') {
      const priority = (b.priority || 0) - (a.priority || 0)
      if (priority) return priority
    } else if (sort.value === 'deadline') {
      const time = when(a).localeCompare(when(b))
      if (time) return time
    }
    return (b.created_at || '').localeCompare(a.created_at || '') || b.id - a.id
  })
})
const latestKey = computed(() => {
  const first = visibleItems.value[0]
  return sort.value === 'new' && first && !isClosed(first) ? first.key : null
})

function selectType(value) {
  typeFilter.value = value
  statusFilter.value = 'all'
}

function resetFilters() {
  keyword.value = ''
  selectType('')
  sort.value = 'new'
}

function calendarLink(row) {
  return { name: 'week', query: { date: row.start_at.slice(0, 10), event: row.id } }
}

function dateLabel(iso) {
  const date = new Date(iso)
  const year = date.getFullYear() === new Date(now.value).getFullYear() ? '' : date.getFullYear() + '/'
  return year + (date.getMonth() + 1) + '/' + date.getDate() + ' 周' + '日一二三四五六'[date.getDay()]
}

const clock = iso => iso.slice(11, 16)
const sameDate = row => row.start_at.slice(0, 10) === row.end_at.slice(0, 10)

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [taskResult, eventResult, planResult] = await Promise.allSettled([
      listTasks(), listEvents(), getActivePlan(),
    ])
    const failed = []
    if (taskResult.status === 'fulfilled') {
      // 同一任务可能拆为多段，仍只展示一行。只按当前生效计划的 task_id 关联。
      const byTask = new Map()
      if (planResult.status === 'rejected') failed.push('排期')
      for (const slot of planResult.value?.items || []) {
        if (slot.task_id == null) continue
        if (!byTask.has(slot.task_id)) byTask.set(slot.task_id, [])
        byTask.get(slot.task_id).push(slot)
      }
      tasks.value = taskResult.value.map(task => {
        const slots = byTask.get(task.id) || []
        return {
          ...task, kind: 'task', key: 'task-' + task.id, slots,
          start_at: slots[0]?.start, end_at: slots[0]?.end,
        }
      })
    } else {
      failed.push('任务')
    }
    if (eventResult.status === 'fulfilled') {
      const byId = new Map(eventResult.value.map(event => [event.id, event]))
      events.value = eventResult.value.map(event => ({
        ...event,
        key: 'event-' + event.id,
        kind: event.type === 'travel' ? 'travel' : 'fixed',
        estimate_min: Math.round((Date.parse(event.end_at) - Date.parse(event.start_at)) / 60000),
        related: (event.related_event_ids || []).map(id => byId.get(id)).filter(Boolean),
      }))
    } else {
      failed.push('日程')
    }
    if (failed.length) loadError.value = failed.join('和') + '加载失败，部分事项可能未更新。'
  } finally {
    loading.value = false
  }
}

function openDialog(row = null) {
  editingId.value = row?.id ?? null
  form.title = row?.title ?? ''
  form.note = row?.note ?? ''
  form.priority = row?.priority ?? 3
  form.estimate_min = row?.estimate_min ?? 60
  form.deadline = row?.deadline ?? null
  form.campus = row?.campus ?? ''
  dialogVisible.value = true
}

async function submit() {
  if (!form.title.trim()) {
    ElMessage.warning('请填标题')
    return
  }
  saving.value = true
  try {
    const payload = {
      title: form.title.trim(),
      note: form.note,
      priority: form.priority,
      estimate_min: form.estimate_min,
      deadline: form.deadline || null,
      campus: form.campus,
    }
    if (editingId.value) {
      await updateTask(editingId.value, payload)
    } else {
      await createTask(payload)
      resetFilters()
    }
    ElMessage.success('已保存')
    dialogVisible.value = false
    await load()
    if (!editingId.value) {
      await nextTick()
      page.value?.scrollIntoView({ block: 'start' })
    }
  } catch {
    // 拦截器已提示
  } finally {
    saving.value = false
  }
}

function slotMinutes(slot) {
  return (Date.parse(slot.end) - Date.parse(slot.start)) / 60000
}

async function finishSlot(row, slot) {
  if (pending.has(row.id)) return
  try {
    await ElMessageBox.confirm(`确认完成「${row.title}」的这 ${slotMinutes(slot)} 分钟？剩余时长会相应减少。`, '完成此段')
  } catch { return }
  pending.add(row.id)
  try {
    await completeTaskSlot(row.id, slot.id)
    await load()
    ElMessage.success('已更新任务进度')
  } catch {
    await load()
  } finally {
    pending.delete(row.id)
  }
}

async function handleAction(row, action) {
  if (pending.has(row.id)) return
  if (action === 'delete') return remove(row)
  if (['smart', 'tomorrow', 'date'].includes(action)) return rescheduler.value.open([row], action)
  if (action !== 'queue') return changeStatus(row, action)
  pending.add(row.id)
  try {
    const updated = await updateTask(row.id, { queued: !row.queued })
    row.queued = updated.queued
    ElMessage.success(updated.queued ? '已加入下次智能排程，原安排暂时保留' : '已移出下次排程')
  } catch {
    // 接口已提示
  } finally {
    pending.delete(row.id)
  }
}

async function changeStatus(row, status) {
  if (pending.has(row.id)) return
  if (status === 'cancelled' || (status === 'done' && row.slots?.length > 1)) {
    try {
      const action = status === 'done' ? '完成整项任务' : '取消任务'
      await ElMessageBox.confirm(`${action}「${row.title}」后，将移除相关排期并停止未发送的提醒。`, action)
    } catch { return }
  }
  pending.add(row.id)
  const before = row.status
  row.status = status // 先让界面立刻响应
  try {
    await updateTask(row.id, { status })
    if (['done', 'cancelled'].includes(before) || isClosed(row)) await load()
    if (status === 'todo' && ['done', 'cancelled'].includes(before)) ElMessage.success('已恢复为待办，重新排程后才会占用日历')
  } catch {
    row.status = before // 失败回滚
  } finally {
    pending.delete(row.id)
  }
}

async function remove(row) {
  try {
    await ElMessageBox.confirm(`删除任务「${row.title}」？`, '提示', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  await deleteTask(row.id)
  ElMessage.success('已删除')
  await load()
}

function priorityType(priority) {
  if (priority >= 5) return 'danger'
  if (priority === 4) return 'warning'
  if (priority === 3) return 'primary'
  return 'info'
}

function isClosed(row) {
  if (row.kind !== 'task') return eventStatus(row) === 'ended'
  return row.status === 'done' || row.status === 'cancelled'
}

function isOverdue(row) {
  return row.deadline && !isClosed(row) && Date.parse(row.deadline) < now.value
}

function formatTime(iso) {
  const date = new Date(iso)
  const pad = (value) => String(value).padStart(2, '0')
  return `${date.getMonth() + 1}/${date.getDate()} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

onMounted(async () => {
  await load()
  if (route.query.edit) {
    const target = tasks.value.find(t => t.id === Number(route.query.edit))
    if (target) openDialog(target)
    router.replace({ path: route.path })
  }
  try {
    const meta = await fetchMeta()
    if (meta.campuses?.length) campuses.value = meta.campuses
  } catch {
    // 用默认值
  }
})
</script>

<style scoped>
.task-page {
  container-type: inline-size;
  scroll-margin-top: 20px;
  background: white;
  border: 1px solid var(--app-border);
  border-radius: 14px;
  box-shadow: var(--app-shadow-card);
  font-size: 14px;
  font-variant-numeric: tabular-nums;
}
.toolbar, .heading, .progress, .filters, .identity, .title, .meta, .actions, .duration, .priority {
  display: flex;
  align-items: center;
}
.toolbar { padding: 22px 22px 12px; gap: 12px; flex-wrap: wrap; }
.heading { gap: 18px; margin-right: auto; flex-wrap: wrap; }
h2 { margin: 0; font-size: 20px; letter-spacing: .02em; }
.progress { font-size: 13px; gap: 10px; color: var(--app-text-secondary); }
.track { width: 84px; height: 6px; background: #e9eef6; border-radius: 6px; }
.track span { display: block; height: 100%; background: #2563eb; border-radius: inherit; transition: width .2s; }
.toolbar .search { width: 212px; }
.toolbar .sort { width: 132px; }
.toolbar :deep(.el-input__wrapper), .toolbar :deep(.el-select__wrapper), .toolbar .el-button { min-height: 36px; }
.filters { padding: 0 22px; gap: 24px; overflow-x: auto; border-bottom: 1px solid var(--app-border); }
.filters button, .check {
  border: 0;
  color: var(--app-text-secondary);
  background: transparent;
  font: inherit;
  cursor: pointer;
}
.filters button { padding: 12px 0; white-space: nowrap; border-bottom: 3px solid transparent; }
.filters button:hover, .filters button[aria-pressed=true] { color: var(--app-primary); }
.filters button[aria-pressed=true] { border-color: currentColor; font-weight: 600; }
.filters span { margin-left: 3px; background: #f1f4f8; padding: 2px 7px; font-size: 12px; border-radius: 8px; }
.filters [aria-pressed=true] span { background: var(--app-primary-soft); }
.deadline small { color: #b42318; background: #fff0ef; }
.filters .status-filter { width: 145px; margin-left: auto; }
.event-icon { display: grid; place-items: center; flex: 0 0 20px; height: 24px; font-size: 19px; }
.fixed { color: #7044b2; }
.travel { color: #06756d; }
.priority.fixed { background: #f1ebff; }
.priority.travel { background: #e0f6f2; }
.linked a, .calendar-link { text-decoration: none; color: #2457bb; }
.linked a:hover, .calendar-link:hover { text-decoration: underline; }
.linked { overflow: hidden; text-overflow: ellipsis; }
.calendar-link { font-size: 13px; }
.time-range { display: flex; flex-direction: column; gap: 3px; }
.time-range summary { cursor: pointer; color: #2457bb; }
.time-range b { color: #243753; font-weight: 600; }
.status.event-status { font-size: 13px; display: flex; align-items: center; gap: 7px; color: var(--ink); }
.event-status::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.event-status.upcoming { --ink: #1d54bf; }
.event-status.ended { --ink: #69788e; }
.list { min-height: 112px; }
.grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 10% 12% 18% 14% 72px;
  align-items: center;
  padding: 0 22px;
  column-gap: 6px;
}
.labels { height: 42px; background: #f8fafc; font-size: 13px; font-weight: 500; color: #59667c; }
.labels :first-child { padding-left: 32px; }
.labels :last-child { text-align: center; }
.task { min-height: 76px; padding-block: 14px; border-top: 1px solid #eef1f6; color: #475569; }
.task:last-child { border-radius: 0 0 14px 14px; }
.task:hover { background: #f8faff; }
.latest { box-shadow: inset 3px 0 var(--app-primary); background: linear-gradient(90deg,#eff5ff, #f8fbff); }
.identity { gap: 12px; min-width: 0; }
.check {
  display: grid;
  place-items: center;
  padding: 0;
  flex: 0 0 20px;
  height: 20px;
  border: 1.6px solid #bac6d8;
  border-radius: 50%;
}
.check:disabled { cursor: default; opacity: .5; }
.check:enabled:hover { border-color: var(--app-primary); }
.checked { color: white; border-color: #16a06e; background: #16a06e; }
.description { min-width: 0; }
.title { gap: 6px; flex-wrap: wrap; }
strong { font-size: 15px; color: #18273e; font-weight: 600; overflow-wrap: anywhere; }
.closed strong { color: #77849a; text-decoration: line-through; font-weight: 400; }
.badge, .deadline small { padding: 2px 6px; font-size: 12px; border-radius: 5px; }
.badge { background: #dceaff; color: #1d4ed8; }
.meta { margin-top: 5px; font-size: 12px; color: #69788e; white-space: nowrap; overflow: hidden; }
.meta span + span::before { content: '·'; margin: 0 7px; }
.note { overflow: hidden; text-overflow: ellipsis; }
.priority { justify-self: start; padding: 4px 8px; font-size: 12px; font-weight: 600; border-radius: 6px; gap: 5px; }
.priority.primary { color: #2457bb; background: #e7efff; }
.priority.danger { color: #b42318; background: #fee9e7; }
.priority.warning { color: #a45109; background: #fff1d6; }
.priority.info, .closed .priority { color: #607087; background: #edf1f6; }
.duration { gap: 6px; }
.duration .el-icon { color: #8290a7; }
.deadline { font-size: 13px; }
.muted { color: #748299; }
.overdue { color: #bf372b; font-weight: 500; }
.status { width: 106px; --ink: #54627a; --tint: #f0f3f8; }
.status.planned { --ink: #1d54bf; --tint: #e6efff; }
.status.doing { --ink: #7241ba; --tint: #f2ebff; }
.status.done { --ink: #06724f; --tint: #e2f7ee; }
.status :deep(.el-select__wrapper) { box-shadow: none; background: var(--tint); font-size: 13px; }
.status :deep(.el-select__wrapper:hover), .status :deep(.is-focused) { box-shadow: inset 0 0 0 1px var(--ink); }
.status :deep(.el-select__selected-item), .status :deep(.el-select__caret) { color: var(--ink); }
.actions { justify-content: center; gap: 4px; }
.actions .el-button { margin: 0; color: #66758c; font-size: 16px; }
.actions .el-button:hover { color: var(--app-primary); background: #e7efff; }
.danger-text { color: #bf372b; }
.queue { display: flex; align-items: center; gap: 14px; background: #eef5ff; color: #264e94; font-size: 13px; padding: 10px 22px; }
.slot-line { margin: 6px 0; line-height: 1.6; }
.unit { margin-left: 8px; color: var(--app-text-secondary); }
@container (max-width: 890px) {
  .heading { flex: 1 0 100%; }
  .toolbar .search { flex: 1; min-width: 130px; }
  .labels { display: none; }
  .task { grid-template-columns: auto auto 1fr auto auto; row-gap: 12px; column-gap: 16px; }
  .identity { grid-column: 1 / -1; }
  .filters { flex-wrap: wrap; gap: 0 12px; }
  .filters button { padding-block: 9px; font-size: 13px; }
}
@container (max-width: 610px) {
  .toolbar, .filters, .task { padding-inline: 14px; }
  .task { grid-template-columns: auto 1fr auto; column-gap: 8px; font-size: 12px; }
  .deadline { grid-column: 1 / 3; grid-row: 3; }
  .actions { grid-column: 3; justify-content: end; }
  .toolbar .search { flex-basis: 100%; }
  .toolbar .sort { flex: 1; }
  .heading { gap: 8px; }
  .filters { gap: 0 10px; padding-bottom: 8px; }
  .filters .status-filter { margin: 5px 0 0; width: 100%; }
  .linked { white-space: normal; overflow-wrap: anywhere; }
  .time-range { flex-direction: row; gap: 8px; flex-wrap: wrap; }
  .filters span { margin-left: 0; padding-inline: 5px; }
  .track { display: none; }
  .meta { flex-wrap: wrap; white-space: normal; }
  .note { overflow-wrap: anywhere; }
}
</style>
