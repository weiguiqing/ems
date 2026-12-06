import { apiFetch } from '@/api/http'

export type MaterialProgressRow = {
  id: number
  line_key: string
  purchase_no: string
  so_id?: number | null
  customer_code?: string
  customer_name?: string
  product_goods_no?: string
  product_goods_name?: string
  batch_pur_qty: number
  mo_id?: number | null
  mo_no?: string
  /** PMC 下达时间（加工单创建时间） */
  released_at?: string
  inbound_hub_status?: string
  inbound_hub_status_label?: string
  mc_kit_status?: string
  mc_kit_status_label?: string
  material_lock_status?: string
  material_lock_status_label?: string
  material_lock_no?: string
  pick_smt?: string
  pick_smt_label?: string
  pick_smt_doc_id?: number
  pick_dip?: string
  pick_dip_label?: string
  pick_dip_doc_id?: number
  pick_assy?: string
  pick_assy_label?: string
  pick_assy_doc_id?: number
  material_stuck?: string
  material_stuck_label?: string
  /** 生产指挥台节拍 */
  pmc_beat_rank?: number
  pmc_beat_label?: string
  pmc_beat_planned?: boolean
  pmc_beat_plan_today?: number
  pmc_beat_line_no?: string
}

export type MaterialProgressFilters = {
  keyword?: string
  customer_id?: string
  workorder_filter?: string
  completed?: string
  stuck?: string
  /** command=跟指挥台；today=仅今日有计划；released=下达时间 */
  beat?: string
  so_id?: number | string
  page?: number
  page_size?: number
}

function toParams(filters: MaterialProgressFilters) {
  const params = new URLSearchParams()
  Object.entries(filters).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      params.set(key, String(value))
    }
  })
  return params
}

export function fetchMaterialProgress(filters: MaterialProgressFilters = {}) {
  return apiFetch<{
    items: MaterialProgressRow[]
    total: number
    page: number
    page_size: number
  }>(`/warehouse/material-progress?${toParams(filters)}`)
}

/** 按销售单重算已锁齐套快照（入库后自愈；不改占库） */
export function recalcMaterialProgressKit(soIds: number[] = []) {
  return apiFetch<{
    kit?: { so_count?: number; lock_updated?: number }
    notice?: { checked?: number; ready?: number; partial?: number }
  }>('/warehouse/material-progress/recalc-kit', {
    method: 'POST',
    body: JSON.stringify({ so_ids: soIds }),
  })
}
