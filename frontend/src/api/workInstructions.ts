import { apiFetch } from '@/api/http'

export type WorkInstructionStep = {
  id: number
  doc_id: number
  step_no: number
  start_sec: number
  end_sec: number
  duration_sec: number
  step_label: string
  step_desc: string
  key_action: string
  img_start_url?: string
  img_end_url?: string
  img_ref_url?: string
  remark?: string
}

export type WorkInstruction = {
  id: number
  title: string
  customer_code: string
  model_name: string
  model_key?: string
  process_name: string
  video_name?: string
  video_url?: string
  video_duration_sec?: number | null
  status: string
  remark?: string
  step_count?: number
  steps?: WorkInstructionStep[]
  updated_at?: string | null
}

export type WorkInstructionList = {
  total: number
  page: number
  page_size: number
  items: WorkInstruction[]
}

export function fetchWorkInstructions(params: {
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
  return apiFetch<WorkInstructionList>(`/engineering/work-instructions${q ? `?${q}` : ''}`)
}

export function fetchWorkInstruction(id: number) {
  return apiFetch<WorkInstruction>(`/engineering/work-instructions/${id}`)
}

export function createWorkInstruction(body: Partial<WorkInstruction>) {
  return apiFetch<WorkInstruction>('/engineering/work-instructions', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function updateWorkInstruction(id: number, body: Partial<WorkInstruction>) {
  return apiFetch<WorkInstruction>(`/engineering/work-instructions/${id}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export function deleteWorkInstruction(id: number) {
  return apiFetch<{ ok: boolean }>(`/engineering/work-instructions/${id}`, { method: 'DELETE' })
}

export function uploadWorkInstructionVideo(id: number, file: File) {
  const fd = new FormData()
  fd.append('file', file)
  return apiFetch<WorkInstruction>(`/engineering/work-instructions/${id}/video`, {
    method: 'POST',
    body: fd,
    timeoutMs: 600000,
  })
}

export function generateWorkInstructionDraft(id: number, stepCount = 6) {
  return apiFetch<WorkInstruction>(`/engineering/work-instructions/${id}/generate`, {
    method: 'POST',
    body: JSON.stringify({ step_count: stepCount }),
    timeoutMs: 300000,
  })
}

export function aiFillWorkInstructionSteps(id: number) {
  return apiFetch<WorkInstruction & { ai_mode?: string; ai_filled?: number }>(
    `/engineering/work-instructions/${id}/ai-fill`,
    {
      method: 'POST',
      timeoutMs: 300000,
    },
  )
}

export function upsertWorkInstructionStep(docId: number, body: Partial<WorkInstructionStep>) {
  return apiFetch<WorkInstruction>(`/engineering/work-instructions/${docId}/steps`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function deleteWorkInstructionStep(docId: number, stepId: number) {
  return apiFetch<WorkInstruction>(`/engineering/work-instructions/${docId}/steps/${stepId}`, {
    method: 'DELETE',
  })
}

export function uploadWorkInstructionStepImage(
  docId: number,
  stepId: number,
  side: 'start' | 'end' | 'ref',
  file: File,
) {
  const fd = new FormData()
  fd.append('side', side)
  fd.append('file', file)
  return apiFetch<WorkInstruction>(`/engineering/work-instructions/${docId}/steps/${stepId}/image`, {
    method: 'POST',
    body: fd,
    timeoutMs: 120000,
  })
}

export async function exportWorkInstructionBlob(id: number) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const res = await fetch(`/api/engineering/work-instructions/${id}/export`, {
    headers: token ? { 'X-Auth-Token': token } : {},
    cache: 'no-store',
  })
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    throw new Error(text || `export failed ${res.status}`)
  }
  const cd = res.headers.get('Content-Disposition') || ''
  const m = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(cd)
  const filename = decodeURIComponent(m?.[1] || m?.[2] || '作业指导书.xlsx')
  return { blob: await res.blob(), filename }
}
