/** 生产 / 仓管智能体 */
import { apiFetch } from '@/api/http'

export type ShopAction = {
  code: string
  label: string
  executable: boolean
  navigate?: string
}

export type ProductionBoardItem = {
  mo_id: number
  mo_no: string
  so_id?: number | null
  so_no?: string
  material_code: string
  material_name: string
  qty: number
  status: string
  issued_sets: number
  fg_qty: number
  draft_issue_no?: string
  draft_issue_id?: number | null
  level: string
  agent_message: string
  primary_action: ShopAction
}

export type WarehouseBoardItem = {
  doc_id: number
  doc_no: string
  mo_id: number
  mo_no: string
  so_id?: number | null
  so_no?: string
  status: string
  line_count: number
  agent_message: string
  primary_action: ShopAction
  lines_preview?: string[]
}

export function fetchProductionAgentBoard(opts: { q?: string; limit?: number } = {}) {
  const n = new URLSearchParams()
  if (opts.q) n.set('q', opts.q)
  if (opts.limit) n.set('limit', String(opts.limit))
  const s = n.toString()
  return apiFetch<{
    agent: string
    items: ProductionBoardItem[]
    total: number
    counts: Record<string, number>
  }>(`/shop-agents/production/board${s ? `?${s}` : ''}`)
}

export function productionAgentAct(moId: number, action: string) {
  return apiFetch<{
    ok: boolean
    message: string
    doc_id?: number
    doc_no?: string
    current_owner_label?: string
    mo?: { id?: number; mo_no?: string; source_so_id?: number | null }
  }>(`/shop-agents/production/mos/${moId}/act`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
}

export function fetchWarehouseAgentBoard(opts: { q?: string; limit?: number } = {}) {
  const n = new URLSearchParams()
  if (opts.q) n.set('q', opts.q)
  if (opts.limit) n.set('limit', String(opts.limit))
  const s = n.toString()
  return apiFetch<{
    agent: string
    items: WarehouseBoardItem[]
    cs_items?: ShipBoardItem[]
    ship_items?: ShipBoardItem[]
    total: number
    counts: Record<string, number>
    policy?: string
  }>(`/shop-agents/warehouse/board${s ? `?${s}` : ''}`)
}

export type PurchaseBoardItem = {
  kind: string
  plan_id?: number | null
  plan_no?: string
  po_id?: number | null
  po_no?: string
  supplier_name?: string
  so_id?: number | null
  so_no?: string
  due_date?: string
  open_qty?: number
  agent_message: string
  primary_action: ShopAction
}

export type ShipBoardItem = {
  kind: string
  doc_id: number
  doc_no: string
  so_id?: number | null
  so_no?: string
  customer_name?: string
  agent_message: string
  primary_action: ShopAction
}

export function fetchPurchaseAgentBoard(opts: { q?: string; limit?: number } = {}) {
  const n = new URLSearchParams()
  if (opts.q) n.set('q', opts.q)
  if (opts.limit) n.set('limit', String(opts.limit))
  const s = n.toString()
  return apiFetch<{
    agent: string
    items: PurchaseBoardItem[]
    total: number
    counts: Record<string, number>
    policy?: string
  }>(`/shop-agents/purchase/board${s ? `?${s}` : ''}`)
}

export type QualityBoardItem = {
  lane: string
  lane_label: string
  doc_id?: number | null
  doc_no?: string
  ref_no?: string
  so_id?: number | null
  so_no?: string
  overdue?: boolean
  agent_message: string
  primary_action: ShopAction
}

export function fetchQualityAgentBoard(opts: { q?: string; limit?: number } = {}) {
  const n = new URLSearchParams()
  if (opts.q) n.set('q', opts.q)
  if (opts.limit) n.set('limit', String(opts.limit))
  const s = n.toString()
  return apiFetch<{
    agent: string
    items: QualityBoardItem[]
    total: number
    counts: Record<string, number>
    policy?: string
  }>(`/shop-agents/quality/board${s ? `?${s}` : ''}`)
}
