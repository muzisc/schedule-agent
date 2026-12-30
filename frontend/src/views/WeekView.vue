<template>
  <div class="page">
    <div class="toolbar">
      <div class="left">
        <el-button-group>
          <el-button :icon="ArrowLeft" @click="shiftWeek(-1)">上一周</el-button>
          <el-button @click="goToday">本周</el-button>
          <el-button @click="shiftWeek(1)">下一周<el-icon class="el-icon--right"><ArrowRight /></el-icon></el-button>
        </el-button-group>
        <span class="range">{{ rangeText }}</span>
        <el-tag v-if="teachingWeekText" size="small" effect="plain">{{ teachingWeekText }}</el-tag>
        <el-tag v-if="planInfo" size="small" type="success" effect="plain">
          已采用计划 v{{ planInfo.version }}（{{ planInfo.horizon_start }} ~ {{ planInfo.horizon_end }}）
        </el-tag>
      </div>
      <div class="right">
        <el-button :icon="MagicStick" type="primary" @click="$router.push('/planning')">
          让助手排计划
        </el-button>
        <el-button :icon="Plus" @click="openCreate()">新建日程</el-button>
        <el-button :icon="Refresh" circle @click="load" />
      </div>
    </div>

    <div class="legend">
      <span class="dot course-dot" title="课程按名称自动配色"></span>课程
      <span class="dot" style="background: #909399; margin-left: 14px"></span>日程
      <span class="dot" style="background: #67c23a; margin-left: 14px"></span>计划安排
        <span class="hint">点击色块查看详情；点击空白格子可新建日程</span>
    </div>

    <WeekGrid
      v-loading="loading"
      :days="days"
      :blocks-by-day="blocksByDay"
      @select-slot="onSelectSlot"
      @block-click="onBlockClick"
    />
  </div>

  <el-dialog v-model="dialogVisible" title="新建日程" width="440px">
    <el-form :model="form" label-width="72px">
      <el-form-item label="标题" required>
        <el-input v-model="form.title" placeholder="例如：课题组碰头会" />
      </el-form-item>
      <el-form-item label="日期">
        <el-date-picker v-model="form.date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item label="时间">
        <el-time-select v-model="form.start" start="06:00" end="23:30" step="00:15" style="width: 47%" />
        <span class="dash">-</span>
        <el-time-select v-model="form.end" start="06:00" end="23:45" step="00:15" style="width: 47%" />
      </el-form-item>
      <el-form-item label="校区">
        <el-select v-model="form.campus" placeholder="选填" style="width: 100%">
          <el-option v-for="item in campuses" :key="item" :label="item" :value="item" />
        </el-select>
      </el-form-item>
      <el-form-item label="备注">
        <el-input v-model="form.note" type="textarea" :rows="2" placeholder="选填" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="detailVisible" title="安排详情" width="440px">
    <div v-if="detail" class="detail">
      <div class="detail-head">
        <span class="detail-dot" :style="{ background: detail.color }"></span>
        <span class="detail-title">{{ detail.title }}</span>
        <el-tag size="small" effect="plain">{{ kindLabel(detail) }}</el-tag>
      </div>
      <div class="detail-row"><span>时间</span><b>{{ detail.timeText }}</b></div>
      <div v-if="detail.campus" class="detail-row"><span>校区</span><b>{{ detail.campus }}</b></div>
      <div v-if="detail.location" class="detail-row"><span>地点</span><b>{{ detail.location }}</b></div>
      <div v-if="detail.weeks" class="detail-row"><span>周次</span><b>{{ detail.weeks }}</b></div>
      <div v-if="detail.reason" class="detail-reason">{{ detail.reason }}</div>
      <div v-if="detail.kind === 'plan'" class="detail-tip">
        计划安排由智能规划统一生成；改时间或删任务，请回规划页提意见重排。
      </div>
      <div v-else-if="detail.kind === 'course'" class="detail-tip">
        课程来自课程表，修改请到课程表页。
      </div>
    </div>
    <template #footer>
      <el-button @click="detailVisible = false">关闭</el-button>
      <el-button v-if="detail?.kind === 'event'" type="danger" @click="removeDetailEvent">
        删除日程
      </el-button>
      <el-button v-if="detail?.kind === 'course'" @click="goCourses">去课程表</el-button>
      <el-button v-if="detail?.kind === 'plan'" type="primary" @click="goPlanning">
        去智能规划调整
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ArrowLeft, ArrowRight, MagicStick, Plus, Refresh } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { createEvent, deleteEvent, fetchMeta, fetchWeek } from '@/api'
import WeekGrid from '@/components/WeekGrid.vue'

const router = useRouter()
const route = useRoute()

const WEEKDAY_LABELS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

const weekStart = ref(startOfWeek(new Date()))
const courses = ref([])
const events = ref([])
const planItems = ref([])
const planInfo = ref(null)
const teachingWeek = ref(null)
const campuses = ref(['将军路校区', '明故宫校区', '天目湖校区', '其他'])
const loading = ref(false)

const dialogVisible = ref(false)
const saving = ref(false)
const form = reactive({ title: '', date: '', start: '', end: '', campus: '', note: '' })

const detailVisible = ref(false)
const detail = ref(null)

const days = computed(() =>
  Array.from({ length: 7 }, (_, index) => {
    const date = addDays(weekStart.value, index)
    return {
      date: dateKey(date),
      weekdayLabel: WEEKDAY_LABELS[index],
      dayLabel: `${date.getMonth() + 1}/${date.getDate()}`,
      isToday: dateKey(date) === dateKey(new Date()),
    }
  }),
)

const rangeText = computed(() => {
  const end = addDays(weekStart.value, 6)
  return `${weekStart.value.getFullYear()} 年 ${weekStart.value.getMonth() + 1} 月 ${weekStart.value.getDate()} 日 — ${end.getMonth() + 1} 月 ${end.getDate()} 日`
})

const teachingWeekText = computed(() => {
  if (!teachingWeek.value) return ''
  const start = teachingWeek.value.start
  const end = teachingWeek.value.end
  if (end < 1) return '学期未开始'
  return start === end ? `第 ${start} 周` : `第 ${start}–${end} 周`
})

/** 课程 / 日程 / 计划条目统一换算成"距当天 0 点的分钟数"，网格只管画。 */
const blocksByDay = computed(() => {
  const result = {}
  const dayStartMin = 6 * 60
  const dayEndMin = 24 * 60

  days.value.forEach((day, index) => {
    const bucket = []

    for (const course of courses.value) {
      if (course.weekday !== index) continue
      const startMin = toMinutes(course.start_time)
      const endMin = toMinutes(course.end_time)
      if (endMin <= dayStartMin || startMin >= dayEndMin) continue
      bucket.push({
        kind: 'course',
        id: course.id,
        title: course.name,
        weeks: course.weeks || '',
        campus: course.campus,
        location: course.location,
        startMin: Math.max(startMin, dayStartMin),
        endMin: Math.min(endMin, dayEndMin),
        timeText: `${hm(startMin)}-${hm(endMin)}`,
        color: course.color || '#409eff',
      })
    }

    const dayStart = new Date(`${day.date}T00:00:00`)
    const dayEnd = addDays(dayStart, 1)

    for (const item of [...events.value, ...planItems.value]) {
      const start = new Date(item.start)
      const end = new Date(item.end)
      if (start >= dayEnd || end <= dayStart) continue

      const startMin = start <= dayStart ? dayStartMin : Math.max(toMinutesOfDay(start), dayStartMin)
      const endMin = end >= dayEnd ? dayEndMin : Math.min(toMinutesOfDay(end), dayEndMin)
      if (endMin <= startMin) continue

      bucket.push({
        kind: item.kind,
        id: item.id,
        title: item.title,
        startMin,
        endMin,
        timeText: `${hm(startMin)}-${hm(endMin)}`,
        campus: item.campus,
        reason: item.reason,
        location: item.location,
        type: item.type,
        color:
          item.kind === 'plan'
            ? '#67c23a'
            : item.type === 'exam'
              ? '#f56c6c'
              : '#909399',
      })
    }

    result[day.date] = bucket.sort((a, b) => a.startMin - b.startMin)
  })

  return result
})

async function load() {
  loading.value = true
  try {
    const data = await fetchWeek(dateKey(weekStart.value))
    courses.value = data.courses
    // 打上 kind 标记，后面画格子时不用再猜这块是日程还是计划
    events.value = data.events.map((item) => ({ ...item, kind: 'event' }))
    planItems.value = data.plan_items.map((item) => ({ ...item, kind: 'plan' }))
    planInfo.value = data.plan
    teachingWeek.value = data.teaching_week || null
  } catch {
    // 拦截器已提示
  } finally {
    loading.value = false
  }
}

function onSelectSlot({ date, hour }) {
  openCreate({ date, start: `${pad(hour)}:00`, end: `${pad(Math.min(hour + 1, 23))}:45` })
}

function openCreate(preset = {}) {
  form.title = ''
  form.date = preset.date || dateKey(new Date())
  form.start = preset.start || '09:00'
  form.end = preset.end || '10:00'
  form.campus = ''
  form.note = ''
  dialogVisible.value = true
}

async function submit() {
  if (!form.title.trim()) {
    ElMessage.warning('请填标题')
    return
  }
  if (form.end <= form.start) {
    ElMessage.warning('结束时间要晚于开始时间')
    return
  }
  saving.value = true
  try {
    await createEvent({
      title: form.title.trim(),
      start_at: `${form.date}T${form.start}:00`,
      end_at: `${form.date}T${form.end}:00`,
      campus: form.campus,
      location: '',
      type: 'event',
      is_fixed: true,
      note: form.note,
    })
    ElMessage.success('已添加')
    dialogVisible.value = false
    await load()
  } catch {
    // 拦截器已提示
  } finally {
    saving.value = false
  }
}

function kindLabel(block) {
  if (block.kind === 'course') return '课程'
  if (block.kind === 'plan') return '计划安排'
  if (block.type === 'travel') return '出行'
  return block.type === 'exam' ? '考试' : '日程'
}

function onBlockClick(block) {
  detail.value = block
  detailVisible.value = true
}

async function removeDetailEvent() {
  if (!detail.value) return
  try {
    await ElMessageBox.confirm(`删除日程「${detail.value.title}」？`, '提示', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  await deleteEvent(detail.value.id)
  ElMessage.success('已删除')
  detailVisible.value = false
  await load()
}

function goCourses() {
  detailVisible.value = false
  router.push('/courses')
}

function goPlanning() {
  detailVisible.value = false
  router.push('/planning')
}

function goToday() {
  weekStart.value = startOfWeek(new Date())
  load()
}

function shiftWeek(delta) {
  weekStart.value = addDays(weekStart.value, delta * 7)
  load()
}

// ---------- 日期小工具 ----------
function startOfWeek(date) {
  const result = new Date(date)
  const offset = (result.getDay() + 6) % 7 // 周一为一周第一天
  result.setDate(result.getDate() - offset)
  result.setHours(0, 0, 0, 0)
  return result
}

function addDays(date, days) {
  const result = new Date(date)
  result.setDate(result.getDate() + days)
  return result
}

function dateKey(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function toMinutes(hhmm) {
  const [hour, minute] = hhmm.split(':').map(Number)
  return hour * 60 + minute
}

function toMinutesOfDay(date) {
  return date.getHours() * 60 + date.getMinutes()
}

function hm(minutes) {
  return `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`
}

function pad(value) {
  return String(value).padStart(2, '0')
}

onMounted(async () => {
  // 从事项列表跳转时，直接定位到该日程所在周，并打开对应的详情。
  const { date, event } = route.query
  const target = new Date(date + 'T00:00:00')
  if (typeof date === 'string' && dateKey(target) === date) weekStart.value = startOfWeek(target)
  await load()
  if (event) {
    const row = events.value.find(item => String(item.id) === event)
    if (row) {
      const start = row.start.replace('T', ' ')
      const end = row.start.slice(0, 10) === row.end.slice(0, 10) ? row.end.slice(11) : row.end.replace('T', ' ')
      onBlockClick({ ...row, timeText: start + ' – ' + end, color: row.type === 'exam' ? '#f56c6c' : '#909399' })
    } else {
      ElMessage.warning('本周未找到该日程，请刷新事项列表')
    }
    router.replace({ name: 'week' })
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
.page {
  min-height: 300px;
}

.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
  gap: 12px;
  flex-wrap: wrap;
}

.left {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.range {
  font-size: 14px;
  font-weight: 500;
  color: var(--app-text);
}

.legend {
  font-size: 12px;
  color: var(--app-text-secondary);
  margin-bottom: 12px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 14px;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 2px;
  display: inline-block;
  margin-right: 5px;
}

/* 导入的课程会按名字分配颜色，所以这里用三色小条，避免"课程=蓝色"的误解 */
.course-dot {
  width: 14px;
  border-radius: 3px;
  background: linear-gradient(
    90deg,
    #409eff 0 33%,
    #67c23a 33% 66%,
    #e6a23c 66% 100%
  );
}

.hint {
  margin-left: auto;
  color: var(--app-text-muted);
}

.dash {
  margin: 0 6px;
  color: #c0c4cc;
}

.detail-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 14px;
}

.detail-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: none;
}

.detail-title {
  flex: 1;
  min-width: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--app-text);
}

.detail-row {
  display: flex;
  gap: 12px;
  padding: 8px 0;
  border-bottom: 1px dashed var(--app-border-soft);
  font-size: 13px;
  color: var(--app-text-secondary);
}

.detail-row span {
  width: 42px;
  flex: none;
  color: var(--app-text-muted);
}

.detail-row b {
  font-weight: 500;
  color: var(--app-text);
}

.detail-reason {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--app-surface-soft);
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--app-text-secondary);
}

.detail-tip {
  margin-top: 10px;
  font-size: 12px;
  line-height: 1.65;
  color: var(--app-text-muted);
}
</style>
