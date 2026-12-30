<template>
  <div class="page">
    <div class="chat-shell">
      <div class="chat-head">
        <span class="head-icon"><el-icon :size="18"><ChatDotRound /></el-icon></span>
        <div class="head-copy">
          <div class="head-title">助手问答</div>
          <div class="head-sub">课程、班车、校历说明，问一句就行</div>
        </div>
      </div>

      <div ref="scroller" class="messages">
        <div v-for="(msg, index) in messages" :key="index" class="msg" :class="msg.role">
          <span class="avatar" :class="msg.role">
            <el-icon :size="15">
              <MagicStick v-if="msg.role === 'assistant'" />
              <User v-else />
            </el-icon>
          </span>
          <div class="bubble" :class="{ loading: msg.loading }">
            <div v-if="msg.loading" class="typing">正在查数据<span>.</span><span>.</span><span>.</span></div>
            <template v-else>
              <div class="answer">{{ msg.text }}</div>
              <div v-if="msg.citations?.length" class="cites">
                <span class="cite-label">依据</span>
                <el-tag
                  v-for="cite in msg.citations.filter(isSource)"
                  :key="cite"
                  size="small"
                  type="info"
                  effect="plain"
                >
                  {{ cite }}
                </el-tag>
                <a
                  v-for="cite in msg.citations.filter(isLink)"
                  :key="cite"
                  :href="cite"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="more-link"
                >
                  <el-icon :size="12"><Link /></el-icon>
                  更多信息
                </a>
              </div>
            </template>
          </div>
        </div>
      </div>

      <div class="examples">
        <span class="examples-label">试试</span>
        <button v-for="item in examples" :key="item" class="example" @click="send(item)">
          {{ item }}
        </button>
      </div>

      <div class="input-row">
        <el-input
          v-model="question"
          size="large"
          placeholder="例如：今天还有哪些课 / 今天还有哪些班车"
          :disabled="loading"
          @keyup.enter="send()"
        />
        <el-button type="primary" size="large" :icon="Promotion" :loading="loading" @click="send()">
          问一下
        </el-button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ChatDotRound, Link, MagicStick, Promotion, User } from '@element-plus/icons-vue'
import { nextTick, onMounted, ref } from 'vue'

import { askAssistant } from '@/api'

function isLink(cite) {
  return cite.startsWith('http')
}

function isSource(cite) {
  return !isLink(cite)
}

const examples = [
  '今天还有哪些课',
  '今天还有哪些班车',
  '下一班校车',
  '今天还有什么安排',
  '明天有什么课',
]

const question = ref('')
const loading = ref(false)
const scroller = ref(null)
const messages = ref([
  {
    role: 'assistant',
    text:
      '你好，我可以回答今天/明天的课程和班车。\n' +
      '试试下面这些问题，或者直接输入你关心的。',
    citations: [],
  },
])

async function scrollToBottom() {
  await nextTick()
  if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight
}

async function send(text) {
  const content = (text ?? question.value).trim()
  if (!content || loading.value) return

  messages.value.push({ role: 'user', text: content, citations: [] })
  question.value = ''
  const placeholder = { role: 'assistant', text: '', citations: [], loading: true }
  messages.value.push(placeholder)
  loading.value = true
  scrollToBottom()

  try {
    const data = await askAssistant(content)
    Object.assign(placeholder, {
      loading: false,
      text: data.answer,
      citations: data.citations || [],
      kind: data.kind,
    })
  } catch (error) {
    Object.assign(placeholder, {
      loading: false,
      text: error?.message || '查询失败，稍后再试。',
      citations: [],
    })
  } finally {
    loading.value = false
    scrollToBottom()
  }
}

onMounted(scrollToBottom)
</script>

<style scoped>
.page {
  height: calc(100vh - 112px);
  min-height: 520px;
  display: flex;
  justify-content: center;
}

.chat-shell {
  width: min(900px, 100%);
  background: var(--app-surface);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-lg);
  box-shadow: var(--app-shadow-card);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.chat-head {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 16px 20px;
  border-bottom: 1px solid var(--app-border-soft);
}

.head-icon {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--app-primary);
  background: var(--app-primary-soft);
  flex: none;
}

.head-copy {
  flex: 1;
  min-width: 0;
}

.head-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--app-text);
}

.head-sub {
  margin-top: 2px;
  font-size: 12px;
  color: var(--app-text-muted);
}

.messages {
  flex: 1;
  overflow-y: auto;
  padding: 22px 20px;
  background: #fbfcfe;
}

.msg {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-bottom: 16px;
}

.msg.user {
  flex-direction: row-reverse;
}

.avatar {
  width: 28px;
  height: 28px;
  border-radius: 9px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  margin-top: 2px;
}

.avatar.assistant {
  color: var(--app-primary);
  background: var(--app-primary-soft);
}

.avatar.user {
  color: #fff;
  background: var(--app-primary);
}

.bubble {
  max-width: min(680px, 78%);
  padding: 10px 14px;
  border-radius: 12px;
  background: var(--app-surface);
  border: 1px solid var(--app-border-soft);
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.03);
}

.msg.user .bubble {
  background: var(--app-primary);
  border-color: var(--app-primary);
}

.answer {
  white-space: pre-wrap;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--app-text);
}

.msg.user .answer {
  color: #fff;
}

.cites {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 9px;
  padding-top: 8px;
  border-top: 1px dashed var(--app-border-soft);
}

.cite-label {
  font-size: 11px;
  color: var(--app-text-muted);
}

.more-link {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 6px;
  border-radius: 6px;
  font-size: 12px;
  color: var(--app-primary);
  background: var(--app-primary-soft);
  text-decoration: none;
  transition: background 0.15s ease;
}

.more-link:hover {
  background: var(--app-primary-border);
  text-decoration: underline;
}

.typing {
  font-size: 13px;
  color: var(--app-text-muted);
}

.typing span {
  animation: blink 1.2s infinite;
}

.typing span:nth-child(2) {
  animation-delay: 0.2s;
}

.typing span:nth-child(3) {
  animation-delay: 0.4s;
}

@keyframes blink {
  0%,
  60%,
  100% {
    opacity: 0.25;
  }
  30% {
    opacity: 1;
  }
}

.examples {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 20px;
  border-top: 1px solid var(--app-border-soft);
}

.examples-label {
  font-size: 12px;
  color: var(--app-text-muted);
}

.example {
  border: 1px solid var(--app-border);
  background: var(--app-surface);
  color: var(--app-text-secondary);
  border-radius: 999px;
  padding: 5px 11px;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s ease;
}

.example:hover {
  color: var(--app-primary);
  border-color: var(--app-primary);
  background: var(--app-primary-soft);
}

.input-row {
  display: flex;
  gap: 10px;
  padding: 14px 20px 18px;
  border-top: 1px solid var(--app-border-soft);
}

.input-row :deep(.el-input__wrapper) {
  border-radius: 10px;
  box-shadow: 0 0 0 1px var(--app-border) inset;
}

.input-row :deep(.el-input__wrapper.is-focus) {
  box-shadow:
    0 0 0 1px var(--app-primary) inset,
    0 0 0 3px rgba(37, 99, 235, 0.08);
}

.input-row .el-button {
  border-radius: 10px;
  flex: none;
}

@media (max-width: 700px) {
  .page {
    height: calc(100vh - 96px);
  }

  .chat-shell {
    border-radius: var(--app-radius-md);
  }

  .messages {
    padding: 16px 14px;
  }

  .bubble {
    max-width: 84%;
  }

  .examples {
    padding: 9px 14px;
  }

  .input-row {
    padding: 12px 14px 14px;
  }
}
</style>
