/** 单据审核状态展示（与后端 draft/confirmed/posted 对齐） */

const APPROVED = new Set(['confirmed', 'posted', 'approved', 'released', 'delivered', 'judged'])
const PENDING = new Set(['draft', 'pending'])

export function isDocPending(status: string | undefined | null) {
  return PENDING.has(String(status || '').trim())
}

export function isDocApproved(status: string | undefined | null) {
  return APPROVED.has(String(status || '').trim())
}

export function docAuditLabel(status: string | undefined | null) {
  const s = String(status || '').trim()
  if (isDocPending(s)) return '待审核'
  if (s === 'void') return '已作废'
  if (isDocApproved(s)) return '已审核'
  return s || '—'
}

export function docAuditTagType(status: string | undefined | null): 'success' | 'warning' | 'info' {
  const s = String(status || '').trim()
  if (isDocPending(s)) return 'warning'
  if (s === 'void') return 'info'
  if (isDocApproved(s)) return 'success'
  return 'info'
}
