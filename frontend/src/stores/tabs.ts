import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

export type AppTab = {
  path: string
  title: string
}

export const useTabsStore = defineStore('tabs', () => {
  const tabs = ref<AppTab[]>([{ path: '/home', title: '首页' }])
  const activePath = ref('/home')

  const list = computed(() => tabs.value)

  function openTab(path: string, title: string) {
    const p = path.split('?')[0]
    if (!tabs.value.some((t) => t.path === p)) {
      tabs.value.push({ path: p, title: title || p })
    } else {
      const hit = tabs.value.find((t) => t.path === p)
      if (hit && title) hit.title = title
    }
    activePath.value = p
  }

  function closeTab(path: string) {
    const p = path.split('?')[0]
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
    const p = path.split('?')[0]
    tabs.value = tabs.value.filter((t) => t.path === '/home' || t.path === p)
    activePath.value = p
  }

  function closeAll() {
    tabs.value = [{ path: '/home', title: '首页' }]
    activePath.value = '/home'
  }

  return { tabs, activePath, list, openTab, closeTab, closeOthers, closeAll }
})
