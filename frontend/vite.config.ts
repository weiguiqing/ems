import { defineConfig, type Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'
import { resolve } from 'path'
import { writeFileSync, mkdirSync } from 'fs'

/** 每次构建唯一；写入 build.json，供 /api/health.frontend_build 与前端守卫对齐 */
function makeBuildTag() {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `align-${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`
}

function emsBuildTagPlugin(tag: string, builtAt: string): Plugin {
  const outFile = resolve(__dirname, '../backend/static/vue/build.json')
  return {
    name: 'ems-build-tag',
    closeBundle() {
      mkdirSync(resolve(__dirname, '../backend/static/vue'), { recursive: true })
      writeFileSync(outFile, JSON.stringify({ tag, at: builtAt }, null, 0), 'utf-8')
    },
  }
}

const EMS_BUILD_TAG = makeBuildTag()
const EMS_BUILD_AT = new Date().toISOString()

export default defineConfig({
  plugins: [vue(), emsBuildTagPlugin(EMS_BUILD_TAG, EMS_BUILD_AT)],
  define: {
    __EMS_BUILD_TAG__: JSON.stringify(EMS_BUILD_TAG),
    __EMS_BUILD_AT__: JSON.stringify(EMS_BUILD_AT),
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
