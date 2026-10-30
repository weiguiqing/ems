import { onActivated, onDeactivated, onMounted, onUnmounted } from 'vue'

export type EmsDataChangeDetail = {
  /** 粗粒度域：sales / planning / production / warehouse / shipping / finance / orders / all */
  scope?: string
  soId?: number
  moId?: number
  source?: string
  /** 标签栏刷新等：页面应强制重拉，不要因抽屉/展开而跳过 */
  force?: boolean
}

const EVENT = 'ems:data-changed'
const CHANNEL = 'ems-data-changed'

let channel: BroadcastChannel | null = null
function getChannel(): BroadcastChannel | null {
  if (typeof window === 'undefined' || typeof BroadcastChannel === 'undefined') return null
  if (!channel) {
    try {
      channel = new BroadcastChannel(CHANNEL)
    } catch {
      channel = null
    }
  }
  return channel
}

/** 业务写操作成功后显式广播（本页 + 其它标签）。不要在纯查询/智能分析里调。 */
export function emitEmsDataChanged(detail: EmsDataChangeDetail = {}) {
  if (typeof window === 'undefined') return
  window.dispatchEvent(new CustomEvent(EVENT, { detail }))
  try {
    getChannel()?.postMessage(detail)
  } catch {
    /* 忽略 */
  }
}

/**
 * 订阅全站数据变更。默认 300ms 防抖。
 * keep-alive 后台页默认不拉数，切回来时由 usePageReload.onActivated 补拉。
 */
export function useEmsDataSync(
  onChange: (detail: EmsDataChangeDetail) => void | Promise<void>,
  match?: (detail: EmsDataChangeDetail) => boolean,
  opts?: { debounceMs?: number; whenActive?: boolean },
) {
  const debounceMs = opts?.debounceMs ?? 300
  const whenActive = opts?.whenActive !== false
  let timer: number | null = null
  let pending: EmsDataChangeDetail | null = null
  let running = false
  let active = true

  function flush() {
    timer = null
    const detail = pending || {}
    pending = null
    if (running) return
    running = true
    Promise.resolve(onChange(detail)).finally(() => {
      running = false
      if (pending) {
        timer = window.setTimeout(flush, debounceMs)
      }
    })
  }

  function handleDetail(detail: EmsDataChangeDetail) {
    if (whenActive && !active) return
    if (match && !match(detail)) return
    pending = detail
    if (timer) window.clearTimeout(timer)
    timer = window.setTimeout(flush, debounceMs)
  }

  function handler(ev: Event) {
    handleDetail(((ev as CustomEvent).detail || {}) as EmsDataChangeDetail)
  }

  function onBroadcast(ev: MessageEvent) {
    handleDetail((ev.data || {}) as EmsDataChangeDetail)
  }

  onActivated(() => {
    active = true
  })
  onDeactivated(() => {
    active = false
  })

  onMounted(() => {
    window.addEventListener(EVENT, handler)
    getChannel()?.addEventListener('message', onBroadcast)
  })
  onUnmounted(() => {
    window.removeEventListener(EVENT, handler)
    getChannel()?.removeEventListener('message', onBroadcast)
    if (timer) window.clearTimeout(timer)
  })
}

/** 局域网同事写库后：看 rev 变化就广播，当前页几秒内跟上，不必 F5。 */
export function startEmsLiveReload() {
  let last = -1
  let timer: number | null = null
  let ticking = false

  async function tick() {
    if (typeof document !== 'undefined' && document.hidden) return
    if (ticking) return
    ticking = true
    try {
      const res = await fetch('/api/health', { cache: 'no-store' })
      const h = (await res.json()) as { status?: string; rev?: number }
      const rev = Number(h?.rev || 0)
      if (last < 0) {
        last = rev
        return
      }
      if (rev !== last) {
        last = rev
        emitEmsDataChanged({ source: 'data-rev' })
      }
    } catch {
      /* 后台重启时忽略 */
    } finally {
      ticking = false
    }
  }

  function onVis() {
    if (document.visibilityState === 'visible') void tick()
  }

  // 8s 足够感知同事写库；过密轮询会放大鉴权/网关压力
  timer = window.setInterval(() => void tick(), 8000)
  document.addEventListener('visibilitychange', onVis)
  window.addEventListener('focus', onVis)
  void tick()

  return () => {
    if (timer) window.clearInterval(timer)
    document.removeEventListener('visibilitychange', onVis)
    window.removeEventListener('focus', onVis)
  }
}
