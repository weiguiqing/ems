import { nextTick, ref, watch, type Ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { fetchSalesOrder } from '@/api/sales'

type Opts = {
  /** 清空搜索时一并从 URL 去掉的参数 */
  clearKeys?: string[]
  /** 无 q 仅有 so_id 时，是否把销售单号填进输入框（深链一次） */
  seedFromSoId?: boolean
}

/**
 * 搜索框与 URL 的最优同步：
 * - 深链（带 q / so_id）可自动填一次
 * - 输入框是用户意图唯一入口；清空/查询用 replace 跟手改 URL
 * - 避免 watch(route) 把旧单号反复盖回输入框
 *
 * 【杜绝刷新闭环】硬约定：
 * 1. syncRouteFromInput / 任何主动写回 URL 的调用方，自己负责随后的 load
 * 2. 路由 watch 里若 isSyncingFromInput() 为 true，必须直接 return，禁止再 load
 * 3. 深链定位（focusXxx）禁止再调会触发 focus 的全量 load，最多静默拉数且不再写 URL
 */
export function useSyncedSearchQuery(opts?: Opts) {
  const route = useRoute()
  const router = useRouter()
  const clearKeys = opts?.clearKeys ?? ['so_id', 'keyword', 'highlight']
  const seedFromSoId = opts?.seedFromSoId !== false

  const q: Ref<string> = ref(String(route.query.q || '').trim())
  /** 正在由输入框写回 URL，忽略随之触发的 route watch */
  let syncingFromInput = false
  let syncEpoch = 0

  function queryWithoutSearch(base: Record<string, unknown> = {}) {
    const next: Record<string, unknown> = { ...base }
    delete next.q
    for (const k of clearKeys) delete next[k]
    return next
  }

  async function syncRouteFromInput() {
    const qq = q.value.trim()
    const cur: Record<string, unknown> = { ...route.query }
    const next = qq
      ? { ...cur, q: qq }
      : queryWithoutSearch(cur)

    const sameQ = String(route.query.q || '').trim() === qq
    const extraGone =
      qq ||
      clearKeys.every((k) => route.query[k] == null || route.query[k] === '')
    if (sameQ && (qq || extraGone)) {
      // 无 q 时仍可能残留 so_id
      if (!qq) {
        const still = clearKeys.some((k) => route.query[k] != null && route.query[k] !== '')
        if (!still) return
      } else {
        return
      }
    }

    const epoch = ++syncEpoch
    syncingFromInput = true
    try {
      await router.replace({ query: next as any })
      // 等路由 watch 刷完再放行，避免微任务过早清旗导致二次 load
      await nextTick()
      await nextTick()
    } finally {
      if (epoch === syncEpoch) syncingFromInput = false
    }
  }

  async function seedFromRoute() {
    if (syncingFromInput) return
    const qq = String(route.query.q || '').trim()
    if (qq) {
      if (q.value !== qq) q.value = qq
      return
    }
    const sid = Number(route.query.so_id || 0)
    if (seedFromSoId && sid > 0) {
      try {
        const so = await fetchSalesOrder(sid)
        const no = (so.external_po_no || so.so_no || '').trim()
        if (no && q.value !== no) q.value = no
      } catch {
        /* 忽略 */
      }
      return
    }
    // 干净入口（无深链）：清掉 keep-alive 残留关键字
    if (q.value) q.value = ''
  }

  /** 首屏：等 so_id→单号补全后再拉列表，避免与 usePageReload 抢跑 */
  let initialSeedDone = false
  const initialSeedPromise = (async () => {
    try {
      await seedFromRoute()
    } finally {
      initialSeedDone = true
    }
  })()

  async function ensureInitialSeed() {
    if (initialSeedDone) return
    await initialSeedPromise
  }

  function isSyncingFromInput() {
    return syncingFromInput
  }

  /** 任意写回 query（如清掉 pick=1），期间路由 watch 必须跳过 */
  async function replaceQuerySilent(query: Record<string, unknown>) {
    const epoch = ++syncEpoch
    syncingFromInput = true
    try {
      await router.replace({ query: query as any })
      await nextTick()
      await nextTick()
    } finally {
      if (epoch === syncEpoch) syncingFromInput = false
    }
  }

  /**
   * 监听深链搜索参数：写回 URL 的那一次直接跳过（调用方已 load）。
   * 页面自定义 watch 也应遵循同一规则：if (isSyncingFromInput()) return
   */
  function watchRouteSearch(onAfter: () => void) {
    watch(
      () => [route.query.q, route.query.so_id, ...clearKeys.map((k) => route.query[k])] as const,
      async () => {
        if (syncingFromInput) return
        await seedFromRoute()
        onAfter()
      },
    )
  }

  return {
    q,
    syncRouteFromInput,
    replaceQuerySilent,
    seedFromRoute,
    ensureInitialSeed,
    isSyncingFromInput,
    watchRouteSearch,
  }
}
