/** 订单财务对账 */
import { apiFetch } from './http'

export type SoFinanceHub = {
  so_id: number
  so_no: string
  so_status: string
  customer_name: string
  hub_status: string
  hub_status_label: string
  summary: {
    order_amount: number
    order_qty: number
    shipped_qty: number
    delivery_count: number
    issue_count: number
    return_count: number
    ar_amount: number
    ar_settled: number
    ar_open: number
    receipt_count: number
  }
  deliveries: Array<{ id: number; delivery_no: string; status: string; issue_no: string }>
  ar_items: Array<{
    id: number
    source_no: string
    amount: number
    settled_amount: number
    open_amount: number
    status: string
  }>
  returns: Array<{
    id: number
    return_no: string
    status: string
    branch: string
    defect_kind: string
    flow_doc_no: string
  }>
  receipt_nos: string[]
  recon?: { id: number; recon_no: string; status: string; closed_at?: string; closed_by?: string } | null
}

export type ReconReady = {
  so_id: number
  so_no: string
  customer_name: string
  hub_status: string
  hub_status_label: string
  delivery_no: string
  ar_amount: number
  ar_open: number
}

export function fetchReconReady() {
  return apiFetch<{ items: ReconReady[] }>('/finance/so-recon/ready')
}

export function fetchSoRecon(params: { so_no?: string; so_id?: number } | string) {
  const qs = new URLSearchParams()
  if (typeof params === 'string') {
    if (params) qs.set('so_no', params)
  } else {
    if (params.so_no) qs.set('so_no', params.so_no)
    if (params.so_id) qs.set('so_id', String(params.so_id))
  }
  const s = qs.toString()
  return apiFetch<SoFinanceHub>(`/finance/so-recon${s ? `?${s}` : ''}`)
}

export function settleSoRecon(soNo: string, accountId?: number) {
  return apiFetch<{ receipt_no: string; amount: number; hub: SoFinanceHub }>('/finance/so-recon/settle', {
    method: 'POST',
    body: JSON.stringify({ so_no: soNo, account_id: accountId }),
  })
}

export function closeSoRecon(soNo: string) {
  return apiFetch<{ recon: Record<string, unknown>; hub: SoFinanceHub }>('/finance/so-recon/close', {
    method: 'POST',
    body: JSON.stringify({ so_no: soNo }),
  })
}
