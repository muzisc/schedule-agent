<template>
  <div class="trace">
    <div v-if="!events.length" class="empty">
      <el-icon :size="22"><Cpu /></el-icon>
      <p>还没有运行记录</p>
      <p class="hint">在左侧说一句话，这里会实时显示每个 Agent 在做什么</p>
    </div>

    <div v-for="(item, index) in events" :key="index" class="step" :class="item.status">
      <div class="rail">
        <span class="dot"></span>
        <span v-if="index < events.length - 1" class="line"></span>
      </div>
      <div class="body">
        <div class="head">
          <span class="agent">{{ agentLabel(item.agent) }}</span>
          <el-tag v-if="item.status === 'ok'" size="small" type="success" effect="plain">
            {{ item.latency_ms }}ms
          </el-tag>
          <el-tag v-else-if="item.status === 'error'" size="small" type="danger" effect="plain">
            失败
          </el-tag>
          <el-tag v-else size="small" type="info" effect="plain">进行中</el-tag>
        </div>
        <div class="summary">{{ item.summary }}</div>
        <div v-if="item.tool" class="tool">工具：{{ item.tool }}</div>
      </div>
    </div>

    <div v-if="finished" class="footer">
      共 {{ events.length }} 步，用时 {{ totalMs }}ms
    </div>
  </div>
</template>

<script setup>
import { Cpu } from '@element-plus/icons-vue'
import { computed } from 'vue'

const props = defineProps({
  // [{agent, summary, latency_ms, status, tool}]
  events: { type: Array, default: () => [] },
  finished: { type: Boolean, default: false },
})

const AGENT_LABELS = {
  router: '调度员',
  planner: '任务规划师',
  scheduler: '排程引擎',
  validator: '冲突检查',
  repairer: '冲突修复',
  narrator: '解释者',
  persist: '保存计划',
  llm: '大模型',
  rules: '规则引擎',
  database: '数据库',
  planning_engine: '排程引擎',
}

const totalMs = computed(() =>
  props.events.reduce((sum, item) => sum + (item.latency_ms || 0), 0),
)

function agentLabel(agent) {
  return AGENT_LABELS[agent] || agent
}
</script>

<style scoped>
.trace {
  padding: 4px 2px;
}

.empty {
  text-align: center;
  color: #c0c4cc;
  padding: 40px 12px;
  font-size: 13px;
}

.empty .hint {
  font-size: 12px;
  color: #d0d3d9;
  margin-top: 4px;
}

.step {
  display: flex;
  gap: 10px;
}

.rail {
  display: flex;
  flex-direction: column;
  align-items: center;
  width: 14px;
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #409eff;
  margin-top: 6px;
  flex: none;
}

.step.error .dot {
  background: #f56c6c;
}

.line {
  flex: 1;
  width: 1px;
  background: #e4e7ed;
  margin: 2px 0;
}

.body {
  flex: 1;
  padding-bottom: 14px;
  min-width: 0;
}

.head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.agent {
  font-size: 13px;
  font-weight: 600;
  color: #303133;
}

.summary {
  font-size: 12px;
  color: #606266;
  margin-top: 2px;
  word-break: break-all;
}

.tool {
  font-size: 11px;
  color: #c0c4cc;
  margin-top: 2px;
}

.footer {
  font-size: 12px;
  color: #909399;
  border-top: 1px dashed #ebeef5;
  padding-top: 8px;
}
</style>
