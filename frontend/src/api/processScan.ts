import { apiFetch } from '@/api/http'

export type ProcessStation =
  | 'plugin'
  | 'post_solder'
  | 'coating'
  | 'prep'
  | 'burn'
  | 'assy'
  | 'assy_fct'
  | 'smt'
  | 'pre_oven'
  | 'post_oven'
  | 'ict'
  | 'ate'
  | 'W01'
  | 'W07'
  | 'W10'
  | 'W13'
  | 'W14'
  | 'W15'
  | 'W16'
  | 'W17'
  | 'W21'
  | 'W24'
  | 'W26'
  | (string & {})

export interface ProcessScanResult {
  status: 'ok' | 'blocked' | 'already_scanned'
  message: string
  station?: string
  station_label?: string
  barcode?: string
  purchase_no?: string | null
  model_code?: string | null
  scanned_at?: string | null
  operator?: string | null
  id?: number
  mo_no?: string
  next_station?: string
  next_path?: string
  fail_station?: string
  fail_station_label?: string
  ready_for_fg?: boolean
  repair_id?: number
  repair_path?: string
  repair_status?: string
  aoi_result?: string
  ict_result?: string
  pre_oven_aoi_result?: string
  pre_oven_confirm_required?: boolean
  pre_oven_fail_reason?: string
  pre_oven_fail_items?: PreOvenFailItem[]
}

export interface PreOvenFailItem {
  ref: string
  part_type?: string
  part_type_zh?: string
  defect?: string
  defect_zh?: string
  label: string
}

export interface SmtScanResult {
  status: 'ok' | 'blocked' | 'already_scanned' | 'already_aoi'
  message: string
  barcode?: string
  purchase_no?: string | null
  model_code?: string | null
  scanned_at?: string | null
  operator?: string | null
  id?: number
  aoi_result?: string
  is_new?: boolean
}

export interface ProcessScanList {
  purchase_no: string
  station: string
  total: number
  /** 按板码去重后的本站已扫（右上角用这个） */
  total_distinct?: number
  items: Array<{
    id: number
    barcode: string
    station: string
    station_label: string
    model_code?: string | null
    operator?: string | null
    scanned_at?: string | null
    ori_result?: string | null
    manual_result?: string | null
    final_result?: string | null
  }>
}

export async function submitProcessScan(payload: {
  station: ProcessStation
  barcode: string
  purchase_no?: string
  model_code?: string
  /** 同料多行：锁本销售行，禁止整料号合计 */
  line_key?: string
  batch_pur_qty?: number
  operator?: string
  material_lot?: string
  material_code?: string
  /** 插件绑定模式：多物料序列号 */
  material_lots?: string[]
  /** 与 material_lots 一一对应的手输校验关键字 */
  material_lot_rules?: string[]
  result?: 'pass' | 'fail' | string
}) {
  return apiFetch<ProcessScanResult>('/process-scan/scan', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 绑料锁主码前：本站已扫过的主码直接拦下 */
export async function checkBindMainBarcode(payload: {
  station: ProcessStation
  barcode: string
  purchase_no?: string
}) {
  return apiFetch<ProcessScanResult>('/process-scan/check-bind-main', {
    method: 'POST',
    body: JSON.stringify(payload),
    timeoutMs: 12000,
  })
}

/** 绑料扫副码：关键字符 + 该副码上一道是否已过 */
export async function checkBindSubBarcode(payload: {
  station: ProcessStation
  barcode: string
  rule?: string
  purchase_no?: string
  main_barcode?: string
}) {
  return apiFetch<ProcessScanResult>('/process-scan/check-bind-sub', {
    method: 'POST',
    body: JSON.stringify(payload),
    timeoutMs: 12000,
  })
}

export type BindRecord = {
  id: number
  barcode: string
  station: string
  station_label: string
  material_lot: string
  material_code: string
  purchase_no: string
  mo_no: string
  model_code: string
  operator: string
  scanned_at: string
}

export async function fetchBindRecords(
  opts: {
    barcode?: string
    station?: string
    purchase_no?: string
    material_lot?: string
    material_code?: string
    keyword?: string
    date_from?: string
    date_to?: string
    limit?: number
  } = {},
) {
  const p = new URLSearchParams()
  if (opts.barcode) p.set('barcode', opts.barcode)
  if (opts.station) p.set('station', opts.station)
  if (opts.purchase_no) p.set('purchase_no', opts.purchase_no)
  if (opts.material_lot) p.set('material_lot', opts.material_lot)
  if (opts.material_code) p.set('material_code', opts.material_code)
  if (opts.keyword) p.set('keyword', opts.keyword)
  if (opts.date_from) p.set('date_from', opts.date_from)
  if (opts.date_to) p.set('date_to', opts.date_to)
  if (opts.limit) p.set('limit', String(opts.limit))
  const qs = p.toString() ? `?${p.toString()}` : ''
  return apiFetch<{ items: BindRecord[] }>(`/process-scan/binds${qs}`)
}

export async function deleteBindRecord(id: number) {
  return apiFetch<{ status: string; message: string; item?: BindRecord }>(`/process-scan/binds/${id}`, {
    method: 'DELETE',
  })
}

/** 扫副码解绑：只解这一条，解后可再绑任意主码 */
export async function unbindSubBarcode(payload: { barcode: string; station?: string }) {
  return apiFetch<{
    status: string
    message: string
    item?: BindRecord & { barcode: string; material_lot: string }
  }>('/process-scan/unbind-sub', {
    method: 'POST',
    body: JSON.stringify(payload),
    timeoutMs: 12000,
  })
}

export async function fetchWipBoard(opts: { q?: string; station?: string; purchase_no?: string; limit?: number } = {}) {
  const p = new URLSearchParams()
  if (opts.q) p.set('q', opts.q)
  if (opts.station) p.set('station', opts.station)
  if (opts.purchase_no) p.set('purchase_no', opts.purchase_no)
  if (opts.limit) p.set('limit', String(opts.limit))
  const qs = p.toString() ? `?${p.toString()}` : ''
  return apiFetch<{
    items: Array<{
      barcode: string
      purchase_no: string
      model_code: string
      station: string
      station_label: string
      state: string
      operator: string
      scanned_at: string
      repair_id?: number | null
      fail_station?: string
    }>
    summary: Array<{ station: string; station_label: string; qty: number }>
    mo_issued: Array<{
      mo_no: string
      so_no: string
      material_code: string
      qty: number
      issued_sets: number
      fg_qty: number
    }>
    total: number
  }>(`/process-scan/wip${qs}`)
}

export type RepairLifecycle =
  | 'open'
  | 'repairing'
  | 'wait_qa'
  | 'wait_retest'
  | 'closed_ok'
  | 'closed'

export type RepairLifecycleCounts = {
  open: number
  repairing: number
  wait_qa: number
  wait_retest: number
  closed_ok: number
  open_loop: number
}

export type RepairTicket = {
  id: number
  barcode: string
  fail_station: string
  fail_station_label: string
  /** smt / dip / test / assy */
  repair_segment?: string
  purchase_no: string
  model_code: string
  status: string
  status_label?: string
  /** 品质全链路：open / repairing / wait_qa / wait_retest / closed_ok */
  lifecycle?: RepairLifecycle | string
  lifecycle_label?: string
  aoi_final?: string
  retest_hint?: string
  desk_path?: string
  qa_path?: string
  aoi_path?: string
  remark: string
  defect_symptom?: string
  repair_refdes?: string
  repair_action?: string
  opened_by: string
  started_by?: string
  closed_by: string
  opened_at: string
  /** 不良当时时间（AOI/ATE tested_at；人工送修=开单时刻） */
  defect_at?: string
  /** AOI 复判判定人 */
  judge_by?: string
  operator_no?: string
  operator_name?: string
  started_at?: string
  closed_at: string
  has_repair_log?: boolean
  /** aoi = SMT-AOI FAIL 尚未开维修单 */
  source?: string
  aoi_id?: number
  /** AOI 解析：现象 / 位号 / 配对 */
  defect_phenomenon?: string
  defect_refdes?: string
  defect_pairs?: string
  defect_images?: string[]
  defect_image_hint?: string
  /** 本票申补列表徽标：补料中 / 料已到 */
  supp_badge?: string
  supp_tone?: string
  supp_progress_label?: string
  line_side_name?: string
}

export type RepairSegment = 'smt' | 'dip' | 'test' | 'assy'

export async function fetchRepairTickets(
  opts: {
    status?: string
    barcode?: string
    purchase_no?: string
    so_id?: number
    /** smt / dip / test / assy（整机） */
    segment?: RepairSegment | string
    keyword?: string
    date_from?: string
    date_to?: string
    limit?: number
    with_lifecycle?: boolean
    with_counts?: boolean
  } = {},
) {
  const p = new URLSearchParams()
  if (opts.status) p.set('status', opts.status)
  if (opts.barcode) p.set('barcode', opts.barcode)
  if (opts.purchase_no) p.set('purchase_no', opts.purchase_no)
  if (opts.so_id) p.set('so_id', String(opts.so_id))
  if (opts.segment) p.set('segment', String(opts.segment))
  if (opts.keyword) p.set('keyword', opts.keyword)
  if (opts.date_from) p.set('date_from', opts.date_from)
  if (opts.date_to) p.set('date_to', opts.date_to)
  if (opts.limit) p.set('limit', String(opts.limit))
  if (opts.with_lifecycle) p.set('with_lifecycle', 'true')
  if (opts.with_counts) p.set('with_counts', 'true')
  const qs = p.toString() ? `?${p.toString()}` : ''
  return apiFetch<{ items: RepairTicket[]; counts?: RepairLifecycleCounts }>(
    `/process-scan/repairs${qs}`,
  )
}

export async function startRepairTicket(payload: {
  barcode?: string
  ticket_id?: number
  /** 本维修台分段，后端拒跨段开工 */
  segment?: RepairSegment | string
}) {
  return apiFetch<{ status: string; message: string; ticket: RepairTicket }>('/process-scan/repairs/start', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function completeRepairWork(payload: {
  barcode?: string
  ticket_id?: number
  defect_symptom: string
  repair_refdes: string
  repair_action: string
  /** 扫工号锁定的维修员（工号 姓名） */
  repairer: string
}) {
  return apiFetch<{
    status: string
    message: string
    ticket: RepairTicket
    next_path?: string
  }>('/process-scan/repairs/complete', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 设备不良清单点编码：开维修单并留档 */
export async function recordRepairFromDevice(payload: {
  barcode: string
  fail_station?: string
  purchase_no?: string
  model_code?: string
  remark?: string
  defect_symptom: string
  repair_refdes: string
  repair_action: string
}) {
  return apiFetch<{
    status: string
    message: string
    ticket: RepairTicket
    next_path?: string
  }>('/process-scan/repairs/record', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export type RepairPart = {
  id?: number
  ticket_id?: number
  material_code: string
  material_name?: string
  spec?: string
  refdes?: string
  qty: number
  unit?: string
  remark?: string
  substituted_from?: string
}

export type RefdesMaterialHit = {
  refdes: string
  material_code: string
  material_name: string
  spec: string
  unit: string
  qty: number
  source: string
  substituted_from?: string
}

export async function fetchRepairParts(ticketId: number) {
  return apiFetch<{ items: RepairPart[] }>(`/process-scan/repairs/${ticketId}/parts`)
}

export async function saveRepairParts(ticketId: number, parts: RepairPart[]) {
  return apiFetch<{ status: string; items: RepairPart[] }>(`/process-scan/repairs/${ticketId}/parts`, {
    method: 'PUT',
    body: JSON.stringify({ ticket_id: ticketId, parts }),
  })
}

export async function lookupRefdesMaterials(payload: {
  model_code?: string
  purchase_no?: string
  refdes_list?: string[]
  refdes_text?: string
}) {
  return apiFetch<{ items: RefdesMaterialHit[] }>('/process-scan/repairs/refdes-materials', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function resolveRepairerBadge(employeeNo: string) {
  return apiFetch<{ status: string; employee_no: string; name: string; label: string }>(
    '/process-scan/repairs/resolve-repairer',
    {
      method: 'POST',
      body: JSON.stringify({ employee_no: employeeNo }),
    },
  )
}

export async function createRepairSupplement(
  ticketId: number,
  mountGroup = 'SMT',
  repairer = '',
) {
  return apiFetch<{ status: string; message: string; doc: Record<string, unknown> }>(
    '/process-scan/repairs/supplement',
    {
      method: 'POST',
      body: JSON.stringify({ ticket_id: ticketId, mount_group: mountGroup, repairer }),
    },
  )
}

export async function closeRepairTicket(payload: { barcode?: string; ticket_id?: number; clear_fail_scan?: boolean }) {
  return apiFetch<{
    status: string
    id: number
    barcode: string
    message: string
    fail_station?: string
    fail_station_label?: string
    retest_path?: string
  }>('/process-scan/repairs/close', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 后焊产线：炉前 AOI 真不良复判（独立于 /scan 热路径） */
export async function confirmPreOvenAoiLine(payload: {
  barcode: string
  action: 'pass' | 'fail'
  purchase_no?: string
  model_code?: string
  remark?: string
}) {
  return apiFetch<{
    status: string
    action: string
    barcode: string
    message: string
    gate_ok?: boolean
    fail_reason?: string
    already_confirmed?: boolean
  }>('/process-scan/pre-oven-aoi/line-confirm', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function submitSmtScan(payload: {
  barcode: string
  result: 'PASS' | 'FAIL' | string
  purchase_no?: string
  model_code?: string
  operator?: string
}) {
  return apiFetch<SmtScanResult>('/process-scan/smt', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

/** 补全历史缺机型扫码，刷新后订单列表数量可回显 */
export async function backfillProcessScanModels(limit = 50000) {
  const q = new URLSearchParams({ limit: String(limit) })
  return apiFetch<{
    status: string
    laser_scanned: number
    laser_fixed: number
    order_scanned: number
    order_filled: number
    order_skipped_multi_model: number
  }>(`/process-scan/backfill-model?${q}`, { method: 'POST' })
}

export async function fetchProcessScans(
  purchaseNo: string,
  opts: {
    station?: ProcessStation | ''
    keyword?: string
    /** 按机型料号计本站已扫；勿用 keyword（keyword 只搜板码） */
    model_code?: string
    /** 同料多行：按打印区间对齐本销售行 */
    line_key?: string
    batch_pur_qty?: number
    limit?: number
  } = {},
) {
  const q = new URLSearchParams()
  if (opts.station) q.set('station', opts.station)
  if (opts.keyword) q.set('keyword', opts.keyword)
  if (opts.model_code) q.set('model_code', opts.model_code)
  if (opts.line_key) q.set('line_key', opts.line_key)
  if (opts.batch_pur_qty != null && Number(opts.batch_pur_qty) > 0) {
    q.set('batch_pur_qty', String(opts.batch_pur_qty))
  }
  if (opts.limit) q.set('limit', String(opts.limit))
  return apiFetch<ProcessScanList>(
    `/process-scan/orders/${encodeURIComponent(purchaseNo)}?${q}`,
  )
}

export type ChainStep = {
  label: string
  station: string
  qty: number
  state: 'current' | 'done' | 'wait' | string
  path: string
}

export type ProcessStationOption = { id: string; label: string; legacy?: boolean }

/** 本厂工序清单（站名单源：后端 plant_station） */
export async function fetchProcessStations() {
  const rows = await apiFetch<ProcessStationOption[]>('/process-scan/stations')
  return Array.isArray(rows) ? rows : []
}

export function fetchOrderChain(q: string, modelCode?: string) {
  const p = new URLSearchParams()
  p.set('q', q)
  if (modelCode?.trim()) p.set('model_code', modelCode.trim())
  return apiFetch<{ purchase_no: string; mo_no: string; steps: ChainStep[] }>(
    `/process-scan/chain?${p.toString()}`,
  )
}

/** 工程工序强制的单码/绑料；mode 空表示旧单未设 */
export function fetchRequiredScanMode(opts: {
  purchase_no: string
  station: string
  model_code?: string
}) {
  const p = new URLSearchParams()
  p.set('purchase_no', (opts.purchase_no || '').trim())
  p.set('station', (opts.station || '').trim())
  if (opts.model_code?.trim()) p.set('model_code', opts.model_code.trim())
  return apiFetch<{
    purchase_no: string
    station: string
    model_code: string
    mode: '' | 'single' | 'bind'
    forced: boolean
  }>(`/process-scan/required-scan-mode?${p.toString()}`)
}

export function fetchRecentScans(station: string) {
  return apiFetch<{
    items: Array<{
      barcode: string
      purchase_no: string
      model_code: string
      operator: string
      scanned_at: string
      result?: 'pass' | 'fail' | string
      result_label?: string
      repair_id?: number | null
      repair_status?: string
    }>
  }>(`/process-scan/recent?station=${encodeURIComponent(station)}`)
}

export function fetchWaitingBoards(station: string) {
  return apiFetch<{
    items: Array<{
      barcode: string
      purchase_no: string
      model_code: string
      mo_no?: string
      wait_qty?: number
      so_id?: number | null
      hint?: string
    }>
  }>(`/process-scan/waiting?station=${encodeURIComponent(station)}`)
}

/** 本站未过站板码（选单/导出；勿在连扫热路径调用） */
export function fetchPendingBarcodes(
  station: string,
  opts: {
    purchase_no?: string
    model_code?: string
    line_key?: string
    batch_pur_qty?: number
    limit?: number
  } = {},
) {
  const q = new URLSearchParams()
  q.set('station', station)
  if (opts.purchase_no) q.set('purchase_no', opts.purchase_no)
  if (opts.model_code) q.set('model_code', opts.model_code)
  if (opts.line_key) q.set('line_key', opts.line_key)
  if (opts.batch_pur_qty != null && Number(opts.batch_pur_qty) > 0) {
    q.set('batch_pur_qty', String(opts.batch_pur_qty))
  }
  if (opts.limit) q.set('limit', String(opts.limit))
  return apiFetch<{
    purchase_no: string
    station: string
    model_code?: string
    mo_no?: string
    total: number
    done_count?: number
    candidate_count?: number
    items: Array<{
      barcode: string
      purchase_no: string
      model_code: string
      mo_no?: string
      wait_qty?: number
      so_id?: number | null
    }>
  }>(`/process-scan/pending-barcodes?${q}`, { timeoutMs: 60000 })
}

/** 服务端导出待过板码明细 xls（勿在连扫热路径调用） */
export async function exportPendingBarcodesExcel(
  station: string,
  opts: { purchase_no?: string; model_code?: string; limit?: number } = {},
) {
  const q = new URLSearchParams()
  q.set('station', station)
  if (opts.purchase_no) q.set('purchase_no', opts.purchase_no)
  if (opts.model_code) q.set('model_code', opts.model_code)
  if (opts.limit) q.set('limit', String(opts.limit))
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const res = await fetch(`/api/process-scan/pending-barcodes/export?${q}`, {
    method: 'GET',
    headers: token ? { 'X-Auth-Token': token } : {},
    cache: 'no-store',
  })
  if (!res.ok) {
    let msg = '导出待过板码失败'
    try {
      const j = await res.json()
      msg = j.detail || j.message || msg
    } catch {
      /* ignore */
    }
    throw new Error(typeof msg === 'string' ? msg : '导出待过板码失败')
  }
  const disposition = res.headers.get('Content-Disposition') || ''
  const star = disposition.match(/filename\*=UTF-8''([^;]+)/i)
  const plain = disposition.match(/filename="?([^";]+)"?/i)
  const filename = star
    ? decodeURIComponent(star[1])
    : plain
      ? decodeURIComponent(plain[1])
      : `${station}_待过板码.xls`
  const blob = await res.blob()
  return { blob, filename }
}
