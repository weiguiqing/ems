/** 与本机构建号对齐：服务端 frontend_build 变更后，局域网旧页自动整页重载 */

declare const __EMS_BUILD_TAG__: string

const LOCAL_TAG = typeof __EMS_BUILD_TAG__ !== 'undefined' ? String(__EMS_BUILD_TAG__ || '') : ''
const STORAGE_KEY = 'ems-frontend-build'
const RELOAD_ONCE_KEY = 'ems-frontend-reload-for'
let reloading = false
let timer: number | null = null

async function checkOnce() {
  if (reloading || !LOCAL_TAG || document.hidden) return
  try {
    const res = await fetch('/api/health', { cache: 'no-store' })
    if (!res.ok) return
    const data = (await res.json()) as { frontend_build?: string; build_tag?: string }
    const remote = String(data.frontend_build || '').trim()
    if (!remote || remote === LOCAL_TAG) {
      try {
        localStorage.setItem(STORAGE_KEY, LOCAL_TAG)
        sessionStorage.removeItem(RELOAD_ONCE_KEY)
      } catch {
        /* ignore */
      }
      return
    }
    // 同一远程号只强制刷一次，避免缓存粘住时无限刷新导致「登不了」
    let tried = ''
    try {
      tried = String(sessionStorage.getItem(RELOAD_ONCE_KEY) || '')
    } catch {
      /* ignore */
    }
    if (tried === remote) return

    reloading = true
    try {
      localStorage.setItem(STORAGE_KEY, remote)
      sessionStorage.setItem(RELOAD_ONCE_KEY, remote)
    } catch {
      /* ignore */
    }
    const u = new URL(location.href)
    u.searchParams.set('_ems', remote)
    location.replace(u.toString())
  } catch {
    /* 离线/网关抖动不强制刷 */
  }
}

/** 挂载后启动：切回前台立刻核对，之后每 90 秒核对一次 */
export function startEmsBuildGuard() {
  if (!LOCAL_TAG || typeof window === 'undefined') return
  void checkOnce()
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) void checkOnce()
  })
  window.addEventListener('focus', () => {
    void checkOnce()
  })
  if (timer) window.clearInterval(timer)
  timer = window.setInterval(() => {
    void checkOnce()
  }, 90_000)
}
