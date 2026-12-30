import axios from 'axios'
import { ElMessage } from 'element-plus'

/**
 * 全局 axios 实例。
 * 做了两件事：
 * 1. 自动带上登录 token；
 * 2. 把后端 {code, message, data} 的"信封"拆掉，业务代码直接拿到 data。
 *    所以调用方写 `const tasks = await listTasks()`，而不是 `res.data.data.tasks`。
 */
const http = axios.create({
  baseURL: '/api',
  timeout: 20000,
})

http.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

http.interceptors.response.use(
  (response) => {
    const body = response.data
    if (body && body.code === 0) {
      return body.data
    }
    const message = body?.message || '请求失败'
    ElMessage.error(message)
    return Promise.reject(new Error(message))
  },
  (error) => {
    const status = error.response?.status
    const message = error.response?.data?.message || error.message || '网络异常'
    if (status === 401) {
      // token 过期或没登录：清掉本地状态，回到登录页
      localStorage.removeItem('token')
      if (!window.location.pathname.startsWith('/login')) {
        window.location.href = '/login'
      }
    }
    ElMessage.error(message)
    return Promise.reject(error)
  },
)

export default http
