<template>
  <el-dialog v-model="visible" title="重新安排任务" width="min(530px, 94vw)" append-to-body
    :before-close="close" :close-on-click-modal="false" :show-close="!busy">
    <div class="intro">只调整所选任务，保留其他安排和原截止时间。</div>
    <div v-if="!draft" class="choices">
      <div v-for="row in rows" :key="row.id" class="choice">
        <el-checkbox v-model="selected" :value="row.id" :disabled="busy">
          {{ row.title }}
        </el-checkbox>
        <span>剩余 {{ row.remaining_min }} 分钟</span>
      </div>
    </div>
    <div v-if="!draft" class="options">
      <label>从哪天开始
        <el-date-picker v-model="start" type="date" value-format="YYYY-MM-DD" :clearable="false"
          :disabled="busy" :disabled-date="past" aria-label="重排开始日期" />
      </label>
      <label>可用天数
        <el-select v-model="days" :disabled="busy" aria-label="重排天数">
          <el-option v-for="day in [1, 3, 5, 7, 14]" :key="day" :value="day"
            :label="day === 1 ? '仅当天' : day + ' 天'" />
        </el-select>
      </label>
    </div>
    <div v-if="draft">
      <div class="summary">{{ draft.items.length }} 个时段 · 共 {{ draft.metrics.total_minutes }} 分钟</div>
      <div class="schedule">
        <div v-for="item in draft.items" :key="item.id" class="slot">
          <time>{{ item.start.slice(5, 10) }}　{{ item.start.slice(11) }}–{{ item.end.slice(11) }}</time>
          <strong>{{ item.title }}</strong>
        </div>
      </div>
      <div class="hint">确认后更新日历和提醒，未确认前原安排不变。</div>
    </div>
    <el-alert v-if="error" :title="error" type="warning" :closable="false" show-icon />
    <template #footer>
      <el-button :disabled="busy" @click="close()">取消</el-button>
      <el-button v-if="draft" :disabled="busy" @click="reset">调整日期</el-button>
      <el-button v-if="draft" type="primary" :loading="busy" @click="confirm">确认重排</el-button>
      <el-button v-else type="primary" :disabled="!selected.length || !start" :loading="busy" @click="preview">预览安排</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { applyPlan, discardPlan, previewReschedule } from '@/api'

const emit = defineEmits(['applied'])
const visible = ref(false)
const rows = ref([])
const selected = ref([])
const start = ref('')
const days = ref(7)
const busy = ref(false)
const draft = ref(null)
const error = ref('')
const past = day => day.getTime() < new Date().setHours(0, 0, 0, 0)

function open(tasks, mode = 'smart') {
  if (busy.value || !tasks.length) return
  rows.value = tasks
  selected.value = tasks.map(t => t.id)
  draft.value = null
  error.value = ''
  const date = new Date()
  if (mode !== 'smart') date.setDate(date.getDate() + 1)
  start.value = [date.getFullYear(), date.getMonth() + 1, date.getDate()]
    .map(value => String(value).padStart(2, '0')).join('-')
  days.value = mode === 'smart' ? 7 : 1
  visible.value = true
  if (mode !== 'date') preview()
}

async function preview() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    draft.value = await previewReschedule({ task_ids: selected.value, start: start.value, horizon_days: days.value })
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

async function reset() {
  if (busy.value) return
  busy.value = true
  try {
    if (draft.value) await discardPlan(draft.value.id)
  } catch {
    // 其他页面可能已采用或放弃草稿，接口已提示。
  } finally {
    busy.value = false
    draft.value = null
    error.value = ''
  }
}

async function close() {
  if (busy.value) return
  await reset()
  visible.value = false
}

async function confirm() {
  if (busy.value || !draft.value) return
  busy.value = true
  try {
    await applyPlan(draft.value.id)
    visible.value = false
    draft.value = null
    ElMessage.success('已更新日历和提醒')
    emit('applied')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
defineExpose({ open })
</script>

<style scoped>
.intro, .hint { color: #64748b; line-height: 1.6; }
.summary { color: #2255ba; background: #eff5ff; padding: 10px 12px; border-radius: 8px; margin-top: 14px; }
.schedule, .choices { max-height: 36vh; overflow: auto; margin: 10px 0; }
.slot, .choice, .options { display: flex; align-items: center; gap: 14px; }
.slot, .choice { border-bottom: 1px solid #edf1f6; padding: 10px 0; }
.slot time, .choice span { font-size: 13px; color: #526681; white-space: nowrap; }
.slot strong { color: #192e4c; overflow-wrap: anywhere; }
.choice { justify-content: space-between; padding: 3px 0; }
.choice .el-checkbox { margin: 0; min-width: 0; height: auto; padding: 6px 0; }
.choice :deep(.el-checkbox__label) { white-space: normal; overflow-wrap: anywhere; }
.options { margin: 14px 0; }
.options label { display: grid; gap: 6px; flex: 1; min-width: 0; }
.options label:first-child { flex: 1.6; }
.options :deep(.el-date-editor) { width: 100%; }
</style>
