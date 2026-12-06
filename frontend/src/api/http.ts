import { emitEmsDataChanged } from '@/composables/useEmsDataSync'

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

interface FetchOptions extends RequestInit {
  token?: string
  /** 请求超时（毫秒），默认 20s，避免服务重启时路由守卫一直挂起导致白屏 */
  timeoutMs?: number
}

function networkErrorMessage(err: unknown): string {
  if (!(err instanceof Error)) return '无法连接服务器，请确认后台服务已启动'
  const raw = err.message || ''
  if (
    err.name === 'TypeError' ||
    raw === 'Load failed' ||
    raw === 'Failed to fetch' ||
    raw.includes('NetworkError') ||
    raw.includes('network')
  ) {
    return '无法连接服务器，请确认后台服务已启动'
  }
  return raw || '无法连接服务器，请确认后台服务已启动'
}

export async function apiFetch<T>(path: string, options: FetchOptions = {}): Promise<T> {
  const { token: optToken, timeoutMs = 20000, signal: userSignal, ...init } = options
  const token = optToken ?? localStorage.getItem('ems_auth_token') ?? ''
  const isForm = typeof FormData !== 'undefined' && init.body instanceof FormData
  const headers: Record<string, string> = {
    ...(isForm ? {} : { 'Content-Type': 'application/json' }),
    ...(init.headers as Record<string, string> | undefined),
  }
  if (token) headers['X-Auth-Token'] = token

  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), timeoutMs)
  if (userSignal) {
    if (userSignal.aborted) controller.abort()
    else userSignal.addEventListener('abort', () => controller.abort(), { once: true })
  }

  let res: Response
  try {
    // 禁用浏览器/代理 GET 缓存，避免作废/审核后列表仍显示旧状态
    res = await fetch(`/api${path}`, {
      ...init,
      headers,
      signal: controller.signal,
      cache: 'no-store',
    })
  } catch (err) {
    if ((err instanceof DOMException && err.name === 'AbortError') || (err instanceof Error && err.name === 'AbortError')) {
      throw new ApiError(
        timeoutMs >= 60000
          ? `运算超时（${path}），请缩小查询范围（单号/客户）后重试`
          : `请求超时（${path}）：接口响应过慢。可缩小范围后重试；若频繁出现请联系管理员优化该页`,
        0,
      )
    }
    throw new ApiError(networkErrorMessage(err), 0)
  } finally {
    window.clearTimeout(timer)
  }
  if (res.status === 401 && !path.startsWith('/auth/')) {
    localStorage.removeItem('ems_auth_token')
    localStorage.removeItem('ems_current_user')
    if (!window.location.pathname.startsWith('/login')) {
      window.location.href = `/login?redirect=${encodeURIComponent(window.location.pathname)}`
    }
  }
  if (!res.ok) {
    let msg = res.statusText
    try {
      const body = await res.json()
      const detail = body.detail ?? body.message
      if (typeof detail === 'string') {
        msg = detail
      } else if (Array.isArray(detail)) {
        msg = detail
          .map((d: { msg?: string; loc?: unknown[] }) => {
            const field = Array.isArray(d.loc) ? d.loc.filter((x) => typeof x === 'string').pop() : ''
            return field ? `${field}: ${d.msg || ''}` : d.msg || ''
          })
          .filter(Boolean)
          .join('；') || msg
      } else if (detail && typeof detail === 'object') {
        msg = JSON.stringify(detail)
      }
    } catch {
      const text = await res.text().catch(() => '')
      if (text) msg = text
    }
    // FastAPI/Starlette 默认 404 文案是英文 Not Found，换成可操作的中文提示
    if (res.status === 404 && (!msg || /^not\s*found$/i.test(msg.trim()))) {
      msg = '接口未找到，请按 Ctrl+F5 强制刷新后再试；若仍失败请重启 EMS 服务'
    }
    // 新接口未加载时，POST 会被 SPA 的 GET 兜底吃成 405
    if (res.status === 405 && (!msg || /method\s*not\s*allowed/i.test(msg.trim()))) {
      msg = '接口未生效（服务还是旧进程）。请重启 EMS 后再试，前端请 Ctrl+F5'
    }
    throw new ApiError(msg, res.status)
  }
  if (res.status === 204) {
    notifyWrite(path, init.method)
    return undefined as T
  }
  const data = (await res.json()) as T
  notifyWrite(path, init.method)
  return data
}

function notifyWrite(path: string, method?: string) {
  const m = (method || 'GET').toUpperCase()
  if (!['POST', 'PUT', 'PATCH', 'DELETE'].includes(m)) return
  const p = path || ''
  if (p.startsWith('/auth/') || p === '/health' || p.startsWith('/health?')) return
  emitEmsDataChanged({ source: p })
}
