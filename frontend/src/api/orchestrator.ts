/** 订单主智能体 */
import { apiFetch } from '@/api/http'

export type OrchestratorItem = {
  so_id: number
  so_no: string
  customer_name: string
  status: string
  status_name: string
  delivery_date?: string
  current_owner_agent: string
  current_owner_label: string
  stop_reason: string
  suggested_action: string
  suggested_code?: string
  /** 流程链下一步深链（客供/过站/入库等） */
  navigate?: string
  can_dispatch_pmc: boolean
  next_step_label?: string
  path_flow?: string
  path_pmc?: string
}

export type OrchestratorBoard = {
  agent: string
  mode: string
  description?: string
  items: OrchestratorItem[]
  total: number
  counts: Record<string, number>
  agent_labels?: Record<string, string>
}

export type DispatchResult = {
  agent: string
  so_id: number
  so_no?: string
  stopped: string
  stop_reason: string
  steps?: Array<{ step: string; label: string; message?: string }>
  current_owner_agent?: string
  current_owner_label?: string
  handoff_id?: number
  navigate?: string
  next_action_label?: string
  next_step_label?: string
}

export function fetchOrchestratorBoard(opts: { q?: string; owner?: string; limit?: number } = {}) {
  const n = new URLSearchParams()
  if (opts.q) n.set('q', opts.q)
  if (opts.owner) n.set('owner', opts.owner)
  if (opts.limit) n.set('limit', String(opts.limit))
  const s = n.toString()
  return apiFetch<OrchestratorBoard>(`/orchestrator/board${s ? `?${s}` : ''}`)
}

export function syncOrchestratorOwnership(soId: number) {
  return apiFetch(`/orchestrator/orders/${soId}/sync`, { method: 'POST' })
}

export function dispatchPmc(soId: number) {
  return apiFetch<DispatchResult>(`/orchestrator/orders/${soId}/dispatch-pmc`, { method: 'POST' })
}
