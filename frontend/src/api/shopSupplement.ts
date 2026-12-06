import { apiFetch } from '@/api/http'

export type ShopSuppLine = {
  material_code: string
  material_name?: string
  spec?: string
  refdes?: string
  qty: number
  unit?: string
  remark?: string
}

export type ShopSupplementDoc = {
  id: number
  doc_no: string
  status: string
  status_label?: string
  /** 维修台视角进度 */
  repair_progress_label?: string
  repair_progress_tone?: string
  line_side_name?: string
  mo_no?: string
  source_so_no?: string
  supplement_category?: string
  supplement_category_label?: string
  shop_segment?: string
  shop_segment_label?: string
  ticket_id?: number | null
  remark?: string
  created_by?: string
  l1_by?: string
  l1_at?: string | null
  l2_by?: string
  l2_at?: string | null
  needs_mo_bind?: boolean
  lines?: ShopSuppLine[]
}

export type ApproverConfig = {
  roles: string[]
  usernames: string[]
}

export async function fetchShopSuppMeta() {
  return apiFetch<{
    categories: { code: string; label: string }[]
    segments: { code: string; label: string; mount: string }[]
    role_options: { code: string; label: string }[]
    l1_approvers: string[]
    l2_approvers: string[]
    l1_config: ApproverConfig
    l2_config: ApproverConfig
  }>('/production/shop-supplements/meta')
}

export async function fetchShopSupplements(opts: {
  status?: string
  category?: string
  shop_segment?: string
  purchase_no?: string
  mo_id?: number
  ticket_id?: number
  limit?: number
} = {}) {
  const q = new URLSearchParams()
  if (opts.status) q.set('status', opts.status)
  if (opts.category) q.set('category', opts.category)
  if (opts.shop_segment) q.set('shop_segment', opts.shop_segment)
  if (opts.purchase_no) q.set('purchase_no', opts.purchase_no)
  if (opts.mo_id) q.set('mo_id', String(opts.mo_id))
  if (opts.ticket_id) q.set('ticket_id', String(opts.ticket_id))
  if (opts.limit) q.set('limit', String(opts.limit))
  const qs = q.toString()
  return apiFetch<{ items: ShopSupplementDoc[] }>(
    `/production/shop-supplements${qs ? `?${qs}` : ''}`,
  )
}

export async function createShopSupplement(payload: {
  category: string
  shop_segment: string
  mo_id?: number
  purchase_no?: string
  model_code?: string
  ticket_id?: number
  repairer?: string
  remark?: string
  lines: ShopSuppLine[]
}) {
  return apiFetch<ShopSupplementDoc>('/production/shop-supplements', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function auditShopSuppL1(docId: number) {
  return apiFetch<ShopSupplementDoc>(`/production/shop-supplements/${docId}/audit-l1`, {
    method: 'POST',
  })
}

export async function auditShopSuppL2(docId: number) {
  return apiFetch<ShopSupplementDoc>(`/production/shop-supplements/${docId}/audit-l2`, {
    method: 'POST',
  })
}

export async function rejectShopSupp(docId: number, reason = '') {
  const q = reason ? `?reason=${encodeURIComponent(reason)}` : ''
  return apiFetch<ShopSupplementDoc>(`/production/shop-supplements/${docId}/reject${q}`, {
    method: 'POST',
  })
}

export async function voidShopSupp(docId: number, reason = '') {
  const q = reason ? `?reason=${encodeURIComponent(reason)}` : ''
  return apiFetch<ShopSupplementDoc>(`/production/shop-supplements/${docId}/void${q}`, {
    method: 'POST',
  })
}

export function shopSuppPrintUrl(docId: number) {
  return `/api/production/shop-supplements/${docId}/print`
}

export function shopSuppCsvUrl(docId: number) {
  return `/api/production/shop-supplements/${docId}/export.csv`
}

export async function fetchL1Approvers() {
  return apiFetch<ApproverConfig>('/production/shop-supplements/l1-approvers')
}

export async function saveL1Approvers(cfg: ApproverConfig) {
  return apiFetch<ApproverConfig>('/production/shop-supplements/l1-approvers', {
    method: 'PUT',
    body: JSON.stringify(cfg),
  })
}

export async function fetchL2Approvers() {
  return apiFetch<ApproverConfig>('/production/shop-supplements/l2-approvers')
}

export async function saveL2Approvers(cfg: ApproverConfig) {
  return apiFetch<ApproverConfig>('/production/shop-supplements/l2-approvers', {
    method: 'PUT',
    body: JSON.stringify(cfg),
  })
}
