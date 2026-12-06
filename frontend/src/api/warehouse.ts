import { apiFetch } from '@/api/http'
import { fetchStockProducts } from '@/api/master'
import type {
  BatchInboundLine,
  BatchInboundParseResult,
  BatchIssueParseResult,
  BatchOperationResult,
  DeptSummary,
  FinishedGoodsRow,
  OrderIssuePreview,
  StockInRecord,
  StockIssue,
  StockLedger,
  StockReturn,
  WarehouseConfig,
  WarehouseCustomer,
  WarehouseMaterial,
  WarehouseMaterialDetail,
  WarehouseModelMaterials,
  WarehouseMovement,
  WarehouseOpenOrder,
} from '@/types/warehouse'

const BASE = '/warehouse'

async function whBlob(path: string): Promise<Blob> {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const res = await fetch(`/api${BASE}${path}`, {
    headers: token ? { 'X-Auth-Token': token } : {},
  })
  if (!res.ok) throw new Error('下载失败')
  return res.blob()
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

export async function fetchWarehouseConfig() {
  return apiFetch<WarehouseConfig>(`${BASE}/config`)
}

export async function fetchWarehouseCustomers() {
  return apiFetch<WarehouseCustomer[]>(`${BASE}/customers`)
}

export async function fetchFinishedGoods(opts: {
  customerId?: string
  keyword?: string
  includeCompleted?: boolean
  onlyWithInbound?: boolean
  category?: string
  shipPlanId?: number
  packToday?: boolean
  planDate?: string
} = {}) {
  const qs = new URLSearchParams()
  if (opts.customerId) qs.set('customer_id', opts.customerId)
  if (opts.keyword) qs.set('keyword', opts.keyword)
  if (opts.includeCompleted) qs.set('include_completed', 'true')
  if (opts.onlyWithInbound) qs.set('only_with_inbound', 'true')
  if (opts.category) qs.set('category', opts.category)
  if (opts.shipPlanId) qs.set('ship_plan_id', String(opts.shipPlanId))
  if (opts.packToday) qs.set('pack_today', 'true')
  if (opts.planDate) qs.set('plan_date', opts.planDate)
  const q = qs.toString()
  return apiFetch<FinishedGoodsRow[]>(`${BASE}/finished-goods${q ? `?${q}` : ''}`)
}

export type MaterialsPage = {
  items: WarehouseMaterial[]
  total: number
  page: number
  page_size: number
}

export async function fetchMaterials(
  customerId = '',
  keyword = '',
  opts: { page?: number; page_size?: number; limit?: number } = {},
) {
  const qs = new URLSearchParams()
  if (customerId) qs.set('customer_id', customerId)
  if (keyword) qs.set('keyword', keyword)
  if (opts.page) qs.set('page', String(opts.page))
  if (opts.page_size) qs.set('page_size', String(opts.page_size))
  if (opts.limit) qs.set('limit', String(opts.limit))
  const q = qs.toString()
  const res = await apiFetch<MaterialsPage | WarehouseMaterial[]>(`${BASE}/materials${q ? `?${q}` : ''}`)
  if (Array.isArray(res)) {
    return { items: res, total: res.length, page: 1, page_size: res.length }
  }
  return res
}

export async function fetchOpenOrders(customerId: string) {
  const qs = new URLSearchParams()
  qs.set('customer_id', customerId)
  return apiFetch<WarehouseOpenOrder[]>(`${BASE}/open-orders?${qs}`)
}

export async function fetchMaterialsByModel(opts: {
  modelCode?: string
  orderQty?: number
  customerId?: string
  bomModelId?: number | null
  purchaseNo?: string
}) {
  const qs = new URLSearchParams()
  if (opts.modelCode) qs.set('model_code', opts.modelCode)
  if (opts.orderQty != null) qs.set('order_qty', String(opts.orderQty))
  if (opts.customerId) qs.set('customer_id', opts.customerId)
  if (opts.bomModelId) qs.set('bom_model_id', String(opts.bomModelId))
  if (opts.purchaseNo) qs.set('purchase_no', opts.purchaseNo)
  return apiFetch<WarehouseModelMaterials>(`${BASE}/materials/by-model?${qs}`)
}

export async function fetchStockIns(customerId = '', materialId?: number | null) {
  const qs = new URLSearchParams()
  if (customerId) qs.set('customer_id', customerId)
  if (materialId) qs.set('material_id', String(materialId))
  return apiFetch<StockInRecord[]>(`${BASE}/stock-ins?${qs}`)
}

export async function fetchIssues(status = '') {
  const q = status ? `?status=${encodeURIComponent(status)}` : ''
  return apiFetch<StockIssue[]>(`${BASE}/issues${q}`)
}

export async function fetchReturns() {
  return apiFetch<StockReturn[]>(`${BASE}/returns`)
}

export async function fetchLedger() {
  return apiFetch<StockLedger[]>(`${BASE}/ledger`)
}

export async function fetchMovements(customerId = '', keyword = '', movementType = '') {
  const qs = new URLSearchParams()
  if (customerId) qs.set('customer_id', customerId)
  if (keyword) qs.set('keyword', keyword)
  if (movementType) qs.set('movement_type', movementType)
  const q = qs.toString()
  return apiFetch<WarehouseMovement[]>(`${BASE}/movements${q ? `?${q}` : ''}`)
}

export async function fetchMaterialDetail(materialId: number) {
  return apiFetch<WarehouseMaterialDetail>(`${BASE}/materials/${materialId}/detail`)
}

export async function ensureWarehouseMaterial(payload: {
  customer_id: string
  material_code: string
  material_name?: string
  spec?: string
  unit?: string
}) {
  return apiFetch<WarehouseMaterial>(`${BASE}/materials/ensure`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function fetchOperationTypes() {
  return apiFetch<{ type: string; label: string }[]>(`${BASE}/operation-types`)
}

export interface WarehouseOperationPayload {
  material_id: number
  movement_type: string
  qty: number
  order_no?: string
  product_model?: string
  order_qty?: number
  process?: string
  department?: string
  ref_no?: string
  remark?: string
  giver?: string
  receiver?: string
}

export async function createWarehouseOperation(payload: WarehouseOperationPayload) {
  return apiFetch<WarehouseMovement>(`${BASE}/operations`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function batchInbound(
  customerId: string,
  items: BatchInboundLine[],
  opts: {
    remark?: string
    giver?: string
    receiver?: string
    ref_no?: string
    so_id?: number
    entry?: string
  } | string = '',
) {
  const options = typeof opts === 'string' ? { remark: opts } : opts
  return apiFetch<BatchOperationResult>(`${BASE}/batch-inbound`, {
    method: 'POST',
    timeoutMs: 180_000,
    body: JSON.stringify({
      customer_id: customerId,
      items,
      ref_no: options.ref_no || '',
      remark: options.remark || '',
      giver: options.giver || '',
      receiver: options.receiver || '',
      so_id: options.so_id || undefined,
      entry: options.entry || '',
    }),
  })
}

export type InboundScanResult = {
  customer_id: string
  customer_name: string
  material_code: string
  material_name: string
  spec: string
  qty: number
  min_pack_no: string
  lot_no?: string
  remark?: string
  parse_mode: string
  known_material: boolean
  match_hint?: string
  scanned_code?: string
}

/** 选客户后扫码解析料号/数量/条码号 */
export async function resolveInboundScan(body: {
  customer_id: string
  barcode: string
  default_qty?: number
  receipt_no?: string
}) {
  return apiFetch<InboundScanResult>(`${BASE}/batch-inbound/scan-resolve`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

/** 绑定最小包装码前查重 */
export async function checkMinPack(body: { min_pack_no: string; receipt_no?: string }) {
  return apiFetch<{ ok: boolean; min_pack_no: string }>(`${BASE}/batch-inbound/check-min-pack`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export type MaterialLabelCpclPayload = {
  customer_id?: string
  material_code: string
  material_name?: string
  spec?: string
  qty?: number
  lot_no?: string
  copies?: number
}

export type MaterialLabelCpclResult = {
  width_mm: number
  height_mm: number
  barcode_text: string
  scan_text: string
  cpcl_b64: string
  encoding: string
  bytes_len: number
  printer: string
  layout?: string
  gfx?: boolean
  /** 电脑端同版式预览图（base64 PNG），浏览器可看效果 */
  preview_png_b64?: string
}

/** 芝柯 CC3：50×30mm 物料标签 CPCL（GBK base64） */
export async function fetchMaterialLabelCpcl(body: MaterialLabelCpclPayload) {
  return apiFetch<MaterialLabelCpclResult>(`${BASE}/material-labels/cpcl`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export async function parseInboundExcel(file: File) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`/api${BASE}/batch-inbound/parse-excel`, {
    method: 'POST',
    headers: token ? { 'X-Auth-Token': token } : {},
    body: form,
  })
  if (!res.ok) {
    let msg = '解析失败'
    try {
      const data = await res.json()
      msg = data.detail || msg
    } catch {
      /* ignore */
    }
    throw new Error(msg)
  }
  return res.json() as Promise<BatchInboundParseResult>
}

export async function lookupMaterialProfile(code: string, customerId = '') {
  const q = code.trim()
  if (!q) return null
  try {
    const qs = new URLSearchParams({ code: q })
    if (customerId.trim()) qs.set('customer_id', customerId.trim())
    const hit = await apiFetch<{
      material_code: string
      material_name: string
      spec: string
      known_material?: boolean
      match_hint?: string
    }>(`${BASE}/material-profile?${qs}`)
    if (!hit?.known_material && !(hit?.material_name || hit?.spec)) return null
    return {
      material_code: hit.material_code || q,
      material_name: hit.material_name || '',
      spec: hit.spec || '',
      match_hint: hit.match_hint || '',
    }
  } catch {
    // 兜底：仍查库存产品档案
    const res = await fetchStockProducts({ q, active_only: false, limit: 20 })
    const hit = (res.items || []).find((item) => item.material_code.trim().toLowerCase() === q.toLowerCase())
    if (!hit) return null
    return { material_code: hit.material_code, material_name: hit.material_name || '', spec: hit.spec || '', match_hint: '' }
  }
}

const profileCode = new WeakMap<BatchInboundLine, string>()

/** 按物料编码带出品名、规格（档案 → BOM）。换料号时覆盖；同一料号已手改过的不覆盖。 */
export async function applyMaterialProfile(row: BatchInboundLine, customerId = '') {
  const code = (row.material_code || '').trim()
  if (!code) return
  const prev = profileCode.get(row) || ''
  const codeChanged = !!prev && prev !== code
  if (!codeChanged && (row.material_name || '').trim() && (row.spec || '').trim()) {
    profileCode.set(row, code)
    return
  }
  const hit = await lookupMaterialProfile(code, customerId)
  if (!hit) {
    profileCode.set(row, code)
    return
  }
  if (hit.material_code && hit.material_code !== code) row.material_code = hit.material_code
  profileCode.set(row, row.material_code || code)
  if (codeChanged || !(row.material_name || '').trim()) row.material_name = hit.material_name
  if (codeChanged || !(row.spec || '').trim()) row.spec = hit.spec
}

export async function downloadInboundTemplate() {
  const blob = await whBlob('/inbound-template')
  downloadBlob(blob, '来料导入模板.xlsx')
}

export async function fetchOrderIssuePreview(lineKey: string) {
  return apiFetch<OrderIssuePreview>(`${BASE}/orders/${encodeURIComponent(lineKey)}/issue-preview`)
}

export async function batchIssueOrder(
  lineKey: string,
  lines: Array<{ material_id: number; qty: number; process?: string; department?: string; remark?: string }>,
  opts: { remark?: string; giver?: string; receiver?: string } | string = '',
) {
  const options = typeof opts === 'string' ? { remark: opts } : opts
  return apiFetch<BatchOperationResult>(`${BASE}/orders/${encodeURIComponent(lineKey)}/batch-issue`, {
    method: 'POST',
    body: JSON.stringify({
      lines,
      remark: options.remark || '',
      skip_shortage: true,
      giver: options.giver || '',
      receiver: options.receiver || '',
    }),
  })
}

export async function downloadOrderIssueTemplate(lineKey: string, filename?: string) {
  const blob = await whBlob(`/orders/${encodeURIComponent(lineKey)}/issue-template`)
  downloadBlob(blob, filename || `发料_${lineKey}.xlsx`)
}

export async function parseIssueExcel(lineKey: string, file: File) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`/api${BASE}/orders/${encodeURIComponent(lineKey)}/batch-issue/parse-excel`, {
    method: 'POST',
    headers: token ? { 'X-Auth-Token': token } : {},
    body: form,
  })
  if (!res.ok) {
    let msg = '解析失败'
    try {
      const data = await res.json()
      const detail = data.detail ?? data.message
      msg = typeof detail === 'string' ? detail : msg
    } catch {
      /* ignore */
    }
    throw new Error(msg)
  }
  return res.json() as Promise<BatchIssueParseResult>
}

export async function syncWarehouseShare() {
  return apiFetch<{ message?: string; files?: Array<{ status: string }> }>(`${BASE}/sync-now`, {
    method: 'POST',
    // 多客户进销表 + 归档，可能超过默认 20s
    timeoutMs: 180000,
  })
}

export async function createStockIn(materialId: number, qty: number, remark = '') {
  return apiFetch(`${BASE}/stock-in`, {
    method: 'POST',
    body: JSON.stringify({ material_id: materialId, qty, remark }),
  })
}

export async function createIssue(materialId: number, qty: number, department: string, remark = '') {
  return apiFetch(`${BASE}/issues`, {
    method: 'POST',
    body: JSON.stringify({ material_id: materialId, qty, department, remark }),
  })
}

export async function confirmReturn(id: number) {
  return apiFetch(`${BASE}/returns/${id}/confirm`, { method: 'POST' })
}

export async function rejectReturn(id: number, remark = '') {
  return apiFetch(`${BASE}/returns/${id}/reject?remark=${encodeURIComponent(remark)}`, {
    method: 'POST',
  })
}

export async function confirmIssue(id: number) {
  return apiFetch(`${BASE}/issues/${id}/confirm`, { method: 'POST' })
}

export async function rejectIssue(id: number, remark = '') {
  return apiFetch(`${BASE}/issues/${id}/reject?remark=${encodeURIComponent(remark)}`, {
    method: 'POST',
  })
}

export async function reverseIssue(id: number) {
  return apiFetch(`${BASE}/issues/${id}/reverse`, { method: 'POST' })
}

export async function reverseReturn(id: number) {
  return apiFetch(`${BASE}/returns/${id}/reverse`, { method: 'POST' })
}

export async function createReturn(materialId: number, qty: number, remark = '') {
  return apiFetch(`${BASE}/returns`, {
    method: 'POST',
    body: JSON.stringify({ material_id: materialId, qty, remark }),
  })
}

export async function fetchLineSideStock(
  binOrOpts:
    | string
    | {
        bin?: string
        q?: string
        customer_code?: string
        so_no?: string
      } = '',
  q = '',
) {
  const opts =
    typeof binOrOpts === 'string'
      ? { bin: binOrOpts, q }
      : {
          bin: binOrOpts.bin || '',
          q: binOrOpts.q || '',
          customer_code: binOrOpts.customer_code || '',
          so_no: binOrOpts.so_no || '',
        }
  const qs = new URLSearchParams()
  if (opts.bin) qs.set('bin', opts.bin)
  if (opts.q) qs.set('q', opts.q)
  if (opts.customer_code) qs.set('customer_code', opts.customer_code)
  if (opts.so_no) qs.set('so_no', opts.so_no)
  const s = qs.toString()
  return apiFetch<{
    bins: Array<{ code: string; name: string; process_label?: string }>
    items: Array<{
      id: number
      bin: string
      bin_name: string
      process_label?: string
      customer_code?: string
      so_no?: string
      slot_label?: string
      material_code: string
      material_name: string
      spec: string
      unit: string
      qty: number
    }>
  }>(`${BASE}/line-side${s ? `?${s}` : ''}`)
}

export async function fetchDeptSummary() {
  return apiFetch<DeptSummary>(`${BASE}/dept/summary`)
}

export async function downloadWarehouseTemplate() {
  const blob = await whBlob('/template')
  downloadBlob(blob, '_模板.xlsx')
}

export async function exportWarehouseInventory() {
  const blob = await whBlob('/export-inventory')
  downloadBlob(blob, '库存导出.xlsx')
}
