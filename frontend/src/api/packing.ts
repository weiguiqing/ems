import { apiFetch } from '@/api/http'
import type { ScanRecord, ScanResult, ShipmentResult } from '@/types/order'

export async function fetchPendingScans(lineKey: string) {
  return apiFetch<ScanRecord[]>(
    `/packing/scans/${encodeURIComponent(lineKey)}?status=pending&limit=15`,
  )
}

export interface InboundScanItem {
  id: number
  barcode: string
  code_type?: string | null
  status: string
  status_label?: string
  operator?: string | null
  scanned_at?: string | null
  shipped_at?: string | null
  shipment_id?: number | null
  box_no?: string | null
}

export interface InboundDetailResult {
  line_key: string
  purchase_no: string
  model_code: string
  model_name: string
  pending_count: number
  shipped_count: number
  total: number
  items: InboundScanItem[]
}

export async function fetchInboundDetail(
  lineKey: string,
  opts?: { status?: string; keyword?: string; limit?: number },
) {
  const qs = new URLSearchParams()
  qs.set('status', opts?.status || 'all')
  if (opts?.keyword) qs.set('keyword', opts.keyword)
  qs.set('limit', String(opts?.limit ?? 5000))
  return apiFetch<InboundDetailResult>(
    `/packing/inbound-detail/${encodeURIComponent(lineKey)}?${qs.toString()}`,
  )
}

export async function exportInboundDetailBlob(
  lineKey: string,
  opts?: { status?: string; keyword?: string },
) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const qs = new URLSearchParams()
  qs.set('status', opts?.status || 'all')
  if (opts?.keyword) qs.set('keyword', opts.keyword)
  const res = await fetch(
    `/api/packing/inbound-detail/${encodeURIComponent(lineKey)}/export?${qs.toString()}`,
    { headers: token ? { 'X-Auth-Token': token } : {} },
  )
  if (!res.ok) {
    let msg = '导出入库明细失败'
    try {
      const data = await res.json()
      if (data?.detail) msg = typeof data.detail === 'string' ? data.detail : msg
    } catch {
      /* ignore */
    }
    throw new Error(msg)
  }
  const disposition = res.headers.get('Content-Disposition') || ''
  const star = disposition.match(/filename\*=UTF-8''([^;]+)/i)
  const plain = disposition.match(/filename="?([^";]+)"?/i)
  const filename = star
    ? decodeURIComponent(star[1])
    : plain
      ? decodeURIComponent(plain[1])
      : '入库明细.xlsx'
  const blob = await res.blob()
  return { blob, filename }
}

export async function submitScan(lineKey: string, barcode: string, operator: string) {
  return apiFetch<ScanResult>('/packing/scan', {
    timeoutMs: 45000,
    method: 'POST',
    body: JSON.stringify({ line_key: lineKey, barcode, operator }),
  })
}

export interface ShipInput {
  line_key: string
  ship_date: string
  qty?: number
  box_count?: number
  qty_per_box?: number
  logistics?: string
  remark?: string
  operator?: string
  ship_plan_id?: number
}

export async function confirmShipment(payload: ShipInput) {
  return apiFetch<ShipmentResult>('/packing/ship', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export interface ShipPackSpec {
  qty: number
  qty_per_box: number
  box_count?: number
}

export interface ShipMultiLineInput {
  line_key: string
  qty: number
  box_count?: number
  qty_per_box?: number
  box_ids?: number[]
  pack_specs?: ShipPackSpec[]
  remainder_qty?: number
}

export interface ShipMultiInput {
  customer_id: string
  ship_date: string
  logistics?: string
  remark?: string
  operator?: string
  ship_plan_id?: number
  lines: ShipMultiLineInput[]
}

export interface ShipMultiResult {
  slip_id: number
  slip_no: string
  customer_id: string
  customer_name: string
  ship_date: string
  logistics: string
  remark: string
  operator: string
  line_count: number
  total_qty: number
  shipment_ids: number[]
  approval_status?: string
  message?: string
}

export async function confirmMultiShipment(payload: ShipMultiInput) {
  return apiFetch<ShipMultiResult>('/packing/ship-multi', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function fetchLatestShipment(lineKey: string) {
  return apiFetch<ShipmentResult>(
    `/packing/shipments/latest?line_key=${encodeURIComponent(lineKey)}`,
  )
}

export interface ShipmentRevokeResult {
  id: number
  shipment_no: string
  line_key: string
  purchase_no: string
  qty: number
  restored_qty: number
  ship_date: string
  message: string
}

export async function revokeShipment(payload: { line_key?: string; shipment_id?: number }) {
  return apiFetch<ShipmentRevokeResult>('/packing/ship/revoke', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export interface ShipReconcileShipment {
  id: number
  shipment_no: string
  ship_date: string
  qty: number
  box_count: number
  qty_per_box?: number
  logistics?: string
  remark?: string
  operator?: string
  created_at?: string | null
}

export interface ShipReconcileResult {
  line_key: string
  purchase_no: string
  customer_name: string
  model_code: string
  model_name: string
  product_spec?: string
  order_qty: number
  inbound_qty: number
  pending_qty: number
  shipped_qty: number
  unshipped_qty: number
  balanced: boolean
  can_close: boolean
  status_label: string
  is_completed: boolean
  srm_delivery_qty: number
  srm_receive_qty: number
  srm_un_delivery_qty: number
  shipments: ShipReconcileShipment[]
}

export async function fetchShipReconcile(lineKey: string) {
  return apiFetch<ShipReconcileResult>(`/packing/reconcile/${encodeURIComponent(lineKey)}`)
}

export interface ShipBackfillInput {
  line_key: string
  /** 追加历史数量（优先） */
  add_qty?: number
  /** 兼容旧：补到目标累计 */
  target_shipped_qty?: number
  ship_date?: string
  remark?: string
  operator?: string
}

export interface ShipBackfillResult {
  shipment_id: number
  shipment_no: string
  line_key: string
  purchase_no: string
  added_qty: number
  target_shipped_qty: number
  shipped_qty: number
  pending_qty: number
  unshipped_qty: number
  order_qty: number
  ship_date: string
  message: string
}

/** 历史发货补录：对齐上线前客户已收（不影响生产扫码） */
export async function backfillHistoricalShip(payload: ShipBackfillInput) {
  return apiFetch<ShipBackfillResult>('/packing/ship/backfill', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export interface PendingShipApprovalItem {
  id: number
  shipment_no: string
  slip_id?: number | null
  line_key: string
  purchase_no: string
  customer_name: string
  product_goods_no: string
  product_goods_name: string
  qty: number
  ship_date: string
  box_count?: number
  qty_per_box?: number
  operator: string
  remark: string
  pack_note?: string
  approval_status: string
  created_at?: string | null
}

export interface PendingShipApprovalsResult {
  items: PendingShipApprovalItem[]
  can_approve: boolean
  approver_usernames: string[]
}

export async function fetchPendingShipApprovals(limit = 200) {
  return apiFetch<PendingShipApprovalsResult>(
    `/packing/ship/pending-approvals?limit=${limit}`,
  )
}

export interface ShipApproveInput {
  shipment_id?: number
  slip_id?: number
}

export interface ShipApproveResult {
  approved_count: number
  shipment_ids: number[]
  total_qty: number
  approver: string
  message: string
  slip_id?: number | null
  slip_no?: string
}

export async function approveShipment(payload: ShipApproveInput) {
  return apiFetch<ShipApproveResult>('/packing/ship/approve', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function approveMergeShipments(shipmentIds: number[]) {
  return apiFetch<ShipApproveResult>('/packing/ship/approve-merge', {
    method: 'POST',
    body: JSON.stringify({ shipment_ids: shipmentIds }),
  })
}

export interface ShipApproveReverseResult {
  reversed_count: number
  shipment_ids: number[]
  total_qty: number
  operator: string
  message: string
}

export async function reverseApproveShipment(payload: ShipApproveInput) {
  return apiFetch<ShipApproveReverseResult>('/packing/ship/approve/reverse', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export interface PendingShipLabelJob {
  key: string
  slip_id?: number | null
  shipment_id?: number | null
  slip_no: string
  purchase_no?: string
  customer_name: string
  ship_date: string
  operator: string
  line_count: number
  total_qty: number
  total_boxes: number
}

export interface PendingShipLabelsResult {
  items: PendingShipLabelJob[]
  slip_count: number
  label_count: number
  total_qty: number
}

export async function fetchPendingShipLabels(limit = 200) {
  return apiFetch<PendingShipLabelsResult>(
    `/packing/ship/pending-labels?limit=${limit}`,
  )
}

export interface PackBoxInfo {
  id: number
  box_no: string
  line_key: string
  purchase_no?: string
  goods_no?: string
  goods_name?: string
  qty: number
  qty_target: number
  status: string
  pack_mode?: string
  shipment_id?: number | null
  full?: boolean
  barcodes?: string[]
  sealed?: boolean
  printed?: boolean
  label_printed_at?: string | null
  label_printed_by?: string | null
}

export interface PackBoxStationState {
  box: PackBoxInfo | null
  sealed_boxes: PackBoxInfo[]
  records?: PackBoxInfo[]
  loose_pending: number
}

export function canResumePackBox(row: PackBoxInfo) {
  const st = (row.status || '').trim()
  if (st === 'awaiting' || st === 'shipped' || row.shipment_id) return false
  const qty = Number(row.qty || 0)
  const target = Number(row.qty_target || 0)
  if (st === 'open') return true
  if (st === 'sealed' && (!target || qty < target)) return true
  return false
}

export async function fetchPackingOrder(lineKey: string) {
  return apiFetch<{
    line_key: string
    purchase_no: string
    workorder_no?: string | null
    batch_pur_qty: number
    pending_ship_qty: number
    shipped_local_qty: number
    product_goods_no?: string
    product_goods_name?: string
    customer_name?: string
  }>(`/packing/order/${encodeURIComponent(lineKey)}`)
}

export interface PackingSearchOrder {
  line_key: string
  purchase_no: string
  workorder_no?: string | null
  customer_name?: string | null
  product_goods_no?: string | null
  product_goods_name?: string | null
  batch_pur_qty?: number
  pending_ship_qty?: number
}

export async function searchPackingOrders(
  keyword: string,
  limit = 20,
  category?: string,
) {
  const qs = new URLSearchParams()
  if (keyword.trim()) qs.set('keyword', keyword.trim())
  qs.set('limit', String(limit))
  const cat = (category || '').trim()
  if (cat) qs.set('category', cat)
  return apiFetch<PackingSearchOrder[]>(`/packing/search?${qs.toString()}`)
}

export async function fetchBoxTrace(boxNo: string, category?: string) {
  const qs = new URLSearchParams()
  const cat = (category || '').trim()
  if (cat) qs.set('category', cat)
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiFetch<{
    box_no: string
    qty: number
    qty_target?: number
    barcode_count: number
    pack_status?: string
    pack_status_label?: string
    status_label?: string
    purchase_no: string
    goods_no: string
    goods_name: string
    customer_name?: string
    ship_date?: string
    created_at?: string
    order_category?: string
    barcodes: Array<{ barcode: string; scanned_at?: string; operator?: string; status?: string }>
  }>(`/packing/box/${encodeURIComponent(boxNo)}${suffix}`)
}

export async function fetchPackBoxRecords(opts?: {
  keyword?: string
  status?: string
  limit?: number
}) {
  const qs = new URLSearchParams()
  qs.set('scan_only', 'true')
  if (opts?.keyword) qs.set('keyword', opts.keyword)
  if (opts?.status) qs.set('status', opts.status)
  qs.set('limit', String(opts?.limit ?? 300))
  return apiFetch<{
    items: PackBoxInfo[]
    matched_barcode?: string | null
    matched_box_no?: string | null
    barcode_hint?: string | null
  }>(`/packing/boxes?${qs.toString()}`)
}

export async function lookupPackBox(q: string, category?: string) {
  const qs = new URLSearchParams()
  qs.set('q', q)
  const cat = (category || '').trim()
  if (cat) qs.set('category', cat)
  return apiFetch<{
    box_no: string
    qty: number
    qty_target: number
    status: string
    status_label: string
    purchase_no: string
    goods_no: string
    goods_name: string
    matched_barcode: string
    order_category?: string
  }>(`/packing/box-lookup?${qs.toString()}`)
}

export async function fetchPackBoxCurrent(lineKey: string) {
  return apiFetch<PackBoxStationState>(
    `/packing/box/current?line_key=${encodeURIComponent(lineKey)}`,
  )
}

export async function openPackBox(lineKey: string, qtyTarget: number) {
  return apiFetch<PackBoxInfo>('/packing/box/open', {
    method: 'POST',
    body: JSON.stringify({ line_key: lineKey, qty_target: qtyTarget }),
  })
}

export async function setPackBoxQtyTarget(boxId: number, qtyTarget: number) {
  return apiFetch<PackBoxInfo>('/packing/box/set-target', {
    method: 'POST',
    body: JSON.stringify({ box_id: boxId, qty_target: qtyTarget }),
  })
}

export async function cancelEmptyPackBox(boxId: number) {
  return apiFetch<{ id: number; box_no: string; qty: number }>('/packing/box/cancel-empty', {
    method: 'POST',
    body: JSON.stringify({ box_id: boxId }),
  })
}

export async function sealPackBox(boxId: number) {
  return apiFetch<PackBoxInfo>('/packing/box/seal', {
    method: 'POST',
    body: JSON.stringify({ box_id: boxId }),
  })
}

export async function resumePackBox(boxId: number) {
  return apiFetch<PackBoxInfo>('/packing/box/resume', {
    method: 'POST',
    body: JSON.stringify({ box_id: boxId }),
  })
}

export async function absorbLooseIntoBox(boxId: number) {
  return apiFetch<PackBoxInfo & { absorbed?: number; remaining_loose?: number; sealed?: boolean }>(
    '/packing/box/absorb-loose',
    {
      method: 'POST',
      body: JSON.stringify({ box_id: boxId }),
    },
  )
}

export async function deletePackBox(boxId: number) {
  return apiFetch<{ id: number; box_no: string; qty: number }>(`/packing/box/${boxId}`, {
    method: 'DELETE',
  })
}

export async function deleteInboundScan(barcode: string) {
  return apiFetch<{
    barcode: string
    purchase_no: string
    box_no: string
    box_deleted: boolean
    box_remaining: number
  }>('/packing/scan/delete', {
    method: 'POST',
    body: JSON.stringify({ barcode }),
  })
}

export function isBoxLabelPrinted(row?: { printed?: boolean; label_printed_at?: string | null } | null) {
  return !!(row?.printed || row?.label_printed_at)
}

const BOX_LABEL_PRINT_V = '7'
const BOX_LABEL_FRAME_ID = 'ems-box-label-print-frame'
const LOCAL_LABEL_AGENT = 'http://127.0.0.1:18999'
const LABEL_STATION_KEY = 'ems_label_station_id'
const AUTH_USER_KEY = 'ems_current_user'

/** 工位号只认登录账号；误填「姓名 (账号)」时取括号内账号。 */
function normalizeStationId(raw: string): string {
  let s = (raw || '').trim()
  if (!s) return ''
  const m = s.match(/\(([^()]*)\)\s*$/)
  if (m && m[1].trim()) s = m[1].trim()
  return s.slice(0, 64)
}

/** 从当前登录账号取工位号（两台电脑用不同账号登录即分开出标签）。 */
function stationIdFromLogin(): string {
  try {
    const raw = localStorage.getItem(AUTH_USER_KEY) || ''
    const u = raw ? JSON.parse(raw) : null
    return normalizeStationId(String(u?.username || ''))
  } catch {
    return ''
  }
}

/**
 * 打印工位号 = 当前登录账号。
 * 装箱助手 local_station_id.txt 必须写成同一个账号名。
 * 仅当本地显式覆盖时才用 LABEL_STATION_KEY（一般不用）。
 */
export function getLabelStationId(): string {
  const override = normalizeStationId(localStorage.getItem(LABEL_STATION_KEY) || '')
  if (override) return override
  return stationIdFromLogin()
}

export function setLabelStationId(name: string): string {
  const id = normalizeStationId(name)
  if (!id) {
    localStorage.removeItem(LABEL_STATION_KEY)
    return getLabelStationId()
  }
  localStorage.setItem(LABEL_STATION_KEY, id)
  return id
}

/** 清除手动覆盖，恢复按登录账号。 */
export function clearLabelStationOverride(): void {
  localStorage.removeItem(LABEL_STATION_KEY)
}

export function boxLabelPrintUrl(boxNo: string, opts?: { autoprint?: boolean }) {
  const no = (boxNo || '').trim()
  const q = new URLSearchParams()
  q.set('box_no', no)
  q.set('v', BOX_LABEL_PRINT_V)
  if (opts?.autoprint) q.set('autoprint', '1')
  return `/static/ship_label.html?${q.toString()}`
}

export function openBoxLabelPrint(boxNo: string) {
  const no = (boxNo || '').trim()
  if (!no) return
  // 手动打印：打开预览页
  window.open(boxLabelPrintUrl(no), '_blank')
}

function abortAfter(ms: number): AbortSignal {
  if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
    return AbortSignal.timeout(ms)
  }
  const c = new AbortController()
  window.setTimeout(() => c.abort(), ms)
  return c.signal
}

async function enqueueServerLabelPrint(boxNo: string): Promise<boolean> {
  const token = localStorage.getItem('ems_auth_token') || ''
  const stationId = getLabelStationId()
  try {
    const res = await fetch(`/api/packing/box-label/${encodeURIComponent(boxNo)}/queue-print`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { 'X-Auth-Token': token } : {}),
      },
      body: JSON.stringify({ station_id: stationId }),
      signal: abortAfter(8000),
    })
    if (!res.ok) return false
    const data = await res.json().catch(() => ({}))
    return !!(data && data.ok)
  } catch {
    return false
  }
}

async function cancelServerLabelPrint(boxNo: string, detail = 'local_printed'): Promise<void> {
  const token = localStorage.getItem('ems_auth_token') || ''
  try {
    await fetch(`/api/packing/box-label/${encodeURIComponent(boxNo)}/queue-cancel`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { 'X-Auth-Token': token } : {}),
      },
      body: JSON.stringify({ detail }),
      signal: abortAfter(5000),
    })
  } catch {
    /* ignore */
  }
}

async function tryLocalSilentPrint(boxNo: string): Promise<boolean> {
  const token = localStorage.getItem('ems_auth_token') || ''
  try {
    const health = await fetch(`${LOCAL_LABEL_AGENT}/health`, {
      method: 'GET',
      signal: abortAfter(1200),
      // @ts-expect-error Chromium Local Network Access
      targetAddressSpace: 'loopback',
    })
    if (!health.ok) return false
    const res = await fetch(`${LOCAL_LABEL_AGENT}/print`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { 'X-Auth-Token': token } : {}),
      },
      body: JSON.stringify({ box_no: boxNo, token }),
      signal: abortAfter(8000),
      // @ts-expect-error Chromium Local Network Access
      targetAddressSpace: 'loopback',
    })
    if (!res.ok) return false
    const data = await res.json().catch(() => ({}))
    return !!(data && data.ok)
  } catch {
    return false
  }
}

function browserPrintFallback(boxNo: string, timeoutMs: number): Promise<void> {
  const no = boxNo
  return new Promise((resolve) => {
    let settled = false
    const done = () => {
      if (settled) return
      settled = true
      window.removeEventListener('message', onMsg)
      window.clearTimeout(timer)
      resolve()
    }
    const onMsg = (e: MessageEvent) => {
      const t = e?.data?.type
      const bn = String(e?.data?.box_no || '')
      if (bn !== no) return
      if (t === 'ems-box-label-printed' || t === 'ems-box-label-print-done') done()
    }
    window.addEventListener('message', onMsg)
    const timer = window.setTimeout(done, timeoutMs)
    // 专用小窗比 iframe 更容易被打印机驱动接手；若 Chrome 开了 kiosk-printing 会直接出纸
    const w = window.open(
      `${boxLabelPrintUrl(no, { autoprint: true })}&t=${Date.now()}`,
      'ems_box_label_print',
      'popup=yes,width=420,height=480,left=60,top=60',
    )
    if (!w) {
      let iframe = document.getElementById(BOX_LABEL_FRAME_ID) as HTMLIFrameElement | null
      if (!iframe) {
        iframe = document.createElement('iframe')
        iframe.id = BOX_LABEL_FRAME_ID
        iframe.setAttribute('title', 'box-label-print')
        iframe.style.cssText =
          'position:fixed;left:-10000px;top:0;width:360px;height:420px;border:0;opacity:0;pointer-events:none;z-index:-1;'
        document.body.appendChild(iframe)
      }
      iframe.src = `${boxLabelPrintUrl(no, { autoprint: true })}&t=${Date.now()}`
    }
  })
}

/**
 * 满箱自动打印（尽快返回，避免卡住扫码页导致「请求超时」）：
 * 1) 入队给同工位装箱助手
 * 2) 试本机 18999（短超时）
 * 3) 已入队则交给助手，不再长时间等待；未入队才浏览器出纸
 */
export async function printBoxLabelDirect(boxNo: string, opts?: { timeoutMs?: number }): Promise<void> {
  const no = (boxNo || '').trim()
  if (!no) return
  const timeoutMs = Math.max(3000, Math.min(12000, Number(opts?.timeoutMs || 8000)))
  const queued = await enqueueServerLabelPrint(no)
  if (await tryLocalSilentPrint(no)) {
    await cancelServerLabelPrint(no, 'local_18999_printed')
    try {
      const token = localStorage.getItem('ems_auth_token') || ''
      await fetch(`/api/packing/box-label/${encodeURIComponent(no)}/printed`, {
        method: 'POST',
        headers: token ? { 'X-Auth-Token': token } : {},
        signal: abortAfter(5000),
      })
    } catch {
      /* ignore */
    }
    return
  }
  // 助手在跑且工位正确时 1～2 秒内会出纸；这里不阻塞扫码
  if (queued) return
  await browserPrintFallback(no, timeoutMs)
}

export function onBoxLabelPrinted(handler: (boxNo: string) => void) {
  const fn = (e: MessageEvent) => {
    if (e?.data?.type === 'ems-box-label-printed' && e.data.box_no) {
      handler(String(e.data.box_no))
    }
  }
  window.addEventListener('message', fn)
  return () => window.removeEventListener('message', fn)
}

export interface ShipmentRecordRow {
  id: number
  shipment_no: string
  slip_id?: number | null
  slip_no?: string
  line_key: string
  purchase_no: string
  customer_name?: string
  product_goods_no?: string
  product_goods_name?: string
  qty: number
  ship_date: string
  box_count: number
  qty_per_box?: number
  logistics?: string
  remark?: string
  operator?: string
  approval_status?: string
  status_label?: string
  approved_by?: string
  approved_at?: string | null
  created_at?: string | null
}

export interface PackBoxLookupDetail {
  box_no: string
  qty?: number
  qty_target?: number
  barcode_count?: number
  pack_status?: string
  pack_status_label?: string
  status_label?: string
  purchase_no?: string
  goods_no?: string
  goods_name?: string
  customer_name?: string
  customer_code?: string
  matched_barcode?: string
  shipment_no?: string
  order_category?: string
  barcodes?: Array<{ barcode: string; scanned_at?: string; operator?: string; status?: string }>
}

export interface ShipmentRecordLookup {
  lookup_type: string
  found: boolean
  scan: {
    barcode: string
    status: string
    status_label: string
    line_key: string
    purchase_no: string
    product_goods_no?: string
    product_goods_name?: string
    customer_name?: string
    operator?: string
    scanned_at?: string | null
    shipped_at?: string | null
    shipment_id?: number | null
    box_id?: number | null
    box_no?: string
  } | null
  box?: PackBoxLookupDetail | null
  shipment: ShipmentRecordRow | null
  batch_barcodes: Array<{
    barcode: string
    operator?: string
    scanned_at?: string | null
    shipped_at?: string | null
    status?: string
    status_label?: string
  }>
  batch_total: number
  message?: string
}

export async function fetchShipmentRecords(opts?: {
  keyword?: string
  status?: string
  limit?: number
}) {
  const qs = new URLSearchParams()
  if (opts?.keyword) qs.set('keyword', opts.keyword)
  if (opts?.status) qs.set('status', opts.status)
  qs.set('limit', String(opts?.limit ?? 200))
  return apiFetch<{
    items: ShipmentRecordRow[]
    highlight_id?: number | null
    matched_barcode?: string
    matched_shipment_no?: string
    barcode_hint?: string
  }>(`/packing/outbound-batches?${qs.toString()}`)
}

export type OutboundBatchBox = {
  box_id: number
  box_no: string
  qty: number
  status?: string
  status_label?: string
  barcodes: Array<{
    barcode: string
    operator?: string
    scanned_at?: string | null
    shipped_at?: string | null
    status?: string
    status_label?: string
  }>
}

export async function fetchOutboundBatchDetail(shipmentId: number) {
  return apiFetch<
    ShipmentRecordRow & {
      boxes: OutboundBatchBox[]
      box_nos: string[]
      barcode_total: number
    }
  >(`/packing/outbound-batches/${shipmentId}`)
}

export async function resolveOutboundBox(code: string) {
  return apiFetch<{
    box_id: number
    box_no: string
    qty: number
    status: string
    status_label: string
    line_key: string
    purchase_no: string
    product_goods_no?: string
    product_goods_name?: string
    customer_name?: string
    can_ship: boolean
    shipment_id?: number | null
    open_batch?: ShipmentRecordRow | null
  }>('/packing/outbound-batches/resolve-box', {
    method: 'POST',
    body: JSON.stringify({ code }),
  })
}

export async function scanOutboundBox(code: string, shipmentId?: number | null) {
  return apiFetch<{
    created: boolean
    added_qty: number
    box_no: string
    message: string
    batch: ShipmentRecordRow & {
      boxes: OutboundBatchBox[]
      box_nos: string[]
      barcode_total: number
    }
  }>('/packing/outbound-batches/scan-box', {
    method: 'POST',
    body: JSON.stringify({
      code,
      shipment_id: shipmentId || undefined,
    }),
  })
}

export async function lookupShipmentRecord(q: string) {
  return apiFetch<ShipmentRecordLookup>(
    `/packing/shipment-records/lookup?q=${encodeURIComponent(q)}`,
  )
}

export async function fetchShipmentRecordBarcodes(shipmentId: number) {
  return apiFetch<{
    shipment: ShipmentRecordRow
    total: number
    items: ShipmentRecordLookup['batch_barcodes']
  }>(`/packing/shipment-records/${shipmentId}/barcodes`)
}

export async function exportShipmentRecordBlob(shipmentId: number) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const res = await fetch(`/api/packing/shipment-records/${shipmentId}/export`, {
    headers: token ? { 'X-Auth-Token': token } : {},
  })
  if (!res.ok) {
    let msg = '导出批次板码失败'
    try {
      const data = await res.json()
      if (data?.detail) msg = typeof data.detail === 'string' ? data.detail : msg
    } catch {
      /* ignore */
    }
    throw new Error(msg)
  }
  const cd = res.headers.get('Content-Disposition') || ''
  const star = cd.match(/filename\*=UTF-8''([^;]+)/i)
  const plain = cd.match(/filename="([^"]+)"/i)
  const filename = decodeURIComponent(star?.[1] || plain?.[1] || `批次板码_${shipmentId}.xlsx`)
  return { blob: await res.blob(), filename }
}

/** 扫满/封箱后弹窗，让操作员重填下一箱数量。取消则停在批次记录。 */
export async function promptNextBoxQty(sealedNo: string, defaultQty: number): Promise<number | null> {
  try {
    const { ElMessageBox } = await import('element-plus')
    const { value } = await ElMessageBox.prompt(
      `本箱 ${sealedNo} 已封好。请设置下一箱数量后继续扫。`,
      '下一箱装多少？',
      {
        confirmButtonText: '确认下一箱数量',
        cancelButtonText: '先停一下',
        inputValue: String(Math.max(1, Number(defaultQty) || 60)),
        inputPattern: /^[1-9]\d{0,4}$/,
        inputErrorMessage: '请输入大于 0 的整数',
      },
    )
    const n = Number(value)
    return n > 0 ? n : null
  } catch {
    return null
  }
}
