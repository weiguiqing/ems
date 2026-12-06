import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

export type AppTab = {
  path: string
  title: string
}

/** 这些业务 query 必须进页签 identity，否则同 path 会互相覆盖 */
const TAB_QUERY_KEYS: Record<string, string[]> = {
  '/production/fg-receipt': ['category'],
  '/warehouse/finished-goods': ['category'],
  '/warehouse/line-side': ['bin', 'tab'],
  '/sales/orders/board': [],
  // 工序扫码：点回页签必须还原 station + 单号，否则会被当成直开踢回订单进度
  // 同料多行：line_key/qty 必须进页签 identity，否则 234/729 会互相覆盖
  '/production/stations': [
    'station',
    'so_id',
    'q',
    'purchase_no',
    'model',
    'line_key',
    'qty',
    'batch_pur_qty',
  ],
}

export function tabIdentity(rawPath: string): string {
  const full = (rawPath || '').trim() || '/home'
  const qIdx = full.indexOf('?')
  const pathname = (qIdx >= 0 ? full.slice(0, qIdx) : full).split('#')[0] || '/home'
  const search = qIdx >= 0 ? full.slice(qIdx + 1) : ''
  const keys = TAB_QUERY_KEYS[pathname]
  if (!keys || !keys.length) return pathname
  const params = new URLSearchParams(search)
  const parts: string[] = []
  for (const k of keys) {
    const v = (params.get(k) || '').trim()
    if (v) parts.push(`${k}=${encodeURIComponent(v)}`)
  }
  return parts.length ? `${pathname}?${parts.join('&')}` : pathname
}

export const useTabsStore = defineStore('tabs', () => {
  const tabs = ref<AppTab[]>([{ path: '/home', title: '首页' }])
  const activePath = ref('/home')

  const list = computed(() => tabs.value)

  function openTab(path: string, title: string) {
    const p = tabIdentity(path)
    if (!tabs.value.some((t) => t.path === p)) {
      tabs.value.push({ path: p, title: title || p })
    } else {
      const hit = tabs.value.find((t) => t.path === p)
      if (hit && title) hit.title = title
    }
    activePath.value = p
  }

  function closeTab(path: string) {
    const p = tabIdentity(path)
    if (p === '/home') return
    const idx = tabs.value.findIndex((t) => t.path === p)
    if (idx < 0) return
    tabs.value.splice(idx, 1)
    if (activePath.value === p) {
      const next = tabs.value[Math.max(0, idx - 1)] || tabs.value[0]
      activePath.value = next.path
      return next.path
    }
    return activePath.value
  }

  function closeOthers(path: string) {
    const p = tabIdentity(path)
    tabs.value = tabs.value.filter((t) => t.path === '/home' || t.path === p)
    activePath.value = p
  }

  function closeAll() {
    tabs.value = [{ path: '/home', title: '首页' }]
    activePath.value = '/home'
  }

  return { tabs, activePath, list, openTab, closeTab, closeOthers, closeAll }
})
