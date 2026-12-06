import { apiFetch } from '@/api/http'

export type StdWorkHour = {
  id: number
  customer_code: string
  model_name: string
  model_key: string
  plugin_heads?: number | null
  qc_heads?: number | null
  oven_heads?: number | null
  std_seconds?: number | null
  post_solder_heads?: number | null
  upc_per_hour?: number | null
  total_heads?: number | null
  line_body?: string
  solder_paste_g?: number | null
  img_t_path?: string
  img_b_path?: string
  img_t_name?: string
  img_b_name?: string
  img_t_url?: string
  img_b_url?: string
  source_file?: string
  remark?: string
  synced_at?: string | null
  updated_by?: string
  updated_at?: string | null
}

export type StdWorkHourList = {
  total: number
  page: number
  page_size: number
  items: StdWorkHour[]
}

export function fetchStdWorkHours(params: {
  q?: string
  customer_code?: string
  page?: number
  page_size?: number
}) {
  const sp = new URLSearchParams()
  if (params.q) sp.set('q', params.q)
  if (params.customer_code) sp.set('customer_code', params.customer_code)
  if (params.page) sp.set('page', String(params.page))
  if (params.page_size) sp.set('page_size', String(params.page_size))
  const q = sp.toString()
  return apiFetch<StdWorkHourList>(`/engineering/std-work-hours${q ? `?${q}` : ''}`)
}

export function upsertStdWorkHour(body: Partial<StdWorkHour> & { customer_code: string; model_name: string }) {
  return apiFetch<StdWorkHour>('/engineering/std-work-hours', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function deleteStdWorkHour(id: number) {
  return apiFetch<{ ok: boolean }>(`/engineering/std-work-hours/${id}`, { method: 'DELETE' })
}

export function syncStdWorkHours(opts?: { force_all?: boolean; customers?: string }) {
  const sp = new URLSearchParams()
  if (opts?.force_all) sp.set('force_all', 'true')
  if (opts?.customers) sp.set('customers', opts.customers)
  const q = sp.toString()
  return apiFetch<Record<string, unknown>>(`/engineering/std-work-hours/sync${q ? `?${q}` : ''}`, {
    method: 'POST',
    timeoutMs: 600000,
  })
}

export function uploadStdWorkHourImage(id: number, side: 't' | 'b', file: File) {
  const fd = new FormData()
  fd.append('side', side)
  fd.append('file', file)
  return apiFetch<StdWorkHour>(`/engineering/std-work-hours/${id}/image`, {
    method: 'POST',
    body: fd,
    timeoutMs: 120000,
  })
}

export async function exportStdWorkHoursBlob(params: { q?: string; customer_code?: string }) {
  const sp = new URLSearchParams()
  if (params.q) sp.set('q', params.q)
  if (params.customer_code) sp.set('customer_code', params.customer_code)
  const q = sp.toString()
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const res = await fetch(`/api/engineering/std-work-hours/export${q ? `?${q}` : ''}`, {
    headers: token ? { 'X-Auth-Token': token } : {},
    cache: 'no-store',
  })
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    throw new Error(text || `export failed ${res.status}`)
  }
  const cd = res.headers.get('Content-Disposition') || ''
  const m = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(cd)
  const filename = decodeURIComponent(m?.[1] || m?.[2] || '标准工时.xlsx')
  return { blob: await res.blob(), filename }
}
