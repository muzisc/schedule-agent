<template>
  <el-container class="layout">
    <el-aside width="212px" class="aside">
      <div class="brand">
        <span class="brand-mark">
          <el-icon :size="18"><MagicStick /></el-icon>
        </span>
        <span class="brand-name">智航助手</span>
      </div>

      <el-menu :default-active="activePath" router class="menu">
        <el-menu-item index="/dashboard">
          <el-icon><HomeFilled /></el-icon>
          <span>首页</span>
        </el-menu-item>
        <el-menu-item index="/planning">
          <el-icon><MagicStick /></el-icon>
          <span>智能规划</span>
          <el-tag class="ai-tag" size="small" effect="dark" round>AI</el-tag>
        </el-menu-item>
        <el-menu-item index="/week">
          <el-icon><Calendar /></el-icon>
          <span>日历</span>
        </el-menu-item>
        <el-menu-item index="/tasks">
          <el-icon><List /></el-icon>
          <span>待办</span>
        </el-menu-item>
        <el-menu-item index="/courses">
          <el-icon><Notebook /></el-icon>
          <span>课程表</span>
        </el-menu-item>

        <el-menu-item-group title="助手">
          <el-menu-item index="/assistant">
            <el-icon><ChatDotRound /></el-icon>
            <span>助手问答</span>
          </el-menu-item>
          <el-menu-item index="/memories">
            <el-icon><Collection /></el-icon>
            <span>记忆与知识</span>
          </el-menu-item>
          <el-menu-item index="/runs">
            <el-icon><Clock /></el-icon>
            <span>运行记录</span>
          </el-menu-item>
        </el-menu-item-group>
      </el-menu>

      <div class="aside-foot">
        <el-menu :default-active="activePath" router class="menu menu-bottom">
          <el-menu-item index="/settings">
            <el-icon><Setting /></el-icon>
            <span>设置</span>
          </el-menu-item>
        </el-menu>
      </div>
    </el-aside>

    <el-container>
      <el-header class="header">
        <div class="header-title">{{ pageTitle }}</div>

        <div class="header-right">
          <el-popover placement="bottom-end" :width="330" trigger="click" @show="markRead">
            <template #reference>
              <el-badge :value="unread" :hidden="unread === 0" class="bell">
                <el-icon :size="18"><Bell /></el-icon>
              </el-badge>
            </template>
            <div class="notif-head">通知</div>
            <div v-if="!notifications.length" class="notif-empty">还没有通知。采用一份计划后，到点这里会出现提醒。</div>
            <div v-for="item in notifications" :key="item.id" class="notif-item">
              <div class="notif-title">{{ item.title }}</div>
              <div class="notif-meta">{{ item.body }} · {{ item.sent_at }}</div>
            </div>
          </el-popover>

          <el-dropdown @command="onCommand">
            <span class="user">
              <el-avatar :size="28">{{ initial }}</el-avatar>
              <span class="name">{{ auth.user?.nickname || auth.user?.username || '未登录' }}</span>
              <el-icon><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="settings">设置</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <el-main ref="mainRef" class="main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup>
import {
  ArrowDown,
  Bell,
  Calendar,
  ChatDotRound,
  Clock,
  Collection,
  HomeFilled,
  List,
  MagicStick,
  Notebook,
  Setting,
} from '@element-plus/icons-vue'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { listNotifications } from '@/api'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const mainRef = ref(null)

const activePath = computed(() => route.path)
const pageTitle = computed(() => route.meta.title || '')
const initial = computed(() => (auth.user?.nickname || auth.user?.username || '?').slice(0, 1))

const notifications = ref([])
const unread = ref(0)
const lastSeenId = ref(Number(localStorage.getItem('lastNotifId') || 0))
let timer = null

async function loadNotifications() {
  try {
    notifications.value = await listNotifications()
    unread.value = notifications.value.filter((item) => item.id > lastSeenId.value).length
  } catch {
    // 未登录或网络问题时静默失败，不打断页面
  }
}

function markRead() {
  if (!notifications.value.length) return
  lastSeenId.value = notifications.value[0].id
  localStorage.setItem('lastNotifId', String(lastSeenId.value))
  unread.value = 0
}

function onCommand(command) {
  if (command === 'logout') {
    auth.logout()
    router.push({ name: 'login' })
  } else if (command === 'settings') {
    router.push('/settings')
  }
}

watch(
  () => route.path,
  async () => {
    await nextTick()
    mainRef.value?.$el?.scrollTo({ top: 0 })
  },
)

onMounted(() => {
  if (!auth.loaded) auth.loadMe().catch(() => {})
  loadNotifications()
  // 每分钟拉一次通知，够用且不会给后端压力
  timer = setInterval(loadNotifications, 60000)
})

onUnmounted(() => {
  if (timer) clearInterval(timer)
})
</script>

<style scoped>
.layout {
  height: 100vh;
}

.aside {
  background: #ffffff;
  display: flex;
  flex-direction: column;
  border-right: 1px solid var(--app-border);
}

.brand {
  height: 64px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 18px;
  color: var(--app-text);
  border-bottom: 1px solid var(--app-border-soft);
}

.brand-mark {
  width: 30px;
  height: 30px;
  border-radius: 9px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: linear-gradient(135deg, #3b82f6, #6366f1);
  box-shadow: 0 6px 16px rgba(59, 130, 246, 0.35);
}

.brand-name {
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.4px;
}

.menu {
  border-right: none;
  background: transparent;
  flex: 1;
  overflow-y: auto;
  padding: 8px 0;
}

.menu :deep(.el-menu-item-group__title) {
  padding: 14px 22px 4px;
  font-size: 11px;
  color: var(--app-text-muted);
  letter-spacing: 2px;
}

/* 分组内层 ul 没有自带 class，把浏览器默认的 margin/list-style 清掉 */
.menu :deep(.el-menu-item-group > ul) {
  margin: 0;
  padding: 0;
  list-style: none;
}

.ai-tag {
  flex: 0 0 auto;
  margin-left: auto;
  height: 18px;
  padding: 0 6px;
  font-size: 11px;
  border-radius: 9px;
}

.menu-bottom {
  flex: none;
}

.menu :deep(.el-menu-item) {
  height: 46px;
  line-height: 46px;
  margin: 2px 10px;
  border-radius: 9px;
  color: #52606d;
  font-size: 14px;
}

.menu :deep(.el-menu-item.is-active) {
  color: var(--app-primary);
  background: var(--app-primary-soft);
  box-shadow: inset 2px 0 0 var(--app-primary);
}

.menu :deep(.el-menu-item:hover) {
  color: var(--app-text);
  background: #f4f6fb;
}

.aside-foot {
  padding: 8px 0 12px;
  border-top: 1px solid var(--app-border-soft);
}

.header {
  height: 60px;
  padding: 0 24px;
  background: var(--app-surface);
  border-bottom: 1px solid var(--app-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.header-title {
  font-size: 17px;
  font-weight: 600;
  color: var(--app-text);
  letter-spacing: 0.2px;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 20px;
}

.bell {
  cursor: pointer;
  color: var(--app-text-secondary);
  display: flex;
  align-items: center;
}

.user {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  color: var(--app-text-secondary);
}

.name {
  font-size: 14px;
}

.main {
  background: var(--app-bg);
  padding: 20px 24px;
  overflow-y: auto;
}

.notif-head {
  font-weight: 600;
  font-size: 13px;
  color: var(--app-text);
  margin-bottom: 8px;
}

.notif-empty {
  font-size: 12px;
  color: var(--app-text-muted);
  line-height: 1.7;
}

.notif-item {
  padding: 7px 0;
  border-top: 1px dashed var(--app-border-soft);
}

.notif-title {
  font-size: 13px;
  color: var(--app-text);
}

.notif-meta {
  font-size: 11px;
  color: var(--app-text-muted);
  margin-top: 2px;
}
</style>
