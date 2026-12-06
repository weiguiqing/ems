import { apiFetch } from './http'

export type Mo = {
  id: number
  mo_no: string
  material_code: string
  material_name: string
  spec?: string
  components?: Array<{
    material_code: string
    material_name: string
    spec?: string
    required_qty: number
    issued_qty: number
    remain_qty: number
  }>
  components_label?: string
  qty: number
  status: string
  bom_model_id?: number | null
  source_plan_no?: string
  source_so_id?: number | null
  source_so_no?: string
  work_line?: string
  work_line_smt?: string
  work_line_dip?: string
  work_team?: string
  issued_sets?: number
  qa_pass_qty?: number
  fg_qty?: number
}

export type MoWorkLineOption = {
  line_no: string
  line_name: string
  type: string
  type_label?: string
  label: string
  mo_count: number
}

export type MoWorkLineBoard = {
  total_mo: number
  unassigned: number
  smt_lines: MoWorkLineOption[]
  dip_lines: MoWorkLineOption[]
  lines: MoWorkLineOption[]
  default_work_line_smt?: string
  default_work_line_dip?: string
}

export type SmtBoardLine = {
  line_no: string
  line_name: string
  display_name: string
  index: number
  output: number
  ng: number
  pass: number
  yield_rate: number | null
  mo_count: number
  status: string
  status_label: string
  yield_alert?: boolean
  top_model: string
  top_purchase_no: string
  plan?: number
  attain_rate?: number | null
  orders: Array<{
    mo_no: string
    purchase_no: string
    model_code: string
    model_name: string
    qty: number
    status: string
  }>
}

export type SmtBoardData = {
  date: string
  shift: string
  shift_label: string
  generated_at: string
  yield_target?: number
  kpi: {
    output: number
    pass: number
    ng: number
    yield_rate: number | null
    active_orders: number
    running_lines?: number
    day_output?: number
    night_output?: number
    unmapped_aoi?: number
  }
  lines: SmtBoardLine[]
  day_shift_lines: SmtBoardLine[]
  night_shift_lines: SmtBoardLine[]
  charts: {
    model_defect: Array<{ model: string; output: number; pass: number; ng: number; yield_rate: number | null }>
    plan_vs_actual: Array<{ line: string; plan: number; actual: number }>
    efficiency_trend: Array<{ hour: string; output: number; ng: number; yield_rate: number | null; target: number }>
    defect_dist: Array<{ name: string; value: number }>
    anomaly_rank: Array<{ rank: number; name: string; ng: number; label: string }>
  }
}

export function fetchSmtBoard(params: { date?: string; shift?: string } = {}) {
  const qs = new URLSearchParams()
  if (params.date) qs.set('date', params.date)
  if (params.shift) qs.set('shift', params.shift)
  const s = qs.toString()
  return apiFetch<SmtBoardData>(`/production/smt-board${s ? `?${s}` : ''}`)
}

export type MaterialDoc = {
  id: number
  doc_no: string
  kind: string
  mo_id?: number
  mo_no: string
  source_so_id?: number | null
  source_so_no?: string
  customer_name?: string
  customer_code?: string
  external_po_no?: string
  delivery_date?: string
  salesperson?: string
  pcba_code?: string
  pcba_name?: string
  mo_qty?: number
  mo_unit?: string
  mo_due_date?: string
  work_line_smt?: string
  work_line_dip?: string
  mount_group?: string
  mount_group_label?: string
  line_wh_code?: string
  line_wh_name?: string
  status: string
  status_label?: string
  kind_label?: string
  source?: string
  ticket_id?: number | null
  supplement_category?: string
  supplement_category_label?: string
  shop_segment?: string
  dept_received?: boolean
  dept_received_by?: string
  dept_received_at?: string | null
  next_path?: string
  next_label?: string
  /** 列表轻载：明细行数（不带 lines 时） */
  line_count?: number
  /** 列表轻载：料号索引，供搜索 */
  material_codes?: string[]
  /** 生产指挥台节拍（仓库跟拍） */
  pmc_beat_rank?: number
  pmc_beat_label?: string
  pmc_beat_planned?: boolean
  pmc_beat_plan_today?: number
  pmc_beat_line_no?: string
  pmc_beat_sort_order?: number
  lines?: Array<{
    id?: number
    material_code: string
    material_name: string
    spec?: string
    unit?: string
    position?: string
    qty_per?: number | null
    qty: number
    received_qty?: number
  }>
}

export type QaDoc = {
  id: number
  qa_no: string
  mo_id?: number
  mo_no: string
  source_so_id?: number | null
  source_so_no?: string
  material_code?: string
  material_name?: string
  mo_qty?: number
  mo_fg_qty?: number
  mo_issued_sets?: number
  mo_status?: string
  status: string
  status_label?: string
  result: string
  result_label?: string
  qty: number
  pass_qty: number
  fail_qty: number
  judged_by?: string
  judged_at?: string | null
  remark?: string
  created_by?: string
  created_at?: string
}

export type FgDoc = {
  id: number
  receipt_no: string
  mo_id?: number
  mo_no: string
  source_so_id?: number | null
  source_so_no?: string
  /** board=PCBA / finished=成品 */
  order_category?: string
  material_code: string
  qty: number
  status: string
  direct_outbound?: boolean
}

export function fetchMos(
  params: {
    q?: string
    status?: string
    so_id?: number
    work_line?: string
    page?: number
    page_size?: number
    limit?: number
  } = {},
) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.status) qs.set('status', params.status)
  if (params.so_id) qs.set('so_id', String(params.so_id))
  if (params.work_line) qs.set('work_line', params.work_line)
  if (params.page) qs.set('page', String(params.page))
  if (params.page_size) qs.set('page_size', String(params.page_size))
  if (params.limit) qs.set('limit', String(params.limit))
  const s = qs.toString()
  return apiFetch<{ items: Mo[]; total: number; page: number; page_size: number; work_line?: string }>(
    `/production/orders${s ? `?${s}` : ''}`,
  )
}

export function fetchMo(id: number) {
  return apiFetch<Mo>(`/production/orders/${id}`)
}

export function fetchMoWorkLineBoard(params: { q?: string; status?: string; so_id?: number } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.status) qs.set('status', params.status)
  if (params.so_id) qs.set('so_id', String(params.so_id))
  const s = qs.toString()
  return apiFetch<MoWorkLineBoard>(`/production/orders/work-line-board${s ? `?${s}` : ''}`)
}

/** 修改线体基本信息 */
export function updateMoWorkLine(body: {
  line_no: string
  line_name?: string
  type?: string
  new_line_no?: string
}) {
  return apiFetch<{
    ok: boolean
    item: { line_no: string; line_name: string; type: string; type_label?: string; label?: string }
  }>(`/production/orders/work-lines/update`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

/** 停用线体（无加工单时）；从加工单线体列表移除 */
export function deleteMoWorkLine(lineNo: string) {
  return apiFetch<{ ok: boolean; item: { line_no: string } }>(`/production/orders/work-lines/delete`, {
    method: 'POST',
    body: JSON.stringify({ line_no: lineNo }),
  })
}

export function createMo(body: Partial<Mo> & { material_code: string; qty: number; bom_model_id?: number }) {
  return apiFetch<Mo>('/production/orders', { method: 'POST', body: JSON.stringify(body) })
}

export function setMoStatus(id: number, status: string) {
  return apiFetch<Mo>(`/production/orders/${id}/status`, { method: 'POST', body: JSON.stringify({ status }) })
}

export function createMoFromPlan(
  planId: number,
  body: {
    line_id?: number
    work_line?: string
    work_line_smt?: string
    work_line_dip?: string
    work_team?: string
    lines?: Array<{
      plan_line_id: number
      qty: number
      work_line?: string
      work_line_smt?: string
      work_line_dip?: string
      work_team?: string
    }>
  } = {},
) {
  return apiFetch<{ items: Mo[]; issue_docs?: Array<{ id: number; doc_no: string }> }>(
    `/production/orders/from-plan/${planId}`,
    {
      method: 'POST',
      body: JSON.stringify(body),
    },
  )
}

export type PlanPushLine = {
  plan_line_id: number
  material_code: string
  material_name: string
  unit: string
  due_date: string
  bom_model_id?: number | null
  source_so_id?: number | null
  source_so_no: string
  plan_qty: number
  pushed_qty: number
  remain_qty: number
  push_qty: number
  can_push?: boolean
  active_mo_id?: number | null
  active_mo_no?: string
  work_line: string
  work_line_smt: string
  work_line_dip: string
  work_team: string
}

export type PlanPushMo = {
  id: number
  mo_no: string
  material_code: string
  material_name: string
  qty: number
  status: string
  status_label: string
  work_line: string
  work_line_smt?: string
  work_line_dip?: string
  work_team: string
  source_so_no: string
  source_plan_line_id?: number | null
  can_void: boolean
  block_hint?: string
}

export type WorkLineOption = {
  line_no: string
  line_name: string
  type: string
  type_label?: string
  label: string
}

export type ProcessRouteOption = {
  route_no: string
  route_name: string
  type: string
  type_label?: string
  label: string
}

export type PlanPushPreview = {
  plan_id: number
  plan_no: string
  status: string
  status_label: string
  lines: PlanPushLine[]
  remain_total: number
  default_work_line?: string
  default_work_line_smt?: string
  default_work_line_dip?: string
  work_line_options: string[]
  work_line_option_items?: WorkLineOption[]
  smt_line_options?: WorkLineOption[]
  dip_line_options?: WorkLineOption[]
  process_route_options?: ProcessRouteOption[]
  mos?: PlanPushMo[]
}

export function previewMoFromPlan(planId: number) {
  return apiFetch<PlanPushPreview>(`/production/orders/from-plan/${planId}/preview`)
}

export function registerMoBarcode(moId: number, barcode: string) {
  return apiFetch(`/production/orders/${moId}/barcodes`, {
    method: 'POST',
    body: JSON.stringify({ barcode }),
  })
}

export function fetchMoRuleCodes(moId: number) {
  return apiFetch<{
    mo_no: string
    purchase_no: string
    pcba: string
    day?: string
    seq_from?: number
    seq_to?: number
    suffix?: string
    rule?: string
    total_qty: number
    truncated: boolean
    fresh?: boolean
    items: Array<{
      barcode: string
      pcba: string
      work_order: string
      station?: string
      station_label?: string
    }>
  }>(`/production/orders/${moId}/rule-codes`)
}

export type MoPickLine = {
  material_code: string
  material_name?: string
  spec?: string
  required_qty: number
  issued_qty: number
  bom_remain_qty?: number
  line_side_qty?: number
  remain_qty: number
  stock_qty: number
  stock_owner?: string
  gap_qty: number
  suggest_qty: number
  mount_group?: string
  mount_group_label?: string
}

export type MoPickGroup = {
  key: string
  label: string
  remain_count: number
  short_count: number
  line_count: number
}

export type MoPickPreview = {
  mo_id: number
  mo_no: string
  material_code?: string
  material_name?: string
  qty: number
  status: string
  components_label?: string
  short_count: number
  remain_line_count: number
  line_side_cover_count?: number
  groups?: MoPickGroup[]
  items: MoPickLine[]
}

export function fetchMoPickPreview(moId: number) {
  return apiFetch<MoPickPreview>(`/production/orders/${moId}/pick-preview`)
}

export type MoFusion = {
  mo: Mo
  material: {
    lock: null | {
      status: string
      status_label: string
      lock_no: string
      lock_id: number
      total_qty: number
      line_count: number
    }
    issued_sets: number
    qty: number
    /** 领料卡点已满足（已领 / 线边已够 / 已领齐等） */
    pick_ok?: boolean
    pick_label?: string
    components: Array<{ material_code: string; material_name: string; required_qty: number; issued_qty: number; remain_qty: number }>
    docs: Array<{ id: number; doc_no: string; kind: string; status: string; confirmed_at: string }>
    lock_covers_stock: boolean
  }
  board: {
    stuck_label: string
    stuck_station: string
    path: string
    ready_qty: number
    fg_qty: number
    steps: Array<{ label: string; station?: string; qty?: number; state: string; path?: string }>
  }
  stock_moves: Array<{ kind: string; ref_no: string; label: string; qty: number; at: string; note?: string }>
  chain: Array<{ step: string; state: string; text: string; path: string }>
}

export async function fetchMoFusion(moId: number) {
  return apiFetch<MoFusion>(`/production/orders/${moId}/fusion`)
}

export function createMaterialDoc(body: {
  mo_id: number
  kind: string
  from_bom?: boolean
  mount_group?: string
  remark?: string
  lines?: Array<{ material_code: string; material_name: string; qty: number }>
}) {
  return apiFetch<MaterialDoc>('/production/materials', { method: 'POST', body: JSON.stringify(body) })
}

export function fetchMaterialDocs(
  params: {
    kind?: string
    mo_id?: number
    ensure?: boolean
    with_lines?: boolean
    /** true=含已入线边；false=只要未完成；省略则后端按是否带 mo_id 决定 */
    include_confirmed?: boolean
  } = {},
) {
  const qs = new URLSearchParams()
  if (params.kind) qs.set('kind', params.kind)
  if (params.mo_id) qs.set('mo_id', String(params.mo_id))
  if (params.ensure) qs.set('ensure', '1')
  if (params.with_lines) qs.set('with_lines', '1')
  if (params.include_confirmed === true) qs.set('include_confirmed', 'true')
  if (params.include_confirmed === false) qs.set('include_confirmed', 'false')
  const s = qs.toString()
  // 刷新补单可能扫全库工单：单独放宽超时，避免误报「网络」
  return apiFetch<{ items: MaterialDoc[] }>(`/production/materials${s ? `?${s}` : ''}`, {
    timeoutMs: params.ensure ? 60000 : 20000,
  })
}

/** 全链路发料列：补单+审核，返回可扫码/可领用 doc */
export function prepareChainPick(body: { mo_id?: number; mo_no?: string; mount_group: string }) {
  return apiFetch<{
    doc_id: number
    doc_no?: string
    status?: string
    mount_group?: string
    mo_id?: number
    mo_no?: string
    ready_for_dept?: boolean
    auto_approved?: boolean
  }>('/production/materials/prepare-chain-pick', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function fetchPendingDeptDoc(params: { mo_id: number; mount_group: string }) {
  const qs = new URLSearchParams()
  qs.set('mo_id', String(params.mo_id))
  qs.set('mount_group', params.mount_group)
  return apiFetch<{ doc_id: number; mo_id: number; mount_group: string }>(
    `/production/materials/pending-dept?${qs.toString()}`,
  )
}

export function confirmMaterialDoc(id: number) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}/confirm`, { method: 'POST' })
}

export function approveMaterialDoc(id: number) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}/approve`, { method: 'POST' })
}

export type OneClickTransferPreview = {
  doc_id: number
  doc_no: string
  status: string
  kind: string
  mo_id?: number
  mo_no?: string
  source_so_no?: string
  customer_name?: string
  pcba_code?: string
  mount_group?: string
  mount_group_label?: string
  line_wh_code?: string
  line_wh_name?: string
  allow_over?: boolean
  /** 本加工单 BOM 已发齐（还能领全 0），不应再调拨 */
  issue_complete?: boolean
  summary: {
    line_count: number
    plan_qty: number
    stock_qty: number
    suggest_qty: number
    remain_qty?: number
    short_count: number
    zero_stock_count: number
    remain_blocked_count?: number
    transferable_count: number
    issue_complete?: boolean
  }
  lines: Array<{
    id: number
    material_code: string
    material_name: string
    spec?: string
    position?: string
    unit?: string
    plan_qty: number
    stock_qty: number
    physical_qty?: number
    locked_qty?: number
    my_hold_qty?: number
    unlocked_qty?: number
    required_qty?: number | null
    issued_qty?: number | null
    remain_qty?: number
    suggest_qty: number
    transfer_qty: number
    gap_qty: number
    stock_owner?: string
  }>
}

/** 一键调拨预览：主库存 ∩ 还能领（应领−已领）建议调多少 */
export function fetchOneClickTransferPreview(id: number) {
  return apiFetch<OneClickTransferPreview>(`/production/materials/${id}/one-click-preview`)
}

export function receiveMaterialDoc(
  id: number,
  lines?: Array<{ id: number; received_qty: number }>,
) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}/receive`, {
    method: 'POST',
    body: JSON.stringify({ lines: lines || [] }),
  })
}

export function postMaterialDoc(id: number) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}/post`, { method: 'POST' })
}

export function reverseMaterialDoc(id: number) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}/reverse`, { method: 'POST' })
}

export function voidMaterialDoc(id: number) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}/void`, { method: 'POST' })
}

export function deptReceiveMaterialDoc(id: number) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}/dept-receive`, { method: 'POST' })
}

export function deptUnreceiveMaterialDoc(id: number) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}/dept-unreceive`, { method: 'POST' })
}

export function fetchMaterialDoc(id: number) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}`)
}

export function createQaFromMo(moId: number, qty?: number) {
  const body = qty != null && Number.isFinite(qty) ? { qty } : {}
  return apiFetch<QaDoc>(`/production/qa/from-mo/${moId}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function fetchQas() {
  return apiFetch<{ items: QaDoc[] }>('/production/qa')
}

export function judgeQa(id: number, pass_qty: number, fail_qty: number, remark?: string) {
  return apiFetch<QaDoc>(`/production/qa/${id}/judge`, {
    method: 'POST',
    body: JSON.stringify({ pass_qty, fail_qty, remark: remark || '' }),
  })
}

export function reverseQa(id: number) {
  return apiFetch<QaDoc>(`/production/qa/${id}/reverse`, { method: 'POST' })
}

export function createFgFromQa(qaId: number, direct_outbound = false) {
  return apiFetch<FgDoc>(`/production/fg-receipts/from-qa/${qaId}`, {
    method: 'POST',
    body: JSON.stringify({ direct_outbound }),
  })
}

export type StationRecord = {
  id: number
  mo_no: string
  so_no: string
  material_code: string
  material_name: string
  station: string
  station_name: string
  result: string
  result_name: string
  qty: number
  fail_qty: number
  lot_no: string
  fixture_no: string
  operator: string
  remark: string
  created_at: string
}

export function fetchStationOptions() {
  return apiFetch<{
    items: Array<{ code: string; name: string; type?: string; type_label?: string; label?: string }>
  }>('/production/stations/options')
}

export type StationBoardRow = {
  id: number
  mo_no: string
  so_no: string
  material_code: string
  material_name: string
  qty: number
  issued_sets: number
  fg_qty: number
  status: string
  status_name: string
  stuck: string
  next_station: string
  action: string
}

export function fetchStationBoard(q = '', station = '') {
  const qs = new URLSearchParams()
  if (q) qs.set('q', q)
  if (station) qs.set('station', station)
  const s = qs.toString()
  return apiFetch<{ items: StationBoardRow[] }>(`/production/stations/board${s ? `?${s}` : ''}`)
}

export function fetchStations(q = '', station = '') {
  const qs = new URLSearchParams()
  if (q) qs.set('q', q)
  if (station) qs.set('station', station)
  const s = qs.toString()
  return apiFetch<{ items: StationRecord[] }>(`/production/stations${s ? `?${s}` : ''}`)
}

export function createStation(body: {
  mo_no: string
  station: string
  result: string
  qty: number
  fail_qty?: number
  lot_no?: string
  fixture_no?: string
  operator?: string
  remark?: string
}) {
  return apiFetch<StationRecord>('/production/stations', { method: 'POST', body: JSON.stringify(body) })
}

export function traceStations(q: string) {
  return apiFetch<{
    items: Array<{
      mo_no: string
      so_no: string
      material_code: string
      material_name: string
      qty: number
      issued_sets: number
      fg_qty: number
      latest: Array<{ station: string; station_name: string; result: string }>
      stations: StationRecord[]
    }>
  }>(`/production/stations/trace?q=${encodeURIComponent(q)}`)
}

export function fetchFgReady(params: { category?: string } = {}) {
  const q = new URLSearchParams()
  if (params.category) q.set('category', params.category)
  const qs = q.toString()
  return apiFetch<{
    items: Array<{
      mo_id: number
      mo_no: string
      source_so_id?: number | null
      so_no: string
      order_category?: string
      material_code: string
      material_name: string
      order_qty: number
      ready_qty: number
      last_label: string
      stuck_label: string
      posted_qty: number
      can_qty: number
    }>
  }>(`/production/fg-receipts/ready${qs ? `?${qs}` : ''}`)
}

export function createFgFromScan(moId: number) {
  return apiFetch<FgDoc>(`/production/fg-receipts/from-scan/${moId}`, { method: 'POST' })
}

export function fetchFgReceipts(params: { category?: string } = {}) {
  const q = new URLSearchParams()
  if (params.category) q.set('category', params.category)
  const qs = q.toString()
  return apiFetch<{ items: FgDoc[] }>(`/production/fg-receipts${qs ? `?${qs}` : ''}`)
}

export function fetchFgReceipt(id: number) {
  return apiFetch<FgDoc>(`/production/fg-receipts/${id}`)
}

export function postFg(id: number) {
  return apiFetch<FgDoc>(`/production/fg-receipts/${id}/post`, { method: 'POST' })
}

export function approveFg(id: number) {
  return apiFetch<FgDoc>(`/production/fg-receipts/${id}/approve`, { method: 'POST' })
}

export function reverseFg(id: number) {
  return apiFetch<FgDoc>(`/production/fg-receipts/${id}/reverse`, { method: 'POST' })
}

export function fetchPmcBoard() {
  return apiFetch<{ items: Array<Record<string, unknown>> }>('/production/pmc-board')
}
