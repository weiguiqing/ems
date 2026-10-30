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

export async function fetchOrderCount(filters: OrderFilters) {
  return apiFetch<{ total: number }>(`/orders/count?${toParams(filters)}`)
}

export async function fetchNewOrders(limit = 200) {
  return apiFetch<{
    days: number
    date_from: string
    count: number
    items: SrmOrder[]
  }>(`/orders/new-orders?limit=${limit}`)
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
    merged.push({ id: c.id, name: c.name })
    seen.add(c.id)
  }
  for (const c of syncCustomers) {
    // 停用/无 SRM 的历史「客户模板」不进进度筛选
    if (!c?.id || seen.has(c.id) || c.enabled === false) continue
    if (String(c.name || '').startsWith('客户模板')) continue
    merged.push(c)
    seen.add(c.id)
  }
  for (const c of manualCustomers) {
    if (!c?.id || seen.has(c.id)) continue
    merged.push({ id: c.id, name: `${c.name}（手动）` })
    seen.add(c.id)
  }
  return merged
}
