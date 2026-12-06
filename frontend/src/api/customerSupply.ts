import { apiFetch } from '@/api/http'

export type CustomerSupplyLine = {
  id: number
  material_code: string
  material_name: string
  spec?: string
  unit?: string
  qty: number
  pass_qty: number
  fail_qty: number
  posted_qty: number
  returned_qty: number
  remark?: string
}

export type CustomerSupplyOrder = {
  id: number
  cs_no: string
  so_id?: number | null
  so_no?: string
  customer_code: string
  customer_name: string
  status: string
  remark?: string
  lines?: CustomerSupplyLine[]
}

export function fetchCustomerSupplies(opts: { q?: string; so_id?: number } = {}) {
  const n = new URLSearchParams()
  if (opts.q) n.set('q', opts.q)
  if (opts.so_id) n.set('so_id', String(opts.so_id))
  const s = n.toString()
  return apiFetch<{ items: CustomerSupplyOrder[] }>(`/customer-supply/orders${s ? `?${s}` : ''}`)
}

export type CustomerSupplyFromSoPreview = {
  so_id: number
  so_no: string
  customer_code?: string
  customer_name?: string
  material_source?: string
  existing_cs_id?: number | null
  existing_cs_no?: string
  existing_cs_status?: string
  items: Array<{ material_code: string; material_name?: string; unit?: string; qty: number }>
  hint?: string
}

export function previewCustomerSupplyFromSo(params: { so_id?: number; so_no?: string }) {
  const qs = new URLSearchParams()
  if (params.so_id) qs.set('so_id', String(params.so_id))
  if (params.so_no) qs.set('so_no', params.so_no)
  const s = qs.toString()
  return apiFetch<CustomerSupplyFromSoPreview>(`/customer-supply/from-so/preview${s ? `?${s}` : ''}`)
}

export function createCustomerSupplyFromSo(body: {
  so_id?: number
  so_no?: string
  remark?: string
  force_new?: boolean
}) {
  return apiFetch<CustomerSupplyOrder>('/customer-supply/from-so', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function createCustomerSupply(body: {
  so_id?: number | null
  so_no?: string
  customer_code: string
  customer_name?: string
  remark?: string
  lines: Array<{
    material_code: string
    material_name?: string
    spec?: string
    qty: number
    unit?: string
    remark?: string
  }>
}) {
  return apiFetch<CustomerSupplyOrder>('/customer-supply/orders', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function setCustomerSupplyStatus(id: number, status: string) {
  return apiFetch<CustomerSupplyOrder>(`/customer-supply/orders/${id}/status`, {
    method: 'POST',
    body: JSON.stringify({ status }),
  })
}

export function judgeCustomerSupply(
  id: number,
  lines: Array<{ line_id: number; pass_qty: number; fail_qty: number }>,
) {
  return apiFetch<CustomerSupplyOrder>(`/customer-supply/orders/${id}/judge`, {
    method: 'POST',
    body: JSON.stringify({ lines }),
  })
}

export function postCustomerSupplyPass(id: number) {
  return apiFetch<{ cs_no: string; status: string; posted: Array<Record<string, unknown>> }>(
    `/customer-supply/orders/${id}/post-pass`,
    { method: 'POST', body: JSON.stringify({}) },
  )
}

export function reverseCustomerSupplyPass(id: number) {
  return apiFetch<CustomerSupplyOrder>(`/customer-supply/orders/${id}/post-pass/reverse`, {
    method: 'POST',
  })
}

export function returnCustomerSupply(id: number, remark = '') {
  return apiFetch<{ id: number; return_no: string; total_qty: number }>(
    `/customer-supply/orders/${id}/return`,
    { method: 'POST', body: JSON.stringify({ remark }) },
  )
}

export function reverseCustomerSupplyReturn(rid: number) {
  return apiFetch<{ id: number; return_no: string; status: string }>(
    `/customer-supply/returns/${rid}/reverse`,
    { method: 'POST' },
  )
}
