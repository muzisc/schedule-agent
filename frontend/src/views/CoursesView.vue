<template>
  <div class="page">
    <div class="panel">
      <div class="panel-head">
        <span>我的课程表</span>
        <div class="actions">
          <el-tag size="small" type="info" effect="plain">共 {{ courses.length }} 门</el-tag>
          <el-checkbox v-if="courses.length" v-model="replaceCourses">清空后导入</el-checkbox>
          <el-upload
            class="upload"
            action="#"
            accept=".xls,.html,.htm"
            :show-file-list="false"
            :disabled="importing"
            :http-request="importFromFile"
          >
            <el-button :loading="importing" :icon="Upload">导入课表</el-button>
          </el-upload>
          <el-button type="primary" :icon="Plus" @click="openDialog()">新增课程</el-button>
        </div>
      </div>

      <el-table v-loading="loading" :data="courses" size="small">
        <el-table-column label="星期" width="78">
          <template #default="{ row }">{{ weekdayNames[row.weekday] }}</template>
        </el-table-column>
        <el-table-column prop="name" label="课程" min-width="150" />
        <el-table-column prop="teacher" label="老师" width="90" />
        <el-table-column prop="location" label="地点" min-width="130" show-overflow-tooltip />
        <el-table-column prop="campus" label="校区" width="110" />
        <el-table-column label="时间" width="130">
          <template #default="{ row }">{{ hm(row.start_time) }} - {{ hm(row.end_time) }}</template>
        </el-table-column>
        <el-table-column prop="weeks" label="周次" width="110" show-overflow-tooltip />
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDialog(row)">编辑</el-button>
            <el-button link type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="tip">
        课程是排程的硬约束：这些时段不会被安排任务。改完课程后，重新生成计划即可生效。
        <br />
        也可以直接导入教务系统导出的 .xls（HTML 表格），会自动换算节次时间、合并同一门课的多段周次。
      </div>
    </div>

    <el-dialog v-model="dialogVisible" :title="editingId ? '编辑课程' : '新增课程'" width="480px">
      <el-form :model="form" label-width="72px">
        <el-form-item label="课程名" required>
          <el-input v-model="form.name" placeholder="例如：软件工程" />
        </el-form-item>
        <el-form-item label="老师">
          <el-input v-model="form.teacher" />
        </el-form-item>
        <el-form-item label="地点">
          <el-input v-model="form.location" placeholder="例如：1 号楼 302" />
        </el-form-item>
        <el-form-item label="校区">
          <el-select v-model="form.campus" clearable style="width: 100%">
            <el-option v-for="item in campuses" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item label="星期">
          <el-select v-model="form.weekday" style="width: 100%">
            <el-option
              v-for="(label, index) in weekdayNames"
              :key="index"
              :label="label"
              :value="index"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="时间">
          <el-time-select v-model="form.start_time" start="06:00" end="22:00" step="00:05" style="width: 45%" />
          <span class="dash">-</span>
          <el-time-select v-model="form.end_time" start="06:00" end="23:00" step="00:05" style="width: 45%" />
        </el-form-item>
        <el-form-item label="周次">
          <el-input v-model="form.weeks" placeholder="例如：1-16" />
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
import { Plus, Upload } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { onMounted, reactive, ref } from 'vue'

import {
  createCourse,
  deleteCourse,
  fetchMeta,
  importCourses,
  listCourses,
  updateCourse,
} from '@/api'

const WEEKDAY_NAMES = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']

const courses = ref([])
const campuses = ref(['将军路校区', '明故宫校区', '天目湖校区', '其他'])
const weekdayNames = ref(WEEKDAY_NAMES)
const loading = ref(false)
const saving = ref(false)
const importing = ref(false)
const replaceCourses = ref(false)

const dialogVisible = ref(false)
const editingId = ref(null)
const form = reactive({
  name: '',
  teacher: '',
  location: '',
  campus: '',
  weekday: 0,
  start_time: '08:00',
  end_time: '09:40',
  weeks: '1-16',
})

function hm(value) {
  return String(value || '').slice(0, 5)
}

async function load() {
  loading.value = true
  try {
    courses.value = await listCourses()
  } finally {
    loading.value = false
  }
}

function openDialog(row = null) {
  editingId.value = row?.id ?? null
  form.name = row?.name ?? ''
  form.teacher = row?.teacher ?? ''
  form.location = row?.location ?? ''
  form.campus = row?.campus ?? ''
  form.weekday = row?.weekday ?? 0
  form.start_time = hm(row?.start_time) || '08:00'
  form.end_time = hm(row?.end_time) || '09:40'
  form.weeks = row?.weeks ?? '1-16'
  dialogVisible.value = true
}

async function submit() {
  if (!form.name.trim()) {
    ElMessage.warning('请填课程名')
    return
  }
  if (form.end_time <= form.start_time) {
    ElMessage.warning('下课时间要晚于上课时间')
    return
  }
  saving.value = true
  try {
    const payload = {
      ...form,
      name: form.name.trim(),
      start_time: `${form.start_time}:00`,
      end_time: `${form.end_time}:00`,
    }
    if (editingId.value) {
      await updateCourse(editingId.value, payload)
    } else {
      await createCourse(payload)
    }
    ElMessage.success('已保存')
    dialogVisible.value = false
    await load()
  } catch {
    // 拦截器已提示
  } finally {
    saving.value = false
  }
}

async function importFromFile(options) {
  if (replaceCourses.value && courses.value.length) {
    try {
      await ElMessageBox.confirm(
        `导入前会先清空现有 ${courses.value.length} 门课程，再写入这份课表。`,
        '确认导入',
        { type: 'warning' },
      )
    } catch {
      return
    }
  }
  importing.value = true
  try {
    const result = await importCourses(options.file, replaceCourses.value)
    options.onSuccess?.(result)
    ElMessage.success(
      result.created
        ? `导入完成：新增 ${result.created} 门课程` +
            (result.removed ? `（清空 ${result.removed} 门旧课程）` : '')
        : `课表里已有这些课程（${result.skipped} 门），没有重复添加`,
    )
    replaceCourses.value = false
    await load()
  } catch (error) {
    // 具体原因（文件格式、解析失败）已由拦截器弹出
    options.onError?.(error)
  } finally {
    importing.value = false
  }
}

async function remove(row) {
  try {
    await ElMessageBox.confirm(`删除课程「${row.name}」？`, '提示', { type: 'warning' })
  } catch {
    return
  }
  await deleteCourse(row.id)
  ElMessage.success('已删除')
  await load()
}

onMounted(async () => {
  load()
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

.panel {
  background: #fff;
  border-radius: 10px;
  padding: 14px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.04);
}

.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-weight: 600;
  color: #303133;
  margin-bottom: 10px;
}

.actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.upload {
  display: inline-block;
}

.tip {
  margin-top: 10px;
  font-size: 12px;
  color: #c0c4cc;
}

.dash {
  margin: 0 6px;
  color: #c0c4cc;
}
</style>
