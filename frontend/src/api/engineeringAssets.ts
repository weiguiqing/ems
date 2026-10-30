/** 工程资料：贴片坐标 / Gerber */
import { apiFetch, ApiError } from './http'

export type PlacementRow = {
  id?: number | null
  bom_model_id?: number | null
  internal_code: string
  model_code: string
  model_name?: string | null
  board_name?: string | null
  folder_name?: string | null
  source_file?: string
  file_format?: string
  units?: string
  line_count?: number
  source?: string
  status?: string
  audit_status?: string
  audit_message?: string
  asset_status?: string
  bom_status?: string
  order_count?: number
  synced_at?: string | null
  updated_at?: string | null
}

export type PlacementLine = {
  id: number
  refdes: string
  comment?: string | null
  footprint?: string | null
  layer?: string | null
  mid_x?: number | null
  mid_y?: number | null
  rotation?: number | null
  skip?: boolean
  material_hint?: string | null
}

export type PlacementImportResult = {
  status: string
  message: string
  lines?: number
  placement_file_id?: number
  audit_status?: string
  audit_message?: string
  internal_code?: string
  model_code?: string
  file?: string
}

export type GerberRow = {
  id?: number | null
  bom_model_id?: number | null
  internal_code: string
  model_code: string
  model_name?: string | null
  package_name?: string
  folder_name?: string | null
  source_path?: string
  file_count?: number
  source?: string
  status?: string
  audit_status?: string
  audit_message?: string
  asset_status?: string
  bom_status?: string
  order_count?: number
  synced_at?: string | null
  updated_at?: string | null
}

export type GerberFile = {
  name: string
  size?: number
  ext?: string
  kind?: string
  valid?: boolean
  message?: string
}

export type GerberImportResult = {
  status: string
  message: string
  file_count?: number
  gerber_package_id?: number
  audit_status?: string
  audit_message?: string
  internal_code?: string
  model_code?: string
  package?: string
}

function authHeaders(): Record<string, string> {
  const token = localStorage.getItem('ems_auth_token') || ''
  return token ? { 'X-Auth-Token': token } : {}
}

async function downloadBlob(path: string, fallbackName: string) {
  const res = await fetch(`/api${path}`, {
    method: 'GET',
    headers: authHeaders(),
    cache: 'no-store',
  })
  if (!res.ok) {
    let msg = res.statusText
    try {
      const body = await res.json()
      msg = body.detail || body.message || msg
    } catch {
      /* ignore */
    }
    throw new ApiError(typeof msg === 'string' ? msg : JSON.stringify(msg), res.status)
  }
  const cd = res.headers.get('Content-Disposition') || ''
  let filename = fallbackName
  const m = /filename\*?=(?:UTF-8''|")?([^";]+)/i.exec(cd)
  if (m?.[1]) {
    try {
      filename = decodeURIComponent(m[1].replace(/"/g, ''))
    } catch {
      filename = m[1].replace(/"/g, '')
    }
  }
  return { blob: await res.blob(), filename }
}

export function fetchPlacements(params: {
  internal_code?: string
  keyword?: string
  limit?: number
  offset?: number
} = {}) {
  const qs = new URLSearchParams()
  if (params.internal_code) qs.set('internal_code', params.internal_code)
  if (params.keyword) qs.set('keyword', params.keyword)
  qs.set('limit', String(params.limit ?? 300))
  if (params.offset) qs.set('offset', String(params.offset))
  const s = qs.toString()
  return apiFetch<PlacementRow[]>(`/engineering/placements${s ? `?${s}` : ''}`)
}

export function fetchPlacementLines(fileId: number, keyword = '') {
  const qs = keyword ? `?keyword=${encodeURIComponent(keyword)}` : ''
  return apiFetch<PlacementLine[]>(`/engineering/placements/${fileId}/lines${qs}`)
}

export async function importPlacement(form: FormData) {
  return apiFetch<PlacementImportResult>('/engineering/placements/import', {
    method: 'POST',
    body: form,
    timeoutMs: 120000,
  })
}

export function deletePlacement(fileId: number) {
  return apiFetch<{ message: string }>(`/engineering/placements/${fileId}`, { method: 'DELETE' })
}

export function exportPlacement(fileId: number) {
  return downloadBlob(`/engineering/placements/${fileId}/export`, `placement_${fileId}.txt`)
}

export function fetchGerbers(params: {
  internal_code?: string
  keyword?: string
  limit?: number
  offset?: number
} = {}) {
  const qs = new URLSearchParams()
  if (params.internal_code) qs.set('internal_code', params.internal_code)
  if (params.keyword) qs.set('keyword', params.keyword)
  qs.set('limit', String(params.limit ?? 300))
  if (params.offset) qs.set('offset', String(params.offset))
  const s = qs.toString()
  return apiFetch<GerberRow[]>(`/engineering/gerbers${s ? `?${s}` : ''}`)
}

export function fetchGerberFiles(packageId: number) {
  return apiFetch<GerberFile[]>(`/engineering/gerbers/${packageId}/files`)
}

export async function importGerber(form: FormData) {
  return apiFetch<GerberImportResult>('/engineering/gerbers/import', {
    method: 'POST',
    body: form,
    timeoutMs: 180000,
  })
}

export function deleteGerber(packageId: number) {
  return apiFetch<{ message: string }>(`/engineering/gerbers/${packageId}`, { method: 'DELETE' })
}

export function exportGerber(packageId: number) {
  return downloadBlob(`/engineering/gerbers/${packageId}/export`, `gerber_${packageId}.zip`)
}

export function reauditGerber(packageId: number) {
  return apiFetch<{
    gerber_package_id: number
    audit_status: string
    audit_message: string
    file_count: number
    files: GerberFile[]
  }>(`/engineering/gerbers/${packageId}/reaudit`, { method: 'POST' })
}

export function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}
