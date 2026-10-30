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
  dept_received?: boolean
  dept_received_by?: string
  dept_received_at?: string | null
  next_path?: string
  next_label?: string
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

export function fetchMaterialDocs(params: { kind?: string; mo_id?: number } = {}) {
  const qs = new URLSearchParams()
  if (params.kind) qs.set('kind', params.kind)
  if (params.mo_id) qs.set('mo_id', String(params.mo_id))
  const s = qs.toString()
  return apiFetch<{ items: MaterialDoc[] }>(`/production/materials${s ? `?${s}` : ''}`)
}

export function confirmMaterialDoc(id: number) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}/confirm`, { method: 'POST' })
}

export function approveMaterialDoc(id: number) {
  return apiFetch<MaterialDoc>(`/production/materials/${id}/approve`, { method: 'POST' })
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

export function fetchFgReady() {
  return apiFetch<{
    items: Array<{
      mo_id: number
      mo_no: string
      source_so_id?: number | null
      so_no: string
      material_code: string
      material_name: string
      order_qty: number
      ready_qty: number
      last_label: string
      stuck_label: string
      posted_qty: number
      can_qty: number
    }>
  }>('/production/fg-receipts/ready')
}

export function createFgFromScan(moId: number) {
  return apiFetch<FgDoc>(`/production/fg-receipts/from-scan/${moId}`, { method: 'POST' })
}

export function fetchFgReceipts() {
  return apiFetch<{ items: FgDoc[] }>('/production/fg-receipts')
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

export type BattlefieldPerson = {
  employee_id: number
  employee_no: string
  name: string
  role: string
  on_leave: boolean
  source?: string
}

export type BattlefieldRepair = {
  id: number
  barcode: string
  fail_station: string
  purchase_no: string
  model_code: string
  status: string
  remark: string
  opened_at: string
}

export type BattlefieldStop = {
  id: number
  work_date: string
  shift: string
  line_no: string
  so_no: string
  mo_no: string
  reason: string
  level: string
  status: string
  opened_by: string
  released_by: string
  opened_at: string
  released_at: string
  remark: string
}

export type BattlefieldOrder = {
  mo_id: number
  mo_no: string
  so_id?: number | null
  so_no: string
  customer_code: string
  material_code: string
  material_name: string
  qty: number
  status: string
  issued_sets: number
  unit_price?: number
  amount?: number
}

export type BattlefieldLine = {
  line_no: string
  line_name: string
  process: string
  process_label: string
  status: 'normal' | 'warn' | 'stopped' | string
  headcount_plan: number
  headcount_present: number
  headcount_leave: number
  leader: BattlefieldPerson | null
  people: BattlefieldPerson[]
  orders: BattlefieldOrder[]
  order_count: number
  repair_open: number
  repairs: BattlefieldRepair[]
  aoi_fail: number
  ict_fail: number
  fail_total: number
  stop: BattlefieldStop | null
  remark: string
  hourly_rate?: number
  shift_hours?: number
  labor_cost?: number
  output_value?: number
  profit?: number
  price_missing?: number
}

export type BattlefieldBoard = {
  work_date: string
  shift: string
  shift_label: string
  fail_warn_threshold: number
  economics_note?: string
  summary: {
    line_count: number
    headcount_plan: number
    headcount_present: number
    headcount_leave: number
    stop_count: number
    warn_count: number
    no_leader_count: number
    labor_cost?: number
    output_value?: number
    profit?: number
    price_missing?: number
  }
  columns: Array<{
    process: string
    process_label: string
    lines: BattlefieldLine[]
    labor_cost?: number
    output_value?: number
    profit?: number
  }>
  lines: BattlefieldLine[]
  stops: BattlefieldStop[]
}

export function fetchBattlefield(params: { work_date?: string; shift?: string } = {}) {
  const q = new URLSearchParams()
  if (params.work_date) q.set('work_date', params.work_date)
  if (params.shift) q.set('shift', params.shift)
  const s = q.toString()
  return apiFetch<BattlefieldBoard>(`/production/battlefield${s ? `?${s}` : ''}`)
}

export function saveBattlefieldRoster(body: {
  work_date?: string
  shift?: string
  line_no: string
  headcount_plan?: number
  leader_employee_id?: number | null
  member_ids?: number[]
  remark?: string
}) {
  return apiFetch<BattlefieldBoard>('/production/battlefield/roster', {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export function seedBattlefieldRoster(body: { work_date?: string; shift?: string; line_no?: string }) {
  return apiFetch<BattlefieldBoard>('/production/battlefield/roster/seed', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function openBattlefieldStop(body: {
  work_date?: string
  shift?: string
  line_no: string
  reason: string
  so_no?: string
  mo_no?: string
  remark?: string
}) {
  return apiFetch<BattlefieldStop>('/production/battlefield/stops', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function releaseBattlefieldStop(stopId: number) {
  return apiFetch<BattlefieldStop>(`/production/battlefield/stops/${stopId}/release`, { method: 'POST' })
}
