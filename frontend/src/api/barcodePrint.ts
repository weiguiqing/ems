import { apiFetch } from '@/api/http'

export type BarcodePrintRecord = {
  id: number
  source_type: string
  machine_code: string
  source_file: string
  sheet_name: string
  row_no: number
  order_no: string
  purchase_no?: string | null
  pcba_code: string
  model_name: string
  bom_version: string
  qty: number
  seq_start: string
  seq_end: string
  printed_at: string
  picker: string
  picked_at: string
  reprint_note: string
  arrived?: boolean | null
  arrived_at: string
  remark: string
  parse_status: string
  parse_message: string
}

export type BarcodePrintList = {
  total: number
  page: number
  page_size: number
  items: BarcodePrintRecord[]
}

export async function fetchBarcodePrintRecords(params: {
  q?: string
  source_type?: string
  machine_code?: string
  order_no?: string
  barcode?: string
  page?: number
  page_size?: number
}) {
  const qs = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v != null && v !== '') qs.set(k, String(v))
  })
  return apiFetch<BarcodePrintList>(`/barcode-print/records?${qs}`)
}

export async function syncBarcodePrint(machines = '') {
  const q = machines ? `?machines=${encodeURIComponent(machines)}` : ''
  return apiFetch<{
    ok: boolean
    message?: string
    files?: number
    upserted?: number
    ranges?: number
    skipped?: number
    errors?: number
  }>(`/barcode-print/sync${q}`, { method: 'POST' })
}

export async function lookupBarcodePrint(barcode: string) {
  return apiFetch<{
    ok: boolean
    barcode: string
    message?: string
    order_no?: string
    purchase_no?: string
    pcba_code?: string
    model_code?: string
    machine_code?: string
    source_type?: string
    seq_from?: number
    seq_to?: number
  }>(`/barcode-print/lookup?barcode=${encodeURIComponent(barcode)}`)
}

export async function checkBarcodePrintRange(params: {
  seq_start: string
  seq_end?: string
  exclude_id?: number
}) {
  const qs = new URLSearchParams()
  if (params.seq_start) qs.set('seq_start', params.seq_start)
  if (params.seq_end) qs.set('seq_end', params.seq_end)
  if (params.exclude_id) qs.set('exclude_id', String(params.exclude_id))
  return apiFetch<{
    ok: boolean
    parseable: boolean
    conflict: boolean
    /** duplicate=完全相同号段；overlap=区间交叉；mixed=两种都有 */
    conflict_kind?: string
    message: string
    conflicts?: Array<{
      kind: string
      conflict_kind?: string
      order_no: string
      range: string
    }>
  }>(`/barcode-print/check-range?${qs}`)
}

export async function saveBarcodePrintRecord(body: Record<string, unknown>) {
  return apiFetch<{ ok: boolean; id: number; parse_status: string; parse_message: string }>(
    '/barcode-print/records',
    { method: 'POST', body: JSON.stringify(body) },
  )
}

export async function deleteBarcodePrintRecord(id: number) {
  return apiFetch<{ ok: boolean; id: number; order_no?: string }>(`/barcode-print/records/${id}`, {
    method: 'DELETE',
  })
}
