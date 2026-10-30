/** 财务模块：订单确认（录单后核对金额） */
import { apiFetch } from './http'
import type { SalesOrder } from './sales'

export function fetchFinancePendingOrders(params?: {
  q?: string
  scope?: 'pending' | 'retained'
  page?: number
  page_size?: number
}) {
  const sp = new URLSearchParams()
  if (params?.q) sp.set('q', params.q)
  sp.set('scope', params?.scope || 'pending')
  sp.set('page', String(params?.page ?? 1))
  sp.set('page_size', String(params?.page_size ?? 50))
  return apiFetch<{ items: SalesOrder[]; total: number; page: number; page_size: number; scope?: string }>(
    `/finance/sales-orders/pending?${sp}`,
  )
}

export function fetchFinanceOrderDetail(soId: number) {
  return apiFetch<SalesOrder>(`/finance/sales-orders/${soId}`)
}

export function financeApproveOrder(soId: number) {
  return apiFetch<SalesOrder>(`/finance/sales-orders/${soId}/approve`, { method: 'POST' })
}

export function financeRejectOrder(soId: number, remark = '') {
  return apiFetch<SalesOrder>(`/finance/sales-orders/${soId}/reject`, {
    method: 'POST',
    body: JSON.stringify({ remark }),
  })
}

/** 财务确认后回退草稿（改数量等） */
export function financeRollbackOrder(soId: number, remark = '') {
  return apiFetch<SalesOrder>(`/finance/sales-orders/${soId}/rollback`, {
    method: 'POST',
    body: JSON.stringify({ remark }),
  })
}

/** 财务确认后取消（作废）订单 */
export function financeVoidOrder(soId: number, remark = '') {
  return apiFetch<SalesOrder>(`/finance/sales-orders/${soId}/void`, {
    method: 'POST',
    body: JSON.stringify({ remark }),
  })
}
