/** PMC 智能体：确认后订单主导推进 */
import { apiFetch } from '@/api/http'
import type { SalesOrder } from '@/api/sales'

export type PmcPrimaryAction = {
  code: string
  label: string
  executable: boolean
  [key: string]: unknown
}

export type PmcBoardItem = {
  so_id: number
  so_no: string
  customer_name: string
  customer_code?: string
  status: string
  status_name: string
  due_date?: string
  qty?: number
  shipped_qty?: number
  level: string
  pmc_hint: string
  next_step_label: string
  primary_action: PmcPrimaryAction | null
  next_actions: Array<{ code: string; label: string }>
  alerts: Array<{ code: string; title: string; level: string; hint?: string }>
  agent_message: string
  stop_kind?: 'executable' | 'human' | 'idle' | string
  /** 与销售订单列表同结构（含明细行） */
  so?: SalesOrder
  kit_summary?: {
    ai_kit_ratio?: number | string
    ai_kit_missing_count?: number | string
  }
}

export type PmcBoard = {
  agent: string
  mode: string
  description?: string
  items: PmcBoardItem[]
  total: number
  counts: Record<string, number>
  executable_steps?: string[]
}

export type PmcActResult = {
  agent: string
  so_id: number
  so_no?: string
  executed_step: string
  result?: { message?: string; ok?: boolean }
  next_step_label?: string
  next_actions?: Array<{ code: string; label: string }>
  pmc_hint?: string
  status?: string
  status_name?: string
}

export function fetchPmcBoard(opts: { q?: string; status?: string; limit?: number } = {}) {
  const n = new URLSearchParams()
  if (opts.q) n.set('q', opts.q)
  if (opts.status) n.set('status', opts.status)
  if (opts.limit) n.set('limit', String(opts.limit))
  const s = n.toString()
  return apiFetch<PmcBoard>(`/pmc-agent/board${s ? `?${s}` : ''}`)
}

export type PmcRunResult = {
  agent: string
  so_id: number
  so_no?: string
  stopped: 'human_gate' | 'idle' | 'error' | 'max_steps' | string
  stop_reason: string
  steps: Array<{ step: string; label: string; message?: string }>
  next_step_label?: string
  next_action_label?: string
  navigate?: string
  status?: string
  status_name?: string
  failed_step?: string
}

export function pmcAgentRun(soId: number) {
  return apiFetch<PmcRunResult>(`/pmc-agent/orders/${soId}/run`, { method: 'POST' })
}
