import { apiFetch } from './http'

export type PmcTodayStationTotals = Record<string, number>

export type PmcTodayItem = {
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
  pass_total?: number
  fail_total?: number
  last_at?: string
  first_at?: string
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
  coating_qty?: number
  assy_qty?: number
  assy_fct_qty?: number
  [key: string]: string | number | null | undefined
}

export type PmcTodaySummary = {
  matched_total: number
  summarized: number
  scanned_lines: number
  limit: number
  truncated: boolean
  day?: string
  day_from?: string
  day_to?: string
  days?: number
  day_only?: boolean
  latest_at?: string
  latest_source?: string
  latest_purchase_no?: string
  station_totals: PmcTodayStationTotals
  station_pass_totals?: PmcTodayStationTotals
  station_fail_totals?: PmcTodayStationTotals
  pass_total?: number
  fail_total?: number
  items: PmcTodayItem[]
  source?: string
  title?: string
}

export type PmcTodayFilters = {
  keyword?: string
  day?: string
  days?: number
  limit?: number
  completed?: string
  workorder_filter?: string
  biz_kind?: string
}

function toParams(filters: Record<string, unknown>) {
  const n = new URLSearchParams()
  Object.entries(filters).forEach(([k, v]) => {
    if (v != null && v !== '') n.set(k, String(v))
  })
  return n
}

/** PMC 今日生产：默认今天，按现场过站汇总（不要求已下达加工单） */
export async function fetchPmcTodaySummary(filters: PmcTodayFilters = {}) {
  const params = toParams({
    completed: 'all',
    workorder_filter: 'all',
    biz_kind: 'all',
    days: 1,
    limit: 200,
    ...filters,
  })
  return apiFetch<PmcTodaySummary>(`/pmc-today/summary?${params}`, { timeoutMs: 60000 })
}

export type PmcTodayDetailItem = {
  id?: number | null
  barcode: string
  result: string
  tested_at?: string
  source?: string
  model_code?: string
  machine?: string
  extra?: string
}

export type PmcTodayDetail = {
  purchase_no: string
  station: string
  station_label: string
  model_code?: string
  day?: string
  day_from?: string
  day_to?: string
  days?: number
  result_filter?: string
  total: number
  pass_count: number
  fail_count: number
  truncated?: boolean
  items: PmcTodayDetailItem[]
}

export type PmcTodayDetailFilters = {
  purchase_no: string
  station: string
  model_code?: string
  day?: string
  days?: number
  result?: string
  limit?: number
}

/** 今日某订单×工序明细 */
export async function fetchPmcTodayDetail(filters: PmcTodayDetailFilters) {
  const params = toParams({
    days: 1,
    limit: 500,
    ...filters,
  })
  return apiFetch<PmcTodayDetail>(`/pmc-today/detail?${params}`, { timeoutMs: 60000 })
}

export type PmcTodayByLineStationDef = {
  key: string
  label: string
}

export type PmcTodayByLineAccount = {
  operator: string
  username?: string
  display_name?: string
  employee_no?: string
  work_line?: string
  total: number
  pass_total: number
  fail_total: number
  stations: Record<string, number>
  station_pass?: Record<string, number>
  station_fail?: Record<string, number>
}

export type PmcTodayByLineGroup = {
  work_line: string
  account_count: number
  total: number
  pass_total: number
  fail_total: number
  stations: Record<string, number>
  accounts: PmcTodayByLineAccount[]
}

export type PmcTodayByLineSummary = {
  day?: string
  day_from?: string
  day_to?: string
  days?: number
  scan_total: number
  pass_total: number
  fail_total: number
  line_count: number
  account_count: number
  station_totals: Record<string, number>
  station_defs: PmcTodayByLineStationDef[]
  work_lines: string[]
  lines: PmcTodayByLineGroup[]
  source?: string
  title?: string
}

export type PmcTodayByLineFilters = {
  keyword?: string
  work_line?: string
  day?: string
  days?: number
}

/** 今日生产·非 SMT：按人事线体 × 账号汇总工序扫码 */
export async function fetchPmcTodayByLine(filters: PmcTodayByLineFilters = {}) {
  const params = toParams({
    days: 1,
    ...filters,
  })
  return apiFetch<PmcTodayByLineSummary>(`/pmc-today/by-line?${params}`, { timeoutMs: 60000 })
}
