import { defineStore } from 'pinia'
import { ref } from 'vue'

import { fetchMe, login as loginApi, register as registerApi } from '@/api'

/**
 * 登录态。
 * token 放 localStorage（刷新页面还在），user 每次进页面从 /auth/me 拉一次，
 * 这样后端改了昵称前端不用重新登录也能看到。
 */
export const useAuthStore = defineStore('auth', () => {
  const token = ref(localStorage.getItem('token') || '')
  const user = ref(null)
  const preferences = ref(null)
  const loaded = ref(false)

  function applyToken(payload) {
    token.value = payload.access_token
    user.value = payload.user
    localStorage.setItem('token', payload.access_token)
  }

  async function login(username, password) {
    const payload = await loginApi({ username, password })
    applyToken(payload)
    return payload
  }

  async function register(form) {
    const payload = await registerApi(form)
    applyToken(payload)
    return payload
  }

  async function loadMe() {
    if (!token.value) return null
    const data = await fetchMe()
    user.value = data.user
    preferences.value = data.preferences
    loaded.value = true
    return data
  }

  function logout() {
    token.value = ''
    user.value = null
    preferences.value = null
    loaded.value = false
    localStorage.removeItem('token')
  }

  return { token, user, preferences, loaded, login, register, loadMe, logout }
})
