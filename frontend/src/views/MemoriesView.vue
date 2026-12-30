<template>
  <div class="page">
    <div class="panel">
      <div class="panel-head">
        <span>助手记住的事</span>
        <span class="hint">这些条目会参与后续排程，也可以随时删掉</span>
      </div>

      <div class="add-row">
        <el-input v-model="newMemory" placeholder="例如：周四晚上有社团活动，不要排任务" @keyup.enter="add" />
        <el-button type="primary" :icon="Plus" @click="add">记住</el-button>
      </div>

      <el-empty v-if="!memories.length" description="还没有记忆" :image-size="80" />

      <div v-for="memory in memories" :key="memory.id" class="memory">
        <div class="memory-body">
          <div class="memory-text">{{ memory.content }}</div>
          <div class="memory-meta">
            <el-tag size="small" effect="plain" :type="kindType(memory.kind)">{{ kindLabel(memory.kind) }}</el-tag>
            <span>来源：{{ sourceLabel(memory.source) }}</span>
            <span>可信度 {{ memory.confidence }}</span>
            <span v-if="memory.hit_count">被用过 {{ memory.hit_count }} 次</span>
          </div>
        </div>
        <el-button link type="danger" @click="remove(memory)">删除</el-button>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head">
        <span>知识库文档</span>
        <el-button type="primary" size="small" :icon="Plus" @click="openDocDialog">新增文档</el-button>
      </div>
      <div class="hint doc-hint">文档会按句切块，加入后立刻参与检索和规划上下文</div>

      <el-empty v-if="!docs.length" description="还没有知识文档" :image-size="70" />

      <div v-for="doc in docs" :key="doc.id" class="doc-row" @click="openDoc(doc)">
        <div class="doc-body">
          <div class="doc-title">
            {{ doc.title }}
            <el-tag size="small" effect="plain">{{ doc.category }}</el-tag>
          </div>
          <div class="doc-meta">{{ doc.chunk_count }} 个片段 · {{ doc.version }}</div>
          <div class="doc-preview">{{ doc.preview }}</div>
        </div>
        <el-button link type="danger" @click.stop="removeDoc(doc)">删除</el-button>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head"><span>知识库检索（RAG）</span></div>
      <div class="add-row">
        <el-input v-model="query" placeholder="例如：天目湖怎么走 / 宿舍几点关门" @keyup.enter="search" />
        <el-button :icon="Search" @click="search">检索</el-button>
      </div>
      <div v-if="!results.length" class="hint">检索结果会带来源，规划时会作为解释依据</div>
      <div v-for="(item, index) in results" :key="index" class="snippet">
        <div class="snippet-head">
          <el-tag size="small" type="success" effect="plain">{{ item.source }}</el-tag>
          <span class="score">相关度 {{ item.score }}</span>
        </div>
        <div class="snippet-text">{{ item.text }}</div>
      </div>
    </div>

    <el-dialog v-model="docDetailVisible" :title="docDetail?.title || '知识库文档'" width="620px">
      <div v-loading="docLoading" class="doc-detail-wrap">
        <div v-if="docDetail" class="doc-detail">
          <div class="doc-detail-meta">
            <el-tag size="small" effect="plain">{{ docDetail.category }}</el-tag>
            <span>{{ docDetail.chunk_count }} 个片段 · {{ docDetail.version }}</span>
          </div>
          <div class="doc-detail-content">{{ docDetail.content }}</div>
          <div class="doc-detail-sub">检索片段（RAG 实际送入上下文的最小单位）</div>
          <div v-for="chunk in docDetail.chunks" :key="chunk.seq" class="chunk-row">
            <span class="chunk-seq">#{{ chunk.seq + 1 }}</span>
            <span class="chunk-text">{{ chunk.content }}</span>
          </div>
        </div>
      </div>
      <template #footer>
        <el-button @click="docDetailVisible = false">关闭</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="docDialogVisible" title="新增知识库文档" width="560px">
      <el-form :model="docForm" label-width="70px">
        <el-form-item label="标题" required>
          <el-input
            v-model="docForm.title"
            maxlength="120"
            placeholder="例如：考试周图书馆开放时间"
          />
        </el-form-item>
        <el-form-item label="分类">
          <el-select v-model="docForm.category" style="width: 100%">
            <el-option v-for="item in docCategories" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item label="正文" required>
          <el-input
            v-model="docForm.content"
            type="textarea"
            :rows="6"
            maxlength="5000"
            show-word-limit
            placeholder="写清楚规则，用句号分隔；会按句切块"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="docDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="docSaving" @click="saveDoc">加入知识库</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { Plus, Search } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { onMounted, reactive, ref } from 'vue'

import {
  addMemory,
  createKnowledgeDoc,
  deleteKnowledgeDoc,
  deleteMemory,
  getKnowledgeDoc,
  listKnowledgeDocs,
  listMemories,
  searchKnowledge,
} from '@/api'

const memories = ref([])
const newMemory = ref('')
const query = ref('')
const results = ref([])

const docs = ref([])
const docDetailVisible = ref(false)
const docDetail = ref(null)
const docLoading = ref(false)
const docDialogVisible = ref(false)
const docSaving = ref(false)
const docCategories = ['校历', '作息', '设施', '通勤', '考试', '规则', '其他']
const docForm = reactive({ title: '', category: '通勤', content: '' })

const KIND_LABELS = { preference: '偏好', fact: '事实', rule: '原则' }
const SOURCE_LABELS = { user: '我说过', agent: '助手推断', feedback: '从反馈学到' }

function kindLabel(kind) {
  return KIND_LABELS[kind] || kind
}

function kindType(kind) {
  return kind === 'rule' ? 'warning' : kind === 'fact' ? 'info' : 'primary'
}

function sourceLabel(source) {
  return SOURCE_LABELS[source] || source
}

async function load() {
  memories.value = await listMemories()
  docs.value = await listKnowledgeDocs()
}

async function add() {
  const content = newMemory.value.trim()
  if (content.length < 2) {
    ElMessage.warning('写一句具体的偏好')
    return
  }
  await addMemory({ content })
  newMemory.value = ''
  ElMessage.success('已记住')
  await load()
}

async function remove(memory) {
  try {
    await ElMessageBox.confirm(`删除「${memory.content}」？`, '提示', { type: 'warning' })
  } catch {
    return
  }
  await deleteMemory(memory.id)
  await load()
}

async function search() {
  if (!query.value.trim()) return
  results.value = await searchKnowledge(query.value.trim())
}

async function openDoc(doc) {
  docDetail.value = null
  docDetailVisible.value = true
  docLoading.value = true
  try {
    docDetail.value = await getKnowledgeDoc(doc.id)
  } catch {
    docDetailVisible.value = false
  } finally {
    docLoading.value = false
  }
}

function openDocDialog() {
  docForm.title = ''
  docForm.category = '通勤'
  docForm.content = ''
  docDialogVisible.value = true
}

async function saveDoc() {
  if (docForm.title.trim().length < 2) {
    ElMessage.warning('标题至少 2 个字')
    return
  }
  if (docForm.content.trim().length < 10) {
    ElMessage.warning('正文至少 10 个字')
    return
  }
  docSaving.value = true
  try {
    const doc = await createKnowledgeDoc({
      title: docForm.title.trim(),
      category: docForm.category,
      content: docForm.content.trim(),
    })
    ElMessage.success(`已加入知识库，切成 ${doc.chunk_count} 个片段`)
    docDialogVisible.value = false
    await load()
  } catch {
    // 拦截器已提示
  } finally {
    docSaving.value = false
  }
}

async function removeDoc(doc) {
  try {
    await ElMessageBox.confirm(`删除文档「${doc.title}」？它的所有片段会一起删掉。`, '提示', {
      type: 'warning',
    })
  } catch {
    return
  }
  await deleteKnowledgeDoc(doc.id)
  ElMessage.success('已删除')
  await load()
}

onMounted(load)
</script>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.panel {
  background: var(--app-surface);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-md);
  padding: 18px;
  box-shadow: var(--app-shadow-card);
}

.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-weight: 600;
  font-size: 15px;
  color: var(--app-text);
  margin-bottom: 12px;
}

.hint {
  font-size: 12px;
  color: var(--app-text-muted);
  font-weight: 400;
}

.doc-hint {
  margin-bottom: 10px;
}

.add-row {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
}

.memory {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  padding: 10px 0;
  border-bottom: 1px dashed var(--app-border-soft);
}

.memory-body {
  flex: 1;
}

.memory-text {
  font-size: 14px;
  color: var(--app-text);
}

.memory-meta {
  display: flex;
  gap: 10px;
  align-items: center;
  margin-top: 4px;
  font-size: 12px;
  color: var(--app-text-secondary);
}

.doc-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 8px;
  border-bottom: 1px dashed var(--app-border-soft);
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.15s ease;
}

.doc-row:hover {
  background: var(--app-surface-soft);
}

.doc-row:last-child {
  border-bottom: none;
}

.doc-body {
  flex: 1;
  min-width: 0;
}

.doc-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  color: var(--app-text);
}

.doc-meta {
  margin-top: 3px;
  font-size: 12px;
  color: var(--app-text-muted);
}

.doc-preview {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--app-text-secondary);
}

.doc-detail-wrap {
  min-height: 120px;
}

.doc-detail {
  max-height: 62vh;
  overflow-y: auto;
  padding-right: 4px;
}

.doc-detail-meta {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: var(--app-text-muted);
}

.doc-detail-content {
  margin-top: 12px;
  padding: 12px 14px;
  border-radius: 8px;
  background: var(--app-surface-soft);
  border: 1px solid var(--app-border-soft);
  font-size: 13px;
  line-height: 1.85;
  color: var(--app-text);
  white-space: pre-wrap;
}

.doc-detail-sub {
  margin: 18px 0 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--app-text-secondary);
}

.chunk-row {
  display: flex;
  gap: 8px;
  padding: 8px 0;
  border-bottom: 1px dashed var(--app-border-soft);
  font-size: 12.5px;
  line-height: 1.7;
  color: var(--app-text-secondary);
}

.chunk-row:last-child {
  border-bottom: none;
}

.chunk-seq {
  flex: none;
  color: var(--app-primary);
  font-variant-numeric: tabular-nums;
}

.snippet {
  border-left: 3px solid var(--app-success);
  background: #f7fbf4;
  border-radius: 6px;
  padding: 9px 11px;
  margin-bottom: 8px;
}

.snippet-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 4px;
}

.score {
  font-size: 12px;
  color: var(--app-text-muted);
}

.snippet-text {
  font-size: 13px;
  color: var(--app-text);
  line-height: 1.7;
}
</style>
