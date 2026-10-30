/** 阶段2：销售订单 + 订单流程链 */
import { apiFetch } from './http'

export type ProcessOption = {
  key: string
  label: string
  route_no?: string | null
  type?: string
  type_label?: string
  kind?: string
  default_on?: boolean
}

export type ProcessOptions = {
  stations?: ProcessOption[]
  normal: ProcessOption[]
  special: ProcessOption[]
}

export type MajorProcessOption = {
  code: string
  label: string
}

export type SalesOrderLine = {
  id?: number
  goods_category?: string
  material_code: string
  material_name: string
  spec?: string
  qty: number
  unit?: string
  unit_price?: number
  engineering_fee?: number
  amount?: number
  due_date?: string
  shipped_qty?: number
  shipped_total?: number
  return_qty?: number
  unshipped_qty?: number
  tax_rate?: number
  bom_model_id?: number | null
  bom_no?: string
  /** 商务大工序码，如 SMT / DIP / ICT */
  major_processes?: string[]
  major_process_labels?: string[]
  remark?: string
}

export type SalesOrder = {
  id: number
  so_no: string
  order_kind: string
  order_category?: string
  order_category_name?: string
  customer_id?: number | null
  customer_name: string
  customer_code?: string
  external_po_no?: string
  source_srm_line_key?: string
  doc_date?: string
  delivery_date?: string
  salesperson?: string
  tax_method?: string
  tax_rate?: number
  status_name?: string
  total_amount?: number
  kgw_id?: number | null
  require_bom?: boolean
  /** 客供 / 采购 / 部分采购 */
  material_source?: string
  stencil_source?: string
  wave_fixture_source?: string
  test_fixture_source?: string
  status: string
  remark?: string
  created_by?: string
  created_at?: string
  quote_id?: number | null
  sample_order_id?: number | null
  lines?: SalesOrderLine[]
  /** 下单选定的工序勾选态 */
  process_steps?: Record<string, boolean>
  process_options?: ProcessOptions
  eng_process_confirmed?: boolean
  eng_bom_checked?: boolean
  eng_bom_checked_by?: string
  eng_bom_checked_at?: string
  /** 工程 BOM 核对细项：BOM明细 / 坐标 / Gerber */
  eng_bom_check?: {
    bom_detail?: boolean
    placement?: boolean
    gerber?: boolean
    line_viewers?: Record<string, { by: string; at?: string } | string>
  }
  finance_approved_by?: string
  finance_approved_at?: string
  so_confirmed_by?: string
  so_confirmed_at?: string
  has_finance_confirm_snapshot?: boolean
  has_eng_confirm_snapshot?: boolean
  finance_confirm_snapshot?: { saved_by?: string; saved_at?: string; backfilled?: boolean } | null
  eng_confirm_snapshot?: { saved_by?: string; saved_at?: string; backfilled?: boolean } | null
}

/** 录单来源确认选项 */
export const SO_SOURCE_OPTIONS = [
  { value: '客供', label: '客供' },
  { value: '采购', label: '采购' },
  { value: '部分采购', label: '部分采购' },
] as const

export function fetchProcessOptions() {
  return apiFetch<ProcessOptions>('/sales/process-options')
}

export function fetchMajorProcessOptions() {
  return apiFetch<{ items: MajorProcessOption[] }>('/sales/major-process-options')
}
function qs(params: Record<string, string | undefined>) {
  const u = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v) u.set(k, v)
  })
  const s = u.toString()
  return s ? `?${s}` : ''
}

export function fetchSalesOrders(
  params: {
    q?: string
    status?: string
    order_category?: string
    date_from?: string
    date_to?: string
    /** delivery=交期，doc=单据日期 */
    date_field?: 'delivery' | 'doc' | string
    page?: number
    page_size?: number
  } = {},
) {
  return apiFetch<{ items: SalesOrder[]; total?: number; page?: number; page_size?: number }>(
    `/sales/sales-orders${qs({
      q: params.q,
      status: params.status,
      order_category: params.order_category,
      date_from: params.date_from,
      date_to: params.date_to,
      date_field: params.date_field,
      page: params.page != null ? String(params.page) : undefined,
      page_size: params.page_size != null ? String(params.page_size) : undefined,
    })}`,
  )
}

export function fetchSalesOrder(id: number) {
  return apiFetch<SalesOrder>(`/sales/sales-orders/${id}`)
}

export function createSalesOrder(body: Partial<SalesOrder> & { lines: SalesOrderLine[] }) {
  return apiFetch<SalesOrder>('/sales/sales-orders', { method: 'POST', body: JSON.stringify(body) })
}

export function updateSalesOrder(id: number, body: Partial<SalesOrder> & { lines: SalesOrderLine[] }) {
  return apiFetch<SalesOrder>(`/sales/sales-orders/${id}`, { method: 'PUT', body: JSON.stringify(body) })
}

export function deleteSalesOrder(id: number) {
  return apiFetch<{ action: string; so_no: string; message: string }>(`/sales/sales-orders/${id}`, {
    method: 'DELETE',
  })
}

export async function exportSalesOrdersBlob(body: { line_ids?: number[]; so_ids?: number[] }) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const res = await fetch('/api/sales/sales-orders/export', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { 'X-Auth-Token': token } : {}),
    },
    body: JSON.stringify(body),
  })
  if (!res.ok) {
    let msg = '导出失败'
    try {
      const j = await res.json()
      msg = j.detail || j.message || msg
    } catch {
      /* ignore */
    }
    throw new Error(typeof msg === 'string' ? msg : '导出失败')
  }
  const disposition = res.headers.get('Content-Disposition') || ''
  const star = disposition.match(/filename\*=UTF-8''([^;]+)/i)
  const plain = disposition.match(/filename="?([^";]+)"?/i)
  const filename = star
    ? decodeURIComponent(star[1])
    : plain
      ? decodeURIComponent(plain[1])
      : `销售订单导出_${Date.now()}.xlsx`
  const blob = await res.blob()
  return { blob, filename }
}

export async function exportBomModelBlob(bomModelId: number, fallbackName = 'BOM清单.xlsx') {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const res = await fetch(`/api/engineering/models/${bomModelId}/export`, {
    method: 'GET',
    headers: token ? { 'X-Auth-Token': token } : {},
    cache: 'no-store',
  })
  if (!res.ok) {
    let msg = 'BOM 导出失败'
    try {
      const j = await res.json()
      msg = j.detail || j.message || msg
    } catch {
      /* ignore */
    }
    throw new Error(typeof msg === 'string' ? msg : 'BOM 导出失败')
  }
  const disposition = res.headers.get('Content-Disposition') || ''
  const star = disposition.match(/filename\*=UTF-8''([^;]+)/i)
  const plain = disposition.match(/filename="?([^";]+)"?/i)
  const filename = star
    ? decodeURIComponent(star[1])
    : plain
      ? decodeURIComponent(plain[1])
      : fallbackName
  const blob = await res.blob()
  return { blob, filename }
}

export function setSalesOrderStatus(id: number, status: string) {
  return apiFetch<SalesOrder>(`/sales/sales-orders/${id}/status`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  })
}

export function approveSalesOrder(id: number) {
  return apiFetch<SalesOrder>(`/sales/sales-orders/${id}/approve`, { method: 'POST' })
}

export function submitSalesOrderFinance(id: number) {
  return apiFetch<SalesOrder>(`/sales/sales-orders/${id}/submit-finance`, { method: 'POST' })
}

export function reverseSalesOrder(id: number) {
  return apiFetch<SalesOrder>(`/sales/sales-orders/${id}/reverse`, { method: 'POST' })
}

export function bindSalesLineBom(soId: number, lineId: number, bom_model_id: number | null) {
  return apiFetch<SalesOrderLine>(`/sales/sales-orders/${soId}/lines/${lineId}/bind-bom`, {
    method: 'POST',
    body: JSON.stringify({ bom_model_id }),
  })
}

export function importSalesFromSrm(body: {
  line_key?: string
  purchase_no?: string
  order_category?: string
}) {
  return apiFetch<SalesOrder>('/sales/sales-orders/from-srm', { method: 'POST', body: JSON.stringify(body) })
}

export type SalesOrderCodeRule = {
  doc_type: string
  prefix: string
  name: string
  date_fmt: string
  seq_width: number
  last_date: string
  last_seq: number
  updated_at?: string
  preview_no?: string
}

export function fetchSalesOrderCode() {
  return apiFetch<SalesOrderCodeRule>('/sales/order-code')
}

export function saveSalesOrderCode(body: {
  prefix: string
  name?: string
  date_fmt: string
  seq_width: number
}) {
  return apiFetch<SalesOrderCodeRule>('/sales/order-code', {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export function previewSalesOrderCode() {
  return apiFetch<{ doc_type: string; doc_no: string }>('/sales/order-code/preview')
}

export type FlowAction = {
  code: string
  label: string
  plan_id?: number
  issue_id?: number
  delivery_id?: number
  navigate?: string
}

export type FlowKittingShortage = {
  fg_code?: string
  material_code: string
  material_name?: string
  required_qty: number
  available_qty: number
  shortage_qty: number
  unit?: string
  supply_mode?: string
  supply_label?: string
  line_status?: string
  line_status_label?: string
}

export type FlowKitting = {
  ready: boolean
  status: string
  status_label: string
  component_count: number
  shortage_count: number
  message: string
  so_id?: number
  so_no?: string
  customer_name?: string
  shortages?: FlowKittingShortage[]
  lines?: FlowKittingShortage[]
}

export type FlowStep = {
  key: string
  title: string
  status: string
  hint?: string
  docs: Array<{ kind: string; id: number; no: string; status: string }>
  detail?: {
    confirmed_by?: string
    confirmed_at?: string
    created_by?: string
    route_display?: string
    selected_labels?: string[]
    kitting?: FlowKitting
  }
}

export type EngProcessPayload = {
  schema?: string
  defs: Array<{ key: string; label: string; type_label?: string; kind?: string; sub_options?: string[] }>
  steps: Record<string, boolean | { enabled: boolean; type: string }>
  mrs_route?: { version?: number; source?: string; steps?: Array<Record<string, unknown>> }
  confirmed: boolean
  confirmed_by?: string
  confirmed_at?: string
  route_display?: string
  selected_labels?: string[]
  /** 销售确认后可随时改工序 */
  editable?: boolean
}

export type FlowChain = {
  so_id: number
  so_no: string
  external_po_no?: string
  order_category?: string
  customer_name: string
  status: string
  qty: number
  shipped_qty: number
  steps: FlowStep[]
  next_actions: FlowAction[]
  next_step_label?: string
  pmc_hint: string
  has_synced_mo?: boolean
  so_confirm?: { confirmed_by?: string; confirmed_at?: string; created_by?: string }
  eng_process?: EngProcessPayload
}

/** 下游筛选词：外部 PO 优先 */
export function flowSeedQ(chain?: { external_po_no?: string; so_no?: string } | null) {
  return ((chain?.external_po_no || chain?.so_no || '') as string).trim()
}

/** 按订单类别打开销售订单列表并高亮 */
export function salesOrdersBindPath(soId: number, orderCategory?: string | null) {
  const cat = (orderCategory || 'board').trim() || 'board'
  const ok = cat === 'board' || cat === 'finished' || cat === 'repair' || cat === 'self_purchase'
  const slug = ok ? (cat === 'self_purchase' ? 'self-purchase' : cat) : 'board'
  return `/sales/orders/${slug}?highlight=${soId}&so_id=${soId}`
}

export function fetchFlowChain(soId: number) {
  return apiFetch<FlowChain>(`/sales/sales-orders/${soId}/flow-chain`)
}

export function fetchSoKitting(soId: number) {
  return apiFetch<FlowKitting>(`/sales/sales-orders/${soId}/kitting`)
}

export function pushFlowStep(
  soId: number,
  step: string,
  body: {
    plan_id?: number
    issue_id?: number
    delivery_id?: number
    supplier_name?: string
    process_steps?: Record<string, boolean | { enabled: boolean; type: string }>
  } = {},
) {
  return apiFetch<{
    message?: string
    chain: FlowChain
    step: string
    kitting?: FlowKitting
    doc?: { kind: string; id: number; no: string }
    docs?: Array<{ kind: string; id: number; no: string }>
  }>(`/sales/sales-orders/${soId}/push/${step}`, { method: 'POST', body: JSON.stringify(body) })
}
