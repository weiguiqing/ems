import { apiFetch } from '@/api/http'
import type {
  CustomerOption,
  ManualOrderInput,
  OrderFilters,
  SrmOrder,
  StatusOption,
} from '@/types/order'

function toParams(filters: OrderFilters & { page?: number; page_size?: number }) {
  const params = new URLSearchParams()
  Object.entries(filters).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      params.set(key, String(value))
    }
  })
  return params
}

export async function fetchOrders(filters: OrderFilters & { page: number; page_size: number }) {
  return apiFetch<SrmOrder[]>(`/orders?${toParams(filters)}`)
}

/** 扫板码 / 单号 → 反查全链路订单（顶层 /api/order-by-barcode，避免订单子路由 404） */
export async function lookupOrderByBarcode(barcode: string) {
  const q = new URLSearchParams()
  q.set('barcode', barcode)
  return apiFetch<{
    ok: boolean
    barcode: string
    purchase_no?: string
    model_code?: string
    batch_pur_qty?: number
    matched_qty?: number
    line_key?: string
    source?: string
    message?: string
    has_progress?: boolean
    progress_count?: number
  }>(`/order-by-barcode?${q}`)
}

export async function fetchOrderCount(filters: OrderFilters) {
  return apiFetch<{ total: number }>(`/orders/count?${toParams(filters)}`)
}

export type OrdersProgressSummaryItem = {
  line_key: string
  purchase_no: string
  customer_name?: string
  customer_code?: string
  product_goods_no?: string
  product_goods_name?: string
  batch_pur_qty: number
  stuck_label?: string
  stuck_station?: string
  so_id?: number | null
  scan_total: number
  /** 本单最近一次机台推送/工序过站时间 */
  last_at?: string
  /** 本单最早一次推送/过站时间 */
  first_at?: string
  /** 最近一次来源：SMT-AOI / 工序扫码 / ICT… */
  last_source?: string
  aoi_t_qty?: number
  aoi_b_qty?: number
  prep_qty?: number
  plugin_qty?: number
  pre_oven_aoi_qty?: number
  post_oven_aoi_qty?: number
  post_solder_qty?: number
  ict_test_qty?: number
  burn_qty?: number
  ate_test_qty?: number
  coating_load_qty?: number
  coating_qty?: number
  qa_qty?: number
  packing_qty?: number
  assy_qty?: number
  assy_fct_qty?: number
  assy_aging_qty?: number
}

export type OrdersProgressSummary = {
  matched_total: number
  summarized: number
  scanned_lines: number
  limit: number
  truncated: boolean
  /** 锚定日 YYYY-MM-DD（窗口末日，默认当天） */
  day?: string
  day_from?: string
  day_to?: string
  days?: number
  day_only?: boolean
  latest_at?: string
  latest_source?: string
  latest_purchase_no?: string
  station_totals: Record<string, number>
  items: OrdersProgressSummaryItem[]
}

/** 订单进度：推送/过站汇总（与列表同筛选；默认近 3 天） */
export async function fetchOrdersProgressSummary(
  filters: OrderFilters & { limit?: number; days?: number },
) {
  return apiFetch<OrdersProgressSummary>(`/orders/progress-summary?${toParams(filters)}`)
}

export async function fetchStatusOptions(customerId = '') {
  const q = customerId ? `?customer_id=${encodeURIComponent(customerId)}` : ''
  return apiFetch<StatusOption[]>(`/orders/status-options${q}`)
}

export async function fetchSyncCustomers() {
  return apiFetch<CustomerOption[]>('/sync/customers')
}

export async function fetchManualCustomers() {
  return apiFetch<CustomerOption[]>('/orders/manual-customers').catch(() => [] as CustomerOption[])
}

export async function createManualOrder(payload: ManualOrderInput) {
  return apiFetch<SrmOrder>('/orders/manual', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function exportOrdersBlob(filters: OrderFilters) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const res = await fetch(`/api/orders/export?${toParams(filters)}`, {
    headers: token ? { 'X-Auth-Token': token } : {},
  })
  if (!res.ok) throw new Error('导出失败')
  const disposition = res.headers.get('Content-Disposition') || ''
  const match = disposition.match(/filename="?([^"]+)"?/)
  const filename = match ? decodeURIComponent(match[1]) : 'orders.xlsx'
  const blob = await res.blob()
  return { blob, filename }
}

export async function fetchOrderPrintCodes(params: {
  purchase_no: string
  product_code?: string
  workorder_no?: string
  q?: string
}) {
  const qs = new URLSearchParams()
  qs.set('purchase_no', params.purchase_no)
  if (params.product_code) qs.set('product_code', params.product_code)
  if (params.workorder_no) qs.set('workorder_no', params.workorder_no)
  if (params.q) qs.set('q', params.q)
  return apiFetch<{
    items: Array<{
      work_order: string
      pcba: string
      customer: string
      start: string
      end: string
      qty: number
    }>
    total_qty: number
    hit: {
      barcode: string
      belongs: boolean
      message: string
      work_order: string
      order_no: string
      pcba: string
    } | null
  }>(`/orders/print-codes?${qs}`)
}

export async function updateOrderRemark(lineKey: string, remark: string) {
  return apiFetch<SrmOrder>(`/orders/${encodeURIComponent(lineKey)}/remark`, {
    method: 'PATCH',
    body: JSON.stringify({ remark }),
  })
}

/** 成型人工确认状态 */
export async function fetchPrepConfirm(lineKey: string) {
  return apiFetch<{
    ok: boolean
    line_key: string
    purchase_no?: string
    model_code?: string
    batch_pur_qty?: number
    status: 'pending' | 'done' | string
    confirmed_by?: string
    confirmed_at?: string | null
    remark?: string
  }>(`/orders/${encodeURIComponent(lineKey)}/prep-confirm`)
}

/** 成型确认完成 / 改回未完成 */
export async function setPrepConfirm(
  lineKey: string,
  payload: { status: 'done' | 'pending' | string; remark?: string },
) {
  return apiFetch<{
    ok: boolean
    line_key: string
    status: string
    confirmed_by?: string
    confirmed_at?: string | null
    purchase_no?: string
    model_code?: string
    batch_pur_qty?: number
  }>(`/orders/${encodeURIComponent(lineKey)}/prep-confirm`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function deleteOrder(lineKey: string, password: string) {
  return apiFetch<{
    ok: boolean
    line_key: string
    purchase_no: string
    product_goods_no: string
    message: string
  }>(`/orders/${encodeURIComponent(lineKey)}/delete`, {
    method: 'POST',
    body: JSON.stringify({ password }),
  })
}

export async function fetchFilterCustomers() {
  return apiFetch<Array<CustomerOption & { count?: number }>>('/orders/filter-customers').catch(
    () => [] as Array<CustomerOption & { count?: number }>,
  )
}

function customerCodeFromId(id: string, code?: string): string {
  const explicit = (code || '').trim()
  if (explicit) return explicit
  const raw = (id || '').trim()
  if (raw.toLowerCase().startsWith('ems:')) return raw.slice(4).trim()
  return raw
}

export async function mergeCustomers(): Promise<CustomerOption[]> {
  const [syncCustomers, manualCustomers, filterCustomers] = await Promise.all([
    fetchSyncCustomers(),
    fetchManualCustomers(),
    fetchFilterCustomers(),
  ])
  const merged: CustomerOption[] = []
  const seen = new Set<string>()
  // 进度板实际客户优先（库管王销售回填后多为 ems:Axxx）
  for (const c of filterCustomers) {
    if (!c?.id || seen.has(c.id)) continue
    merged.push({
      id: c.id,
      name: c.name,
      code: customerCodeFromId(c.id, c.code),
    })
    seen.add(c.id)
  }
  for (const c of syncCustomers) {
    // 停用/无 SRM 的历史「客户模板」不进进度筛选
    if (!c?.id || seen.has(c.id) || c.enabled === false) continue
    if (String(c.name || '').startsWith('客户模板')) continue
    merged.push({
      ...c,
      code: customerCodeFromId(c.id, c.code),
    })
    seen.add(c.id)
  }
  for (const c of manualCustomers) {
    if (!c?.id || seen.has(c.id)) continue
    merged.push({
      id: c.id,
      name: `${c.name}（手动）`,
      code: customerCodeFromId(c.id, c.code),
    })
    seen.add(c.id)
  }
  return merged
}
