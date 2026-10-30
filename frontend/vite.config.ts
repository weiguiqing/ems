import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { resolve } from 'path'

export default defineConfig({
  plugins: [vue()],
  define: {
    __EMS_BUILD_AT__: JSON.stringify(new Date().toISOString()),
  },
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src'),
    },
  },
  server: {
    port: 5173,
    // 本机权威后端 :8888（start_local_windows.ps1）；npm run dev 走此代理
    proxy: {
      '/api': 'http://127.0.0.1:8888',
      '/static': 'http://127.0.0.1:8888',
      '/assets': 'http://127.0.0.1:8888',
      '/classic': 'http://127.0.0.1:8888',
    },
  },
  build: {
    outDir: resolve(__dirname, '../backend/static/vue'),
    emptyOutDir: true,
    // Android 11 / 海康 PDA Chrome 兼容（避免过新语法导致白屏）
    target: 'es2019',
    cssTarget: 'chrome80',
  },
})
