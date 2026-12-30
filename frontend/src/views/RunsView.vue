<template>
  <div class="page">
    <div class="panel">
      <div class="panel-head">
        <span>Agent 运行记录</span>
        <el-button :icon="Refresh" circle size="small" @click="load" />
      </div>
      <el-table v-loading="loading" :data="runs" size="small" @row-click="openRun" row-style="cursor: pointer">
        <el-table-column prop="id" label="#" width="60" />
        <el-table-column prop="goal" label="目标" min-width="220" show-overflow-tooltip />
        <el-table-column label="模式" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.mode === 'mock' ? 'info' : 'success'" effect="plain">
              {{ row.mode }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'succeeded' ? 'success' : 'danger'">
              {{ row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="latency_ms" label="耗时" width="90">
          <template #default="{ row }">{{ row.latency_ms }}ms</template>
        </el-table-column>
        <el-table-column label="token" width="110">
          <template #default="{ row }">{{ row.tokens.in }} / {{ row.tokens.out }}</template>
        </el-table-column>
        <el-table-column prop="steps" label="步数" width="70" />
        <el-table-column prop="started_at" label="时间" width="160" />
      </el-table>
    </div>

    <el-dialog v-model="dialogVisible" :title="`运行 #${current?.id || ''} 回放`" width="600px">
      <div v-if="current" class="meta">
        <div><b>目标：</b>{{ current.goal }}</div>
        <div><b>结果：</b>{{ current.status }} · {{ current.latency_ms }}ms · token {{ current.tokens.in }}/{{ current.tokens.out }}</div>
      </div>
      <AgentTrace :events="traceEvents" finished />
    </el-dialog>
  </div>
</template>

<script setup>
import { Refresh } from '@element-plus/icons-vue'
import { onMounted, ref } from 'vue'

import { getRun, listRuns } from '@/api'
import AgentTrace from '@/components/AgentTrace.vue'

const runs = ref([])
const loading = ref(false)
const dialogVisible = ref(false)
const current = ref(null)
const traceEvents = ref([])

async function load() {
  loading.value = true
  try {
    runs.value = await listRuns()
  } finally {
    loading.value = false
  }
}

async function openRun(row) {
  const detail = await getRun(row.id)
  current.value = detail
  traceEvents.value = detail.steps.map((step) => ({
    agent: step.agent,
    summary: step.summary,
    latency_ms: step.latency_ms,
    status: step.status,
    tool: step.tool,
  }))
  dialogVisible.value = true
}

onMounted(load)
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

.meta {
  font-size: 12px;
  color: #606266;
  background: #f5f7fa;
  border-radius: 6px;
  padding: 8px 10px;
  margin-bottom: 12px;
  line-height: 1.8;
}
</style>
