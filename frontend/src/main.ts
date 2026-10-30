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
import './styles/global.css'
import './styles/erp-theme.css'

const app = createApp(App)
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}
app.config.errorHandler = (err, _instance, info) => {
  console.error('[EMS]', info, err)
  const msg = err instanceof Error ? err.message : String(err || '页面异常')
  ElMessage.error(msg.slice(0, 160) || '页面异常，请刷新重试')
}
app.use(createPinia())
app.use(router)
app.use(ElementPlus, { locale: zhCn })
// 覆盖 ElTable / ElTableColumn：全局表头筛选·排序（须在 ElementPlus 之后）
installEmsTableEnhance(app)
app.mount('#app')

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
