import { apiFetch } from './http'

export type McKittingStockLocation = {
  code: string
  label: string
  qty: number
}

export type McKittingComponent = {
  material_code: string
  material_name: string
  spec?: string
  qty_per: number
  required_qty: number
  issued_qty?: number
  available_qty: number
  shortage_qty: number
  unit?: string
  process?: string
  stock_owners?: string[]
  /** 本次可用量来自哪些仓（主仓 / SMT·DIP·组装线边） */
  stock_locations?: McKittingStockLocation[]
  stock_location_label?: string
}

export type McKittingItem = {
  so_id: number
  so_no: string
  so_status: string
  customer_name: string
  customer_code?: string
  external_po_no?: string
  line_id: number
  material_code: string
  material_name: string
  qty: number
  unit?: string
  due_date?: string
  bom_model_id?: number | null
  kitting_status: string
  kitting_status_label: string
  component_count: number
  shortage_count: number
  purchase_shortage_qty: number
  outsource_shortage_qty: number
  stock_owners?: string[]
  owner_positive_rows?: number
  owner_stock_hint?: string
  components: McKittingComponent[]
  computed?: boolean
  material_lock_status?: string
  material_lock_status_label?: string
  material_lock_no?: string
  material_lock_id?: number | null
}

export type McKittingOwnerHint = {
  customer_code: string
  owners: string[]
  positive_rows: number
  by_owner?: Record<string, number>
  hint: string
}

export type McKittingResult = {
  mode?: 'preview' | 'run'
  run_at: string
  order_count?: number
  line_count?: number
  ready_count?: number
  shortage_count: number
  items: McKittingItem[]
  owner_hints?: McKittingOwnerHint[]
  status_labels?: Record<string, string>
  truncated?: boolean
  order_cap?: number
  filtered?: boolean
  cached?: boolean
  stock_version?: string
  hint?: string
  /** 已锁帐：齐套为锁帐前快照，非实时重算 */
  frozen?: boolean
  lock_no?: string
  mc_kit_status?: string
  mc_kit_status_label?: string
}

export function fetchMcKittingPreview(params: { q?: string; so_id?: number } = {}) {
  const qs = new URLSearchParams()
  if (params.q) qs.set('q', params.q)
  if (params.so_id) qs.set('so_id', String(params.so_id))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return apiFetch<McKittingResult>(`/planning/mc-kitting/preview${suffix}`, {
    timeoutMs: 15000,
  })
}

export function runMcKitting(
  body: { so_ids?: number[]; so_line_ids?: number[]; q?: string } = {},
) {
  return apiFetch<McKittingResult>('/planning/mc-kitting/run', {
    method: 'POST',
    body: JSON.stringify(body),
    timeoutMs: 120000,
  })
}

export function lockMcKittingSo(
  soId: number,
  kitSnapshot?: McKittingResult | null,
  linePriority?: number[],
) {
  return apiFetch<{
    lock_id: number
    lock_no: string
    so_id: number
    so_no: string
    status: string
    status_label: string
    partial?: boolean
    short_count?: number
    line_count: number
    total_qty: number
    mc_kit_status?: string
    mc_kit_status_label?: string
    shortage_count?: number
    line_priority?: number[]
    so_line_ids?: number[]
    kit_result?: McKittingResult | null
    production_plan?: {
      plan_id: number
      plan_no: string
      line_count: number
      so_id: number
      so_no: string
      so_line_ids?: number[]
      material_codes?: string[]
    } | null
  }>('/planning/mc-kitting/lock', {
    method: 'POST',
    body: JSON.stringify({
      so_id: soId,
      ...(kitSnapshot ? { kit_snapshot: kitSnapshot } : {}),
      ...(linePriority?.length
        ? { line_priority: linePriority, so_line_ids: linePriority }
        : {}),
    }),
    timeoutMs: 120000,
  })
}

export function fetchLockedMcKitting(soId: number, soLineIds?: number[]) {
  const qs =
    soLineIds && soLineIds.length
      ? `?so_line_ids=${soLineIds.map((x) => Number(x) || 0).filter((x) => x > 0).join(',')}`
      : ''
  return apiFetch<McKittingResult | null>(`/planning/mc-kitting/locked/${soId}${qs}`, {
    timeoutMs: 30000,
  })
}

export function unlockMcKittingSo(soId: number, soLineIds?: number[]) {
  const lineIds = (soLineIds || []).map((x) => Number(x) || 0).filter((x) => x > 0)
  return apiFetch<{
    lock_id: number
    lock_no: string
    so_id: number
    so_no: string
    status: string
    status_label: string
    restored_lines: number
    so_line_ids?: number[]
  }>('/planning/mc-kitting/unlock', {
    method: 'POST',
    body: JSON.stringify({
      so_id: soId,
      ...(lineIds.length ? { so_line_ids: lineIds } : {}),
    }),
    timeoutMs: 120000,
  })
}

export type ScheduleRow = {
  id: number
  line_type: string
  sort_order: number
  line_name?: string | null
  line_key?: string | null
  internal_code?: string | null
  customer_id?: string | null
  purchase_no?: string | null
  model_code?: string | null
  model_name?: string | null
  process?: string | null
  order_qty: number
  due_date?: string | null
  pick_date?: string | null
  std_uph?: number | null
  dispatch_ok?: string | null
  material_status: string
  daily_plan?: string | null
  /** 对齐 Excel 日期列：YYYY-MM-DD → 当日产量 */
  day_qty?: Record<string, number>
  day_qty_sum?: number
  schedule_status: string
  remark?: string | null
  updated_by?: string | null
  updated_at?: string
  tooling_status_label?: string
}

export type ScheduleMeta = {
  material_statuses: Record<string, string>
  schedule_statuses: Record<string, string>
  tooling_statuses: Record<string, string>
}

export function fetchScheduleMeta() {
  return apiFetch<ScheduleMeta>('/scheduling/meta')
}

export function fetchSchedules(line_type: 'smt' | 'dip' = 'smt') {
  return apiFetch<ScheduleRow[]>(`/scheduling?line_type=${line_type}`)
}

export function createSchedule(body: Partial<ScheduleRow> & { line_type: string }) {
  return apiFetch<ScheduleRow>('/scheduling', { method: 'POST', body: JSON.stringify(body) })
}

export function updateSchedule(id: number, body: Partial<ScheduleRow> & { line_type: string }) {
  return apiFetch<ScheduleRow>(`/scheduling/${id}`, { method: 'PUT', body: JSON.stringify(body) })
}

export function deleteSchedule(id: number) {
  return apiFetch<{ message: string }>(`/scheduling/${id}`, { method: 'DELETE' })
}

export function refreshScheduleKitting(line_type: 'smt' | 'dip') {
  return apiFetch<{ message: string }>(`/scheduling/refresh-kitting?line_type=${line_type}`, {
    method: 'POST',
  })
}

export function setScheduleDayQty(id: number, day: string, qty: number) {
  return apiFetch<ScheduleRow>(`/scheduling/${id}/day-qty`, {
    method: 'PUT',
    body: JSON.stringify({ day, qty }),
  })
}

/** —— PMC 生产指挥台 —— */

export type PmcLineOpt = {
  line_no: string
  line_name?: string
  type_code?: string
  [k: string]: unknown
}

export type PmcKitLock = {
  mc_kit_status?: string
  mc_kit_status_label?: string
  shortage_count?: number
  material_lock_status?: string
  material_lock_status_label?: string
  material_lock_no?: string
  material_lock_id?: number | null
  locked?: boolean
}

export type PmcTask = {
  id: number
  status: string
  status_label: string
  stage: string
  stage_label: string
  sort_order: number
  so_id?: number | null
  so_line_id?: number | null
  so_no: string
  external_po_no: string
  customer_code: string
  customer_name: string
  material_code: string
  material_name: string
  process_text: string
  order_qty: number
  due_date: string
  pick_date: string
  line_no: string
  line_name: string
  std_uph?: number | null
  /** SMT Top 面标产/H */
  std_uph_t?: number | null
  /** SMT Bottom 面标产/H */
  std_uph_b?: number | null
  hourly_plan?: number | null
  dispatch_ok: string
  material_status: string
  day_qty: Record<string, number>
  day_qty_sum: number
  plan_today: number
  actual_today: number
  achieve_rate?: number | null
  mo_id?: number | null
  mo_no: string
  remark: string
  updated_by?: string
  updated_at?: string
  /** 对端工序（SMT↔DIP）线体，编辑弹窗成对改线用 */
  peer_task_id?: number | null
  peer_stage?: string
  peer_line_no?: string
  peer_line_name?: string
  smt_line_no?: string
  smt_line_name?: string
  dip_line_no?: string
  dip_line_name?: string
} & PmcKitLock

export type PmcPoolItem = {
  so_id: number
  so_line_id: number
  so_no: string
  external_po_no: string
  /** 客户工单号（A103 等同料号多行区分，如 WWGD80-…） */
  customer_wo_no?: string
  customer_code: string
  customer_name: string
  material_code: string
  material_name: string
  process_text: string
  order_qty: number
  due_date: string
  so_status: string
  bom_model_id?: number | null
  /** 是否已下达加工单/计划 */
  released?: boolean
  /** 计划号：优先排产计划号，否则加工单号 */
  plan_no?: string
  mo_id?: number | null
  mo_no?: string
} & PmcKitLock

export type PmcBoard = {
  day: string
  stage: string
  stage_label: string
  kpi: {
    task_count: number
    plan_today: number
    actual_today: number
    achieve_rate?: number | null
    released_count: number
    hold_count: number
    locked_count?: number
  }
  items: PmcTask[]
  status_labels: Record<string, string>
  stage_labels: Record<string, string>
}

export type PmcLineLoad = {
  line_no: string
  line_name: string
  task_count: number
  plan_today: number
  actual_today: number
  achieve_rate?: number | null
  avg_uph?: number | null
  load_pct?: number | null
  overloaded: boolean
}

export type PmcKpi = {
  day: string
  pool_count: number
  smt: PmcBoard['kpi']
  dip: PmcBoard['kpi']
  assy?: PmcBoard['kpi']
  smt_load?: PmcLineLoad[]
  dip_load?: PmcLineLoad[]
  assy_load?: PmcLineLoad[]
}

export type PmcMeta = {
  status_labels: Record<string, string>
  stage_labels: Record<string, string>
  smt_lines: PmcLineOpt[]
  dip_lines: PmcLineOpt[]
  assy_lines?: PmcLineOpt[]
  /** 待排池彻底删除（白名单账号） */
  can_pool_delete?: boolean
}

export function fetchPmcMeta() {
  return apiFetch<PmcMeta>('/pmc-command/meta')
}

export function fetchPmcKpi(day = '') {
  const q = day ? `?day=${encodeURIComponent(day)}` : ''
  return apiFetch<PmcKpi>(`/pmc-command/kpi${q}`)
}

export function fetchPmcPool(q = '', limit = 500) {
  const params = new URLSearchParams()
  if (q) params.set('q', q)
  params.set('limit', String(limit))
  return apiFetch<{ items: PmcPoolItem[] }>(`/pmc-command/pool?${params}`)
}

/** 待排池彻底删除：整张销售订单 + 全链路下游，不可恢复 */
export function pmcPoolDelete(soIds: number[]) {
  return apiFetch<{
    deleted_count: number
    failed_count: number
    deleted: Array<{ so_id: number; so_no?: string; message?: string }>
    failed: Array<{ so_id: number; error: string }>
    message: string
  }>('/pmc-command/pool/delete', {
    method: 'POST',
    body: JSON.stringify({ so_ids: soIds }),
    timeoutMs: 180000,
  })
}

/** 待排池挂线：同料号历史标产自动带出 */
export function fetchPmcSuggestUph(materialCode: string, customerCode = '') {
  const params = new URLSearchParams()
  params.set('material_code', materialCode)
  if (customerCode) params.set('customer_code', customerCode)
  return apiFetch<{
    material_code: string
    smt_std_uph?: number | null
    smt_std_uph_t?: number | null
    smt_std_uph_b?: number | null
    dip_std_uph?: number | null
    assy_std_uph?: number | null
    total_heads?: number | null
    smt_line_no?: string
    dip_line_no?: string
    source?: string
  }>(`/pmc-command/suggest-uph?${params}`)
}

export function fetchPmcBoard(
  stage: string,
  day = '',
  q = '',
  release: '' | 'released' | 'unreleased' = '',
) {
  const params = new URLSearchParams({ stage })
  if (day) params.set('day', day)
  if (q) params.set('q', q)
  if (release) params.set('release', release)
  return apiFetch<PmcBoard>(`/pmc-command/board?${params}`)
}

export function pmcAssign(body: {
  so_line_id: number
  /** 同时挂 SMT+DIP+组装（优先） */
  smt_line_no?: string
  dip_line_no?: string
  assy_line_no?: string
  smt_line_name?: string
  dip_line_name?: string
  assy_line_name?: string
  smt_std_uph?: number | null
  smt_std_uph_t?: number | null
  smt_std_uph_b?: number | null
  dip_std_uph?: number | null
  assy_std_uph?: number | null
  smt_day_qty?: number | null
  dip_day_qty?: number | null
  assy_day_qty?: number | null
  /** 兼容旧单段 */
  stage?: string
  line_no?: string
  line_name?: string
  pick_date?: string
  std_uph?: number | null
  day?: string
  day_qty?: number | null
}) {
  return apiFetch<
    | PmcTask
    | { mode: 'pair'; smt: PmcTask | null; dip: PmcTask | null; assy?: PmcTask | null }
  >('/pmc-command/assign', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function pmcUpdateTask(
  id: number,
  body: Partial<PmcTask> & {
    day_qty?: Record<string, number>
    smt_line_no?: string
    smt_line_name?: string
    dip_line_no?: string
    dip_line_name?: string
  },
) {
  return apiFetch<PmcTask>(`/pmc-command/tasks/${id}`, { method: 'PUT', body: JSON.stringify(body) })
}

export function pmcSetDayQty(id: number, day: string, qty: number) {
  return apiFetch<PmcTask>(`/pmc-command/tasks/${id}/day-qty`, {
    method: 'PUT',
    body: JSON.stringify({ day, qty }),
  })
}

/** 加急置顶：同线体排到最前 */
export function pmcBumpFront(id: number) {
  return apiFetch<PmcTask>(`/pmc-command/tasks/${id}/bump-front`, { method: 'POST' })
}

/** 同线体上移 / 下移（兼容旧入口） */
export function pmcMoveOrder(id: number, direction: 'up' | 'down') {
  return apiFetch<PmcTask>(`/pmc-command/tasks/${id}/move-order`, {
    method: 'POST',
    body: JSON.stringify({ direction }),
  })
}

/** 同线体拖拽排序：传入该线体任务 id 的新顺序 */
export function pmcReorderTasks(ids: number[]) {
  return apiFetch<{ ok: boolean; count: number; ids: number[] }>('/pmc-command/tasks/reorder', {
    method: 'POST',
    body: JSON.stringify({ ids }),
  })
}

export type PmcBeatAlertSummary = {
  day: string
  today_planned_count: number
  today_open_mo_count: number
  open_doc_count: number
  items: Array<{
    beat_rank: number
    beat_label: string
    plan_today: number
    line_no?: string
    mo_id?: number | null
    mo_no?: string
    open_doc_count: number
  }>
  path_issue?: string
  path_progress?: string
}

/** 今日优先且仍待发/待调拨（只读） */
export function fetchPmcBeatAlerts(day = '') {
  const qs = day ? `?day=${encodeURIComponent(day)}` : ''
  return apiFetch<PmcBeatAlertSummary>(`/pmc-command/beat/alerts${qs}`)
}

/** 推送仓库顶栏待办（软提醒，不自动过账） */
export function notifyPmcBeatWarehouse(day = '', force = false) {
  const qs = new URLSearchParams()
  if (day) qs.set('day', day)
  if (force) qs.set('force', 'true')
  const s = qs.toString()
  return apiFetch<{
    day: string
    pushed: number
    skipped?: string
    recipients?: string[]
    summary?: PmcBeatAlertSummary
  }>(`/pmc-command/beat/notify${s ? `?${s}` : ''}`, { method: 'POST' })
}

export function pmcRelease(id: number) {
  return apiFetch<{
    task: PmcTask
    mo_id?: number | null
    mo_no?: string
    created: boolean
    plan_id?: number | null
    plan_no?: string
    issue_docs?: Array<{ id: number; doc_no: string }>
    lock?: {
      already_locked?: boolean
      lock_no?: string
      partial?: boolean
      mc_kit_status?: string
      mc_kit_status_label?: string
      shortage_count?: number
      status_label?: string
    }
    kit_partial?: boolean
    mc_notice?: {
      id: number
      status?: string
      shortage_count?: number
      shortage_summary?: string
      mo_no?: string
    } | null
  }>(`/pmc-command/tasks/${id}/release`, {
    method: 'POST',
    timeoutMs: 120000,
  })
}

export function pmcUnassign(id: number) {
  return apiFetch<PmcTask>(`/pmc-command/tasks/${id}/unassign`, { method: 'POST' })
}

export function pmcLockLine(soId: number, soLineId: number) {
  return apiFetch<{
    already_locked?: boolean
    lock_no?: string
    lock_id?: number
    partial?: boolean
    mc_kit_status?: string
    mc_kit_status_label?: string
    shortage_count?: number
    status_label?: string
  }>('/pmc-command/lock', {
    method: 'POST',
    body: JSON.stringify({ so_id: soId, so_line_id: soLineId }),
    timeoutMs: 120000,
  })
}

export function pmcUnlockLine(soId: number, soLineId: number) {
  return apiFetch<{
    lock_no?: string
    so_id?: number
    status?: string
    status_label?: string
  }>('/pmc-command/unlock', {
    method: 'POST',
    body: JSON.stringify({ so_id: soId, so_line_id: soLineId }),
    timeoutMs: 120000,
  })
}

export type PmcAutoSettings = {
  enabled: boolean
  allow_shortage_release: boolean
  priority: string
  priority_label?: string
  tick_minutes: number
  max_per_tick: number
  stages: string[]
  resort_lines: boolean
  updated_at?: string
  updated_by?: string
}

export type PmcAutoEvent = {
  id: number
  status: string
  action: string
  tick_id: string
  task_id?: number | null
  so_id?: number | null
  so_line_id?: number | null
  mo_no: string
  stage: string
  line_no: string
  message: string
  detail_json?: string
  resolved_by?: string
  resolved_at?: string
  created_at: string
}

export function fetchPmcAuto() {
  return apiFetch<{
    settings: PmcAutoSettings
    priority_options: Array<{ value: string; label: string }>
    open_exception_count: number
  }>('/pmc-command/auto')
}

export function savePmcAuto(body: Partial<PmcAutoSettings>) {
  return apiFetch<{ settings: PmcAutoSettings }>('/pmc-command/auto', {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export function runPmcAutoTick() {
  return apiFetch<{
    tick_id: string
    skipped?: boolean
    reason?: string
    released: number
    skipped_n: number
    errors: number
    processed?: number
    candidates?: number
  }>('/pmc-command/auto/run', { method: 'POST', timeoutMs: 180000 })
}

export function fetchPmcAutoEvents(params: { status?: string; limit?: number } = {}) {
  const qs = new URLSearchParams()
  if (params.status) qs.set('status', params.status)
  if (params.limit) qs.set('limit', String(params.limit))
  const s = qs.toString()
  return apiFetch<{ items: PmcAutoEvent[]; total: number }>(`/pmc-command/auto/events${s ? `?${s}` : ''}`)
}

export function resolvePmcAutoException(id: number, note = '') {
  return apiFetch<PmcAutoEvent>(`/pmc-command/auto/exceptions/${id}/resolve`, {
    method: 'POST',
    body: JSON.stringify({ note }),
  })
}
