export function fmtDate(value?: string | null): string {
  if (!value) return '—'
  return value.replace('T', ' ').slice(0, 19)
}

/**
 * 后端多为 UTC 无时区字符串（如 2026-10-23T07:31:00），按北京时间显示。
 * 已带 Z / ±offset 的则按原时区解析后再转上海。
 */
export function fmtDateTimeLocal(value?: string | null): string {
  if (!value) return '—'
  const raw = String(value).trim()
  if (!raw) return '—'
  const hasTz = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw)
  const normalized = raw.includes('T') ? raw : raw.replace(' ', 'T')
  const iso = hasTz ? normalized : `${normalized}Z`
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return raw.replace('T', ' ').slice(0, 19)
  return d.toLocaleString('sv-SE', { timeZone: 'Asia/Shanghai' }).replace('T', ' ').slice(0, 19)
}

/** 后端 naive UTC → 北京时间 YYYY-MM-DD HH:mm:ss（无时区后缀时按 UTC 解析） */
export function fmtDateTime(value?: string | null): string {
  if (!value) return '—'
  const raw = String(value).trim()
  if (!raw) return '—'
  const hasTz = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw)
  const normalized = raw.includes('T') ? raw : raw.replace(' ', 'T')
  const iso = hasTz ? normalized : `${normalized}Z`
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) {
    return raw.replace('T', ' ').slice(0, 19)
  }
  return new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(d)
}

/** 列表用短日期 YYYY-MM-DD */
export function fmtDay(value?: string | null): string {
  if (!value) return '—'
  return value.replace('T', ' ').slice(0, 10)
}

export function lineNo(order: { purchase_seq?: string | null; purchase_phase_seq?: string | null }): string {
  if (!order.purchase_seq || order.purchase_seq === '0') return '—'
  return `${order.purchase_seq}-${order.purchase_phase_seq || '1'}`
}

export function fmtQty(n?: number | null, completed = false): string | number {
  if (completed && (n === 0 || n == null)) return '—'
  return n ?? 0
}

export function orderQty(order: { batch_pur_qty?: number; output_qty?: number }): number {
  return order.batch_pur_qty || order.output_qty || 0
}
