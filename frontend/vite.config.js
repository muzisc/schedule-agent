import { fileURLToPath, URL } from 'node:url'

import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// 开发时把 /api 转发到本地后端，前端就不用处理跨域和端口
export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    // 显式绑 IPv4：Node 22+ 的 localhost 可能只解析到 ::1，
    // 那样 127.0.0.1:5173 会连不上，演示时容易踩坑。
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    rollupOptions: {
      output: {
        // 把不常变的依赖拆成独立 chunk：改业务代码时浏览器还能复用缓存，
        // 也不用每次重新下载整包 Element Plus。
        manualChunks: {
          'vue-vendor': ['vue', 'vue-router', 'pinia'],
          'element-plus': ['element-plus', '@element-plus/icons-vue'],
          'http-vendor': ['axios'],
        },
      },
    },
  },
})
