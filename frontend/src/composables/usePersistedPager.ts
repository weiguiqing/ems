import { nextTick, onActivated, onMounted, ref, watch, type Ref } from 'vue'

type PagerSaved = { page?: number; pageSize?: number }

/**
 * 列表分页记忆：刷新/重挂/切回页签后仍停在当前页，不回到第 1 页。
 * 查询/重置请自行 page.value = 1，或 resetPage()。
 *
 * 注意：模板请用 :current-page / :page-size（单向），不要用 v-model。
 * Element Plus 在 total=0 或重挂时会通过 @current-change 把页码打回 1；
 * 请用 applyCurrentPage() 接分页事件，不要直接 page.value = p。
 */
export function usePersistedPager(opts: {
  /** 唯一键，如 orders.list / sales.board */
  key: string
  defaultPage?: number
  defaultPageSize?: number
  storage?: Storage
}) {
  const store =
    opts.storage ||
    (typeof localStorage !== 'undefined'
      ? localStorage
      : typeof sessionStorage !== 'undefined'
        ? sessionStorage
        : undefined)
  const storageKey = `ems.pager.${opts.key}`

  function readSaved(): PagerSaved {
    try {
      const raw =
        store?.getItem(storageKey) ||
        (typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(storageKey) : null)
      if (raw) return JSON.parse(raw) as PagerSaved
    } catch {
      /* ignore */
    }
    return {}
  }

  let saved = readSaved()
  const restoredPage = Math.max(1, Number(saved.page) || opts.defaultPage || 1)
  const restoredSize = Math.max(1, Number(saved.pageSize) || opts.defaultPageSize || 50)

  const page: Ref<number> = ref(restoredPage)
  const pageSize: Ref<number> = ref(restoredSize)

  let persistEnabled = false
  /** 挂载/激活后短时内拦截 EP 假回第 1 页 */
  let bootGuardUntil = 0
  let lastGoodPage = restoredPage

  function armBootGuard(ms = 2500) {
    bootGuardUntil = Date.now() + ms
  }

  function rememberedPage(): number {
    const cur = readSaved()
    return Math.max(1, Number(cur.page) || lastGoodPage || restoredPage || 1)
  }

  function persist() {
    if (!persistEnabled) return
    try {
      const payload = JSON.stringify({ page: page.value, pageSize: pageSize.value })
      store?.setItem(storageKey, payload)
      if (typeof sessionStorage !== 'undefined' && store !== sessionStorage) {
        sessionStorage.removeItem(storageKey)
      }
    } catch {
      /* quota / private mode */
    }
  }

  function reassertRestored() {
    const want = rememberedPage()
    if (want > 1 && page.value === 1) {
      page.value = want
      return true
    }
    return false
  }

  watch(page, (p) => {
    if (!persistEnabled) {
      reassertRestored()
      return
    }
    if (p === 1 && Date.now() < bootGuardUntil) {
      const want = rememberedPage()
      if (want > 1) {
        page.value = want
        return
      }
    }
    if (p > 1) lastGoodPage = p
    persist()
  })

  watch(pageSize, () => {
    if (!persistEnabled) return
    persist()
  })

  onMounted(() => {
    armBootGuard()
    void nextTick(() => {
      reassertRestored()
      void nextTick(() => {
        reassertRestored()
        persistEnabled = true
        persist()
      })
    })
  })

  onActivated(() => {
    // 切回页签时 EP 可能再钳一次；从 storage 拉回，避免假回第 1 页后落盘
    armBootGuard(2000)
    void nextTick(() => {
      reassertRestored()
    })
  })

  function resetPage() {
    bootGuardUntil = 0
    lastGoodPage = 1
    page.value = 1
  }

  /**
   * 分页器 @current-change：过滤挂载/激活期假回第 1 页。
   * @returns 是否接受了页码变化（调用方仅在 true 时重新拉列表）
   */
  function applyCurrentPage(p: number): boolean {
    const next = Math.max(1, Number(p) || 1)
    if (next === page.value) return false
    if (next === 1 && page.value > 1 && Date.now() < bootGuardUntil) {
      return false
    }
    bootGuardUntil = 0
    page.value = next
    if (next > 1) lastGoodPage = next
    return true
  }

  /** 列表 total 就绪后：页码超出末页时收回 */
  function clampToTotal(total: number) {
    const size = Math.max(1, Number(pageSize.value) || 1)
    const maxPage = Math.max(1, Math.ceil(Math.max(0, Number(total) || 0) / size))
    if (page.value > maxPage) {
      bootGuardUntil = 0
      page.value = maxPage
    }
  }

  /**
   * 仅用户改每页条数时回第 1 页；挂载误触 size-change 不打回。
   * 返回是否真的改了 pageSize。
   */
  function applyPageSize(newSize: number): boolean {
    const n = Math.max(1, Number(newSize) || pageSize.value)
    if (n === pageSize.value) return false
    bootGuardUntil = 0
    pageSize.value = n
    lastGoodPage = 1
    page.value = 1
    return true
  }

  return {
    page,
    pageSize,
    resetPage,
    clampToTotal,
    applyPageSize,
    applyCurrentPage,
    restoredPage,
  }
}
