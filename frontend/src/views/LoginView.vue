<template>
  <div class="login-page">
    <div class="login-shell">
      <aside class="brand-panel">
        <div class="brand-top">
          <span class="brand-mark">
            <el-icon :size="19"><MagicStick /></el-icon>
          </span>
          <span class="brand-name">智航助手</span>
        </div>

        <div class="brand-copy">
          <h2>把这一周，<br />排得明明白白。</h2>
          <p>一句话说清目标，多 Agent 拆任务、算时间、避冲突，最后给你一份能解释的安排。</p>
        </div>

        <ul class="feature-list">
          <li>自动避开课程、校车与通勤时间</li>
          <li>排不下就直说，不硬塞进日程</li>
          <li>每条安排都能说明为什么放在这里</li>
        </ul>

        <div class="preview-card">
          <div class="preview-head">
            <span>今天的安排</span>
            <span class="preview-tag">AI 已排好</span>
          </div>
          <div class="preview-row">
            <span class="preview-time">10:15</span>
            <span class="preview-bar blue"></span>
            <span>离散数学Ⅱ</span>
          </div>
          <div class="preview-row">
            <span class="preview-time">14:00</span>
            <span class="preview-bar indigo"></span>
            <span>数字电路与逻辑设计Ⅱ</span>
          </div>
          <div class="preview-row">
            <span class="preview-time">18:45</span>
            <span class="preview-bar green"></span>
            <span>平面设计鉴赏与实践</span>
          </div>
        </div>
      </aside>

      <section class="form-panel">
        <div class="login-card">
          <div class="mobile-brand">
            <span class="brand-mark">
              <el-icon :size="18"><MagicStick /></el-icon>
            </span>
            <span class="brand-name">智航助手</span>
          </div>

          <div class="head">
            <h1>欢迎回来</h1>
            <p class="sub">登录后继续安排你的下一周</p>
          </div>

          <el-tabs v-model="tab">
            <el-tab-pane label="登录" name="login">
              <el-form ref="loginRef" :model="loginForm" :rules="rules" @submit.prevent>
                <el-form-item prop="username">
                  <el-input v-model="loginForm.username" placeholder="用户名" size="large" />
                </el-form-item>
                <el-form-item prop="password">
                  <el-input
                    v-model="loginForm.password"
                    type="password"
                    placeholder="密码"
                    size="large"
                    show-password
                    @keyup.enter="doLogin"
                  />
                </el-form-item>
                <el-button
                  type="primary"
                  size="large"
                  class="submit"
                  :loading="loading"
                  @click="doLogin"
                >
                  登录
                </el-button>
              </el-form>
            </el-tab-pane>

            <el-tab-pane label="注册" name="register">
              <el-form ref="registerRef" :model="registerForm" :rules="registerRules" @submit.prevent>
                <el-form-item prop="username">
                  <el-input
                    v-model="registerForm.username"
                    placeholder="用户名（至少 3 位）"
                    size="large"
                  />
                </el-form-item>
                <el-form-item prop="nickname">
                  <el-input v-model="registerForm.nickname" placeholder="昵称（可空）" size="large" />
                </el-form-item>
                <el-form-item prop="password">
                  <el-input
                    v-model="registerForm.password"
                    type="password"
                    placeholder="密码（至少 6 位）"
                    size="large"
                    show-password
                  />
                </el-form-item>
                <el-button
                  type="primary"
                  size="large"
                  class="submit"
                  :loading="loading"
                  @click="doRegister"
                >
                  注册并登录
                </el-button>
              </el-form>
            </el-tab-pane>
          </el-tabs>

          <div class="demo-tip">
            <el-icon><InfoFilled /></el-icon>
            <span>演示账号：<b>demo</b> / <b>123456</b></span>
            <el-button link type="primary" class="fill-btn" @click="fillDemo">填入</el-button>
          </div>
        </div>

        <div class="form-foot">智航助手 · 多 Agent 个人日程规划</div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { InfoFilled, MagicStick } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const route = useRoute()
const auth = useAuthStore()

const tab = ref('login')
const loading = ref(false)
const loginRef = ref()
const registerRef = ref()

const loginForm = reactive({ username: '', password: '' })
const registerForm = reactive({ username: '', nickname: '', password: '' })

const rules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
}

const registerRules = {
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    { min: 3, max: 50, message: '长度 3-50 位', trigger: 'blur' },
  ],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    { min: 6, max: 64, message: '长度 6-64 位', trigger: 'blur' },
  ],
}

function fillDemo() {
  tab.value = 'login'
  loginForm.username = 'demo'
  loginForm.password = '123456'
  ElMessage.success('已填入演示账号')
}

function goNext() {
  const target = typeof route.query.redirect === 'string' ? route.query.redirect : '/dashboard'
  router.replace(target)
}

async function doLogin() {
  const valid = await loginRef.value?.validate().catch(() => false)
  if (!valid) return
  loading.value = true
  try {
    await auth.login(loginForm.username, loginForm.password)
    ElMessage.success('登录成功')
    goNext()
  } catch {
    // 错误提示已经在 http 拦截器里统一弹过了
  } finally {
    loading.value = false
  }
}

async function doRegister() {
  const valid = await registerRef.value?.validate().catch(() => false)
  if (!valid) return
  loading.value = true
  try {
    await auth.register({ ...registerForm })
    ElMessage.success('注册成功')
    goNext()
  } catch {
    // 同上
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  padding: 24px;
  background:
    radial-gradient(900px 520px at 12% 0%, #e7efff, transparent 62%),
    radial-gradient(760px 520px at 100% 100%, #eef2ff, transparent 58%),
    var(--app-bg);
}

.login-shell {
  width: min(1180px, 100%);
  min-height: 640px;
  margin: auto;
  display: grid;
  grid-template-columns: minmax(420px, 1.05fr) minmax(420px, 1fr);
  background: var(--app-surface);
  border: 1px solid var(--app-border);
  border-radius: 24px;
  overflow: hidden;
  box-shadow: 0 26px 70px rgba(16, 24, 40, 0.12);
  animation: login-rise 0.45s ease both;
}

@keyframes login-rise {
  from {
    opacity: 0;
    transform: translateY(12px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

/* ---------------- 左侧品牌区 ---------------- */
.brand-panel {
  position: relative;
  isolation: isolate;
  display: flex;
  flex-direction: column;
  padding: 42px 46px 32px;
  color: #fff;
  background: linear-gradient(155deg, #0b1220 0%, #122544 42%, #1e40af 100%);
  overflow: hidden;
}

.brand-panel::before {
  content: '';
  position: absolute;
  z-index: -1;
  width: 360px;
  height: 360px;
  border-radius: 50%;
  top: -140px;
  right: -120px;
  background: radial-gradient(circle, rgba(96, 165, 250, 0.35), transparent 65%);
}

.brand-panel::after {
  content: '';
  position: absolute;
  z-index: -1;
  width: 420px;
  height: 420px;
  border-radius: 50%;
  left: -160px;
  bottom: -200px;
  background: radial-gradient(circle, rgba(99, 102, 241, 0.3), transparent 65%);
}

.brand-top {
  display: flex;
  align-items: center;
  gap: 10px;
}

.brand-mark {
  width: 36px;
  height: 36px;
  border-radius: 11px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  background: linear-gradient(135deg, #3b82f6, #6366f1);
  box-shadow: 0 8px 20px rgba(59, 130, 246, 0.35);
  flex: none;
}

.brand-name {
  font-size: 17px;
  font-weight: 600;
  letter-spacing: 0.5px;
}

.brand-copy {
  margin-top: 56px;
}

.brand-copy h2 {
  margin: 0;
  font-size: 32px;
  line-height: 1.38;
  font-weight: 600;
  letter-spacing: -0.5px;
}

.brand-copy p {
  margin: 16px 0 0;
  max-width: 340px;
  font-size: 13px;
  line-height: 1.85;
  color: rgba(255, 255, 255, 0.62);
}

.feature-list {
  list-style: none;
  margin: 30px 0 0;
  padding: 0;
  display: grid;
  gap: 13px;
}

.feature-list li {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  font-size: 13px;
  line-height: 1.6;
  color: rgba(255, 255, 255, 0.76);
}

.feature-list li::before {
  content: '✓';
  width: 18px;
  height: 18px;
  flex: none;
  margin-top: 1px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 10px;
  color: #bfdbfe;
  background: rgba(59, 130, 246, 0.22);
  border: 1px solid rgba(147, 197, 253, 0.42);
}

.preview-card {
  margin-top: auto;
  padding: 15px 16px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.13);
  backdrop-filter: blur(10px);
}

.preview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.66);
  margin-bottom: 4px;
}

.preview-tag {
  font-size: 10px;
  padding: 2px 8px;
  border-radius: 999px;
  color: #86efac;
  background: rgba(103, 194, 58, 0.16);
  border: 1px solid rgba(134, 239, 172, 0.3);
}

.preview-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 0;
  font-size: 12px;
  color: rgba(255, 255, 255, 0.85);
  border-bottom: 1px dashed rgba(255, 255, 255, 0.1);
}

.preview-row:last-child {
  border-bottom: none;
}

.preview-time {
  width: 40px;
  flex: none;
  color: rgba(255, 255, 255, 0.45);
  font-variant-numeric: tabular-nums;
}

.preview-bar {
  width: 3px;
  height: 16px;
  border-radius: 999px;
  flex: none;
}

.preview-bar.blue {
  background: #60a5fa;
}

.preview-bar.indigo {
  background: #818cf8;
}

.preview-bar.green {
  background: #4ade80;
}

/* ---------------- 右侧表单区 ---------------- */
.form-panel {
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: 48px clamp(28px, 5vw, 64px);
  background: var(--app-surface);
}

.login-card {
  width: 100%;
  max-width: 380px;
  margin: 0 auto;
}

.mobile-brand {
  display: none;
  align-items: center;
  gap: 9px;
  margin-bottom: 26px;
}

.mobile-brand .brand-mark {
  width: 32px;
  height: 32px;
  border-radius: 10px;
}

.mobile-brand .brand-name {
  color: var(--app-text);
}

.head h1 {
  margin: 0;
  font-size: 26px;
  font-weight: 650;
  letter-spacing: -0.3px;
  color: var(--app-text);
}

.sub {
  margin: 8px 0 22px;
  font-size: 13px;
  color: var(--app-text-secondary);
}

.login-card :deep(.el-tabs__header) {
  margin-bottom: 20px;
}

.login-card :deep(.el-tabs__nav-wrap::after) {
  height: 1px;
  background: var(--app-border-soft);
}

.login-card :deep(.el-tabs__item) {
  height: 40px;
  font-size: 14px;
  color: var(--app-text-secondary);
}

.login-card :deep(.el-tabs__item.is-active) {
  color: var(--app-primary);
  font-weight: 600;
}

.login-card :deep(.el-tabs__active-bar) {
  height: 2px;
  border-radius: 2px;
}

.login-card :deep(.el-form-item) {
  margin-bottom: 18px;
}

.login-card :deep(.el-input__wrapper) {
  border-radius: 10px;
  padding: 4px 12px;
  box-shadow: 0 0 0 1px var(--app-border) inset;
}

.login-card :deep(.el-input__wrapper.is-focus) {
  box-shadow:
    0 0 0 1px var(--app-primary) inset,
    0 0 0 3px rgba(37, 99, 235, 0.08);
}

.submit {
  width: 100%;
  height: 44px;
  margin-top: 6px;
  border-radius: 10px;
  font-size: 15px;
  font-weight: 600;
}

.demo-tip {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 22px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--app-border-soft);
  background: var(--app-surface-soft);
  font-size: 12px;
  color: var(--app-text-secondary);
}

.demo-tip b {
  color: var(--app-text);
  font-weight: 600;
}

.fill-btn {
  margin-left: auto;
  font-size: 12px;
}

.form-foot {
  margin-top: 28px;
  text-align: center;
  font-size: 11px;
  color: var(--app-text-muted);
}

@media (max-width: 980px) {
  .login-page {
    padding: 0;
  }

  .login-shell {
    grid-template-columns: 1fr;
    width: min(560px, 100%);
    min-height: 0;
    border-radius: 20px;
  }

  .brand-panel {
    display: none;
  }

  .form-panel {
    padding: 40px 28px;
  }

  .mobile-brand {
    display: flex;
  }
}

@media (max-width: 560px) {
  .login-page {
    align-items: stretch;
  }

  .login-shell {
    width: 100%;
    min-height: 100vh;
    border: none;
    border-radius: 0;
    box-shadow: none;
  }

  .form-panel {
    justify-content: flex-start;
    padding: 32px 22px;
  }
}

@media (max-height: 760px) and (min-width: 981px) {
  .login-shell {
    min-height: 560px;
  }

  .brand-copy {
    margin-top: 40px;
  }

  .preview-card {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .login-shell {
    animation: none;
  }
}
</style>
