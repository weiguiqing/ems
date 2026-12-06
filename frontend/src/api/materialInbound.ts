/** 物料入库汇合 */
import { apiFetch } from './http'

export type MaterialInboundItem = {
  id: string
  record_id: number
  source: string
  source_label: string
  doc_no: string
  so_no: string
  customer_id: string
  customer_name: string
  material_code: string
  material_name: string
  spec?: string
  lot_no?: string
  qty: number
  min_pack_no?: string
  operator: string
  remark: string
  created_at: string
  status: string
  status_label: string
  in_stock: boolean
}

export type MaterialInboundHub = {
  run_at: string
  so_no: string
  hub_status: string
  hub_status_label: string
  summary: {
    total_lines: number
    purchase_lines: number
    customer_supply_lines: number
    purchase_qty: number
    customer_supply_qty: number
    total_qty: number
  }
  items: MaterialInboundItem[]
  can_approve?: boolean
  can_edit_owner?: boolean
}

export function fetchMaterialInbounds(params: { so_no?: string; q?: string; source?: string; customer_id?: string } = {}) {
  const qs = new URLSearchParams()
  if (params.so_no) qs.set('so_no', params.so_no)
  if (params.q) qs.set('q', params.q)
  if (params.source) qs.set('source', params.source)
  if (params.customer_id) qs.set('customer_id', params.customer_id)
  const s = qs.toString()
  return apiFetch<MaterialInboundHub>(`/warehouse/material-inbounds${s ? `?${s}` : ''}`)
}

export function approveMaterialInbound(receiptNo: string) {
  return apiFetch<{ receipt_no: string; line_count: number; status: string }>(
    `/warehouse/material-inbounds/${encodeURIComponent(receiptNo)}/approve`,
    { method: 'POST' },
  )
}

export function approveMaterialInboundBatch(receiptNos: string[]) {
  return apiFetch<{
    success_count: number
    fail_count: number
    line_count: number
    items: Array<{ receipt_no: string; line_count: number; status: string }>
    failed: Array<{ receipt_no: string; error: string }>
  }>('/warehouse/material-inbounds/approve-batch', {
    method: 'POST',
    body: JSON.stringify({ receipt_nos: receiptNos }),
  })
}

export function reverseMaterialInbound(receiptNo: string) {
  return apiFetch<{ receipt_no: string; line_count: number; status: string }>(
    `/warehouse/material-inbounds/${encodeURIComponent(receiptNo)}/reverse`,
    { method: 'POST' },
  )
}

export function changeMaterialInboundOwner(receiptNo: string, customerId: string) {
  return apiFetch<{ receipt_no: string; customer_id: string; customer_name: string; line_count: number; moved: number }>(
    `/warehouse/material-inbounds/${encodeURIComponent(receiptNo)}/owner`,
    { method: 'POST', body: JSON.stringify({ customer_id: customerId }) },
  )
}

export function changeMaterialInboundOwnerBatch(recordIds: number[], customerId: string) {
  return apiFetch<{ customer_id: string; customer_name: string; line_count: number; moved: number }>(
    '/warehouse/material-inbounds/owner-batch',
    { method: 'POST', body: JSON.stringify({ customer_id: customerId, record_ids: recordIds }) },
  )
}

export function updateMaterialInboundLines(
  lines: Array<{
    record_id: number
    customer_id: string
    material_name: string
    material_code: string
    qty: number
  }>,
) {
  return apiFetch<{ line_count: number; changed: number }>('/warehouse/material-inbounds/lines', {
    method: 'POST',
    body: JSON.stringify({ lines }),
  })
}

export function deleteMaterialInbounds(recordIds: number[]) {
  return apiFetch<{ deleted: number }>('/warehouse/material-inbounds/delete', {
    method: 'POST',
    body: JSON.stringify({ record_ids: recordIds }),
  })
}

export type MaterialLabelItem = {
  record_id: number
  doc_no?: string
  customer_id: string
  material_code: string
  material_name: string
  spec?: string
  lot_no?: string
  qty: number
  qty_text?: string
  min_pack_no?: string
  scan_text?: string
  barcode_text?: string
  qr_png?: string
  barcode_png?: string
}

/** 打开物料标签打印页（50×30mm），支持单行 ids 或整单 receipt_no */
export function openMaterialLabelPrint(opts: {
  recordIds?: number[]
  receiptNo?: string
  /** 打开后自动调起系统打印 */
  autoprint?: boolean
  includePending?: boolean
}) {
  const qs = new URLSearchParams()
  const ids = (opts.recordIds || []).filter((n) => n > 0)
  if (ids.length) qs.set('ids', ids.join(','))
  if (opts.receiptNo) qs.set('receipt_no', opts.receiptNo)
  if (opts.autoprint) qs.set('autoprint', '1')
  if (opts.includePending) qs.set('include_pending', '1')
  if (!ids.length && !opts.receiptNo) {
    throw new Error('缺少打印行或单据号')
  }
  window.open(`/static/material_label.html?${qs.toString()}`, '_blank')
}
