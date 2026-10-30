<template>
  <el-container class="kgw-layout">
    <!-- 一级图标栏（对齐库管王） -->
    <aside class="kgw-rail" :class="{ 'is-mobile-hidden': isMobile && !drawerOpen }">
      <div class="kgw-logo" @click="goHome">
        <img :src="logoUrl" alt="景立创" />
      </div>
      <nav class="kgw-rail-nav">
        <button
          v-for="m in visibleMenu"
          :key="m.key"
          type="button"
          class="kgw-rail-item"
          :class="{ active: activeTopKey === m.key }"
          @click="onSelectTop(m)"
        >
          <span class="kgw-rail-ico" v-html="iconSvg(m.icon)" />
          <span class="kgw-rail-txt">{{ m.title }}</span>
        </button>
      </nav>
      <button type="button" class="kgw-rail-collapse" @click="subOpen = !subOpen">
        {{ subOpen ? '‹ 折叠' : '展开 ›' }}
      </button>
    </aside>

    <!-- 二级菜单面板 -->
    <aside v-show="subOpen && activeTop && !isMobile" class="kgw-sub">
      <div class="kgw-sub-title">{{ activeTop?.title }}</div>
      <template v-for="(group, gi) in subGroups" :key="gi">
        <div class="kgw-sub-group">{{ group.name }}</div>
        <button
          v-for="child in group.items"
          :key="child.key"
          type="button"
          class="kgw-sub-item"
          :class="{ active: isChildActive(child) }"
          @mouseenter="prefetchPath(child.path)"
          @click="openPage(child)"
        >
          {{ child.title }}
          <el-tag v-if="child.comingSoon" size="small" type="info" effect="plain" class="soon">待完善</el-tag>
        </button>
      </template>
    </aside>

    <el-drawer v-model="drawerOpen" direction="ltr" size="82%" :with-header="false" class="kgw-drawer">
      <div class="kgw-drawer-body">
        <div v-for="m in visibleMenu" :key="m.key" class="kgw-drawer-block">
          <div class="kgw-sub-group">{{ m.title }}</div>
          <button
            v-for="child in m.children || []"
            :key="child.key"
            type="button"
            class="kgw-sub-item"
            @mouseenter="prefetchPath(child.path)"
            @click="openPage(child); drawerOpen = false"
          >
            {{ child.title }}
          </button>
        </div>
      </div>
    </el-drawer>

    <el-container class="kgw-main-wrap">
      <header class="kgw-top">
        <div class="kgw-top-row">
          <el-button v-if="isMobile" text class="kgw-menu-btn" @click="drawerOpen = true">菜单</el-button>
          <div class="kgw-company">惠州市景立创科技有限公司</div>
          <div class="kgw-top-right">
            <span class="kgw-user">{{ userLabel }}</span>
            <el-button type="danger" plain size="small" @click="onLogout">退出</el-button>
          </div>
        </div>
        <div class="kgw-tabs">
          <button type="button" class="kgw-tab-nav" title="刷新" @click="reloadPage">↻</button>
          <div class="kgw-tab-list">
            <div
              v-for="t in tabs.list"
              :key="t.path"
              class="kgw-tab"
              :class="{ active: t.path === tabs.activePath }"
              @click="activateTab(t.path)"
              @contextmenu.prevent="onTabCtx(t.path, $event)"
            >
              <span>{{ t.title }}</span>
              <i v-if="t.path !== '/home'" class="kgw-tab-x" @click.stop="closeOne(t.path)">×</i>
            </div>
          </div>
          <el-dropdown trigger="click" @command="onTabCommand">
            <button type="button" class="kgw-tab-nav">▾</button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="refresh">刷新</el-dropdown-item>
                <el-dropdown-item command="close">关闭</el-dropdown-item>
                <el-dropdown-item command="others">关闭其它</el-dropdown-item>
                <el-dropdown-item command="all">关闭所有</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <el-main class="kgw-content">
        <router-view v-slot="{ Component, route: r }">
          <keep-alive :max="12">
            <component :is="Component" :key="pageInstanceKey(r.path)" />
          </keep-alive>
        </router-view>
      </el-main>
    </el-container>
    <!-- 景立创智能助手暂时隐藏，需要时恢复 <BoardSpiritMascot /> -->
  </el-container>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useTabsStore } from '@/stores/tabs'
import { canAccessMenu, filterMenu, findMenuByPath, findTopByPath, menuTree, type MenuItem } from '@/menu'
import { emitEmsDataChanged, startEmsLiveReload } from '@/composables/useEmsDataSync'
import logoUrl from '@/assets/logo.png'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const tabs = useTabsStore()

const drawerOpen = ref(false)
const isMobile = ref(false)
const subOpen = ref(true)
const activeTopKey = ref('flow-biz')
/** 标签栏刷新： bump 后重挂载当前页，保证一定重新拉数 */
const pageReloadSeq = reactive<Record<string, number>>({})

function pageInstanceKey(path: string) {
  return `${path}::${pageReloadSeq[path] || 0}`
}

function syncMobile() {
  isMobile.value = window.matchMedia('(max-width: 860px)').matches
  if (!isMobile.value) drawerOpen.value = false
}

const visibleMenu = computed(() => filterMenu(menuTree, auth.user))
const activeTop = computed(() => visibleMenu.value.find((m) => m.key === activeTopKey.value) || null)

const subGroups = computed(() => {
  const children = activeTop.value?.children || []
  const map = new Map<string, MenuItem[]>()
  for (const c of children) {
    const g = c.group || '功能'
    if (!map.has(g)) map.set(g, [])
    map.get(g)!.push(c)
  }
  return Array.from(map.entries()).map(([name, items]) => ({ name, items }))
})

const userLabel = computed(() => {
  const u = auth.user
  if (!u) return ''
  const name = (u.display_name || '').trim()
  const account = (u.username || '').trim()
  if (name && account && name !== account) return `${name}（${account}）`
  return name || account
})

function iconSvg(name?: string | object) {
  const n = String(name || 'docs')
  const icons: Record<string, string> = {
    docs: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M8 4h8v16H8z"/><path d="M10 8h4M10 12h4M10 16h3"/></svg>`,
    sales: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 7h16l-2 10H6L4 7z"/><path d="M9 7V5a3 3 0 016 0v2"/></svg>`,
    engineering: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M14.7 6.3a4 4 0 015 5l-8.4 8.4a2 2 0 01-1.2.6H6v-4.1a2 2 0 01.6-1.2l8.1-8.7z"/><path d="M12 8l4 4"/></svg>`,
    pmc: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="4" y="5" width="16" height="15" rx="1.5"/><path d="M8 3v4M16 3v4M4 10h16"/><path d="M8 14h3M13 14h3M8 17h8"/></svg>`,
    agent: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="12" cy="8" r="3"/><path d="M5 20c1.5-3.5 4-5 7-5s5.5 1.5 7 5"/><path d="M19 4l1.5 1.5L19 7M5 4L3.5 5.5 5 7"/></svg>`,
    stock: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="4" y="4" width="7" height="7"/><rect x="13" y="4" width="7" height="7"/><rect x="4" y="13" width="7" height="7"/><rect x="13" y="13" width="7" height="7"/></svg>`,
    produce: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M5 8h14M5 12h14M5 16h10"/></svg>`,
    track: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 12h10"/><path d="M14 8l4 4-4 4"/><circle cx="6" cy="12" r="2"/></svg>`,
    quality: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6l7-3z"/><path d="M9 12l2 2 4-4"/></svg>`,
    hr: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="9" cy="8" r="3"/><circle cx="17" cy="9" r="2.2"/><path d="M3.5 19c1.2-3 3.2-4.5 5.5-4.5S13.3 16 14.5 19"/><path d="M15 14.2c1.5.2 2.9 1.2 3.8 3.3"/></svg>`,
    settings: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="12" cy="12" r="3"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4"/></svg>`,
  }
  return icons[n] || icons.docs
}

function isChildActive(child: MenuItem) {
  const raw = child.path || ''
  const path = raw.split('?')[0]
  if (!path || route.path !== path) return false
  const search = raw.includes('?') ? raw.slice(raw.indexOf('?') + 1) : ''
  if (!search) return !route.query.station
  const want = new URLSearchParams(search)
  for (const [k, v] of want.entries()) {
    if (String(route.query[k] ?? '') !== v) return false
  }
  return true
}

function onSelectTop(m: MenuItem) {
  activeTopKey.value = m.key
  subOpen.value = true
  if (isMobile.value) drawerOpen.value = true
  // 仅一个子页时直接打开
  const kids = (m.children || []).filter((c) => !c.menuHidden && canAccessMenu(c, auth.user))
  if (kids.length === 1 && kids[0].path) {
    openPage(kids[0])
    if (isMobile.value) drawerOpen.value = false
  }
}

function openPage(child: MenuItem) {
  if (!child.path) return
  const title = child.title
  tabs.openTab(child.path, title)
  router.push(child.path)
}

/** 悬停菜单时预拉懒加载 chunk，点开少等白屏 */
const prefetched = new Set<string>()
function prefetchPath(raw?: string) {
  if (!raw) return
  const path = raw.split('?')[0]
  if (!path || prefetched.has(path)) return
  prefetched.add(path)
  try {
    const resolved = router.resolve(path)
    for (const rec of resolved.matched) {
      const comp = rec.components?.default
      if (typeof comp === 'function') {
        void (comp as () => Promise<unknown>)().catch(() => {
          prefetched.delete(path)
        })
      }
    }
  } catch {
    prefetched.delete(path)
  }
}

function goHome() {
  tabs.openTab('/home', '首页')
  router.push('/home')
}

function activateTab(path: string) {
  tabs.activePath = path
  router.push(path)
}

function closeOne(path: string) {
  const next = tabs.closeTab(path)
  if (next) router.push(next)
}

function onTabCommand(cmd: string) {
  if (cmd === 'refresh') reloadPage()
  else if (cmd === 'close') {
    const next = tabs.closeTab(tabs.activePath)
    if (next) router.push(next)
  } else if (cmd === 'others') {
    tabs.closeOthers(tabs.activePath)
  } else if (cmd === 'all') {
    tabs.closeAll()
    router.push('/home')
  }
}

function onTabCtx(_path: string, _e: MouseEvent) {
  /* 预留右键菜单 */
}

function reloadPage() {
  const path = route.path
  pageReloadSeq[path] = (pageReloadSeq[path] || 0) + 1
  emitEmsDataChanged({ source: 'tab-refresh', force: true })
  ElMessage.success('已刷新')
}

function syncFromRoute() {
  const p = route.path
  let title = String(route.meta.title || '页面')
  const top = findTopByPath(p)
  const hit = top?.children?.find((c) => {
    if (!c.path) return false
    const path = c.path.split('?')[0]
    if (path !== p) return false
    const search = c.path.includes('?') ? c.path.slice(c.path.indexOf('?') + 1) : ''
    if (!search) return !route.query.station
    const want = new URLSearchParams(search)
    for (const [k, v] of want.entries()) {
      if (String(route.query[k] ?? '') !== v) return false
    }
    return true
  })
  if (hit?.title) title = hit.title
  if (p === '/home') {
    tabs.openTab('/home', '首页')
  } else {
    tabs.openTab(p, title)
  }
  if (top) activeTopKey.value = top.key
}

function onLogout() {
  auth.logout()
  router.push({ name: 'login' })
}

watch(() => route.fullPath, syncFromRoute, { immediate: true })

const liveStop = ref<(() => void) | null>(null)

onMounted(() => {
  syncMobile()
  window.addEventListener('resize', syncMobile)
  liveStop.value = startEmsLiveReload()
  // 首屏空闲时预热常用模块 chunk
  const warm = () => {
    for (const p of [
      '/home',
      '/sales/orders',
      '/sales/orders/board',
      '/production/orders',
      '/orders',
      '/master/goods',
      '/purchase/orders',
    ]) {
      prefetchPath(p)
    }
  }
  const ric = (window as Window & { requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number })
    .requestIdleCallback
  if (typeof ric === 'function') ric(warm, { timeout: 2500 })
  else window.setTimeout(warm, 800)
})
onUnmounted(() => {
  window.removeEventListener('resize', syncMobile)
  liveStop.value?.()
  liveStop.value = null
})
</script>
