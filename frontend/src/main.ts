import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import { ElMessage } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'

import App from './App.vue'
import router from './router'
import { installEmsTableEnhance } from './plugins/emsTableEnhance'
import { installEnterNextRow } from './plugins/enterNextRow'
import { startEmsBuildGuard } from './utils/emsBuildGuard'
import './styles/global.css'
import './styles/erp-theme.css'

const app = createApp(App)
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}
app.config.errorHandler = (err, _instance, info) => {
  console.error('[EMS]', info, err)
  const raw = err instanceof Error ? err.message : String(err || '页面异常')
  // 同事常见：浏览器仍缓存旧前端，点编码跳转工艺流程图时路由未注册
  const msg = /No match found for location/i.test(raw)
    ? '页面版本过旧，请按 Ctrl+F5 强制刷新后再点编码跳转'
    : raw
  ElMessage.error(msg.slice(0, 160) || '页面异常，请刷新重试')
}
app.use(createPinia())
app.use(router)
app.use(ElementPlus, { locale: zhCn })
// 覆盖 ElTable / ElTableColumn：全局表头筛选·排序（须在 ElementPlus 之后）
installEmsTableEnhance(app)
// 表格行内 Enter → 下一行同列输入（全系统）
installEnterNextRow(app)
app.mount('#app')
startEmsBuildGuard()

function hideBoot() {
  try {
    ;(window as unknown as { __emsHideBoot?: () => void }).__emsHideBoot?.()
    window.dispatchEvent(new Event('ems-app-ready'))
  } catch {
    /* ignore */
  }
}
router.isReady().then(hideBoot).catch(hideBoot)
// 兜底：挂载后尽快去掉启动层，避免 PDA 上长时间灰屏/白屏
queueMicrotask(hideBoot)
setTimeout(hideBoot, 80)
