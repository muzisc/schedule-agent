<template>
  <div class="page">
    <div class="panel">
      <div class="panel-head"><span>排程偏好</span><span class="hint">算法会按这些参数决定"什么时候能排任务"</span></div>

      <el-form :model="form" label-width="110px" style="max-width: 620px">
        <el-form-item label="起床 / 入睡">
          <el-time-select v-model="form.wake_time" start="05:00" end="11:00" step="00:30" style="width: 150px" />
          <span class="dash">—</span>
          <el-time-select v-model="form.sleep_time" start="20:00" end="23:59" step="00:30" style="width: 150px" />
        </el-form-item>
        <el-form-item label="最短专注块">
          <el-input-number v-model="form.focus_block_min" :min="15" :max="240" :step="10" />
          <span class="unit">分钟（比这更碎的空档不排）</span>
        </el-form-item>
        <el-form-item label="任务间缓冲">
          <el-input-number v-model="form.buffer_min" :min="0" :max="60" :step="5" />
          <span class="unit">分钟</span>
        </el-form-item>
        <el-form-item label="单日上限">
          <el-input-number v-model="form.daily_limit_min" :min="60" :max="900" :step="30" />
          <span class="unit">分钟</span>
        </el-form-item>
        <el-form-item label="周末不排">
          <el-switch v-model="form.avoid_weekend" />
        </el-form-item>
        <el-form-item label="中午不排">
          <el-switch v-model="form.avoid_noon" />
          <span class="unit">12:00-14:00 留出来午休</span>
        </el-form-item>
        <el-form-item label="第一周第一天">
          <el-date-picker
            v-model="form.semester_start"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="例如 2026-09-01"
            style="width: 170px"
          />
          <span class="unit">按这一周切齐；填了才会按教学周过滤课程</span>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="saving" @click="save">保存偏好</el-button>
        </el-form-item>
      </el-form>
    </div>

    <div class="panel">
      <div class="panel-head"><span>运行模式</span></div>
      <div class="status-grid">
        <div class="status-item">
          <div class="status-label">当前模式</div>
          <el-tag :type="status.mode === 'live' ? 'success' : 'info'" effect="dark">
            {{ status.mode === 'live' ? '真实模型' : '离线 mock' }}
          </el-tag>
        </div>
        <div class="status-item">
          <div class="status-label">模型</div>
          <span>{{ status.model }}</span>
        </div>
        <div class="status-item">
          <div class="status-label">Key</div>
          <span :class="{ danger: !status.llm_configured }">
            {{ status.llm_configured ? '已配置' : '未配置（自动用 mock）' }}
          </span>
        </div>
      </div>

      <div class="switch-row">
        <div>
          <div class="switch-label">强制离线（演示兜底）</div>
          <div class="hint">开启后所有 Agent 步骤照常执行，只是回复来自本地规则</div>
        </div>
        <el-switch v-model="mockEnabled" @change="toggleMock" />
      </div>

      <div class="test-row">
        <el-button :icon="Bell" @click="fireReminder">立即触发一条提醒</el-button>
        <el-button :icon="Refresh" @click="refreshReminders">刷新提醒列表</el-button>
        <span class="hint">用来现场演示"到点提醒"，不用等到下一分钟</span>
      </div>

      <el-table :data="reminders" size="small" style="margin-top: 12px">
        <el-table-column prop="title" label="提醒" min-width="200" show-overflow-tooltip />
        <el-table-column prop="fire_at" label="计划时间" width="150" />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'sent' ? 'success' : 'info'" effect="plain">
              {{ row.status }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { Bell, Refresh } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { onMounted, reactive, ref } from 'vue'

import {
  demoFireReminder,
  fetchMe,
  getDemoStatus,
  listReminders,
  setMockMode,
  updatePreferences,
} from '@/api'

const form = reactive({
  wake_time: '07:00',
  sleep_time: '23:30',
  focus_block_min: 50,
  buffer_min: 10,
  daily_limit_min: 360,
  avoid_weekend: false,
  avoid_noon: false,
  semester_start: '',
})

const status = reactive({ mode: 'mock', model: 'mock', llm_configured: false })
const mockEnabled = ref(false)
const reminders = ref([])
const saving = ref(false)

function toHm(value) {
  return String(value || '').slice(0, 5)
}

async function load() {
  const data = await fetchMe()
  const pref = data.preferences || {}
  form.wake_time = toHm(pref.wake_time) || '07:00'
  form.sleep_time = toHm(pref.sleep_time) || '23:30'
  form.focus_block_min = pref.focus_block_min ?? 50
  form.buffer_min = pref.buffer_min ?? 10
  form.daily_limit_min = pref.daily_limit_min ?? 360
  form.avoid_weekend = Boolean(pref.avoid_weekend)
  form.avoid_noon = Boolean(pref.avoid_noon)
  form.semester_start = pref.semester_start || ''

  const demo = await getDemoStatus()
  Object.assign(status, demo)
  mockEnabled.value = demo.mode === 'mock'
  await refreshReminders()
}

async function save() {
  saving.value = true
  try {
    await updatePreferences({
      ...form,
      wake_time: `${form.wake_time}:00`,
      sleep_time: `${form.sleep_time}:00`,
      semester_start: form.semester_start || null,
    })
    ElMessage.success('已保存，下次排程生效')
  } finally {
    saving.value = false
  }
}

async function toggleMock(value) {
  const result = await setMockMode(value)
  status.mode = result.mode
  ElMessage.success(`已切换到 ${result.mode === 'mock' ? '离线 mock' : '真实模型'}`)
}

async function fireReminder() {
  try {
    const result = await demoFireReminder()
    ElMessage.success(`已发送：${result.reminder}`)
    await refreshReminders()
  } catch {
    // 拦截器已提示（没有待发送提醒时会提示先采用计划）
  }
}

async function refreshReminders() {
  reminders.value = await listReminders()
}

onMounted(load)
</script>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.panel {
  background: #fff;
  border-radius: 10px;
  padding: 14px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.04);
}

.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  font-weight: 600;
  color: #303133;
  margin-bottom: 12px;
}

.hint {
  font-size: 12px;
  color: #c0c4cc;
  font-weight: 400;
}

.dash {
  margin: 0 8px;
  color: #c0c4cc;
}

.unit {
  margin-left: 8px;
  font-size: 12px;
  color: #909399;
}

.status-grid {
  display: flex;
  gap: 40px;
  margin-bottom: 14px;
}

.status-label {
  font-size: 12px;
  color: #909399;
  margin-bottom: 4px;
}

.danger {
  color: #f56c6c;
}

.switch-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 0;
  border-top: 1px dashed #ebeef5;
}

.switch-label {
  font-size: 14px;
  color: #303133;
}

.test-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-top: 10px;
  border-top: 1px dashed #ebeef5;
}
</style>
