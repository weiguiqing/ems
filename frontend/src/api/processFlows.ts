import { apiFetch } from '@/api/http'

export type ProcessFlowStepDef = {
  code: string
  label: string
  has_scan_mode?: boolean
}

export type ProcessFlowMajor = {
  major: string
  label: string
  steps: ProcessFlowStepDef[]
}

export type ProcessFlowScanMode = 'single' | 'bind'

export type ProcessFlow = {
  id: number
  internal_code: string
  model_code: string
  model_name?: string | null
  bom_model_id?: number | null
  steps: string[]
  modes?: Record<string, ProcessFlowScanMode | string>
  plant_steps: string[]
  route_display: string
  remark?: string | null
  updated_by?: string | null
  updated_at?: string | null
  created_at?: string | null
}

export type ProcessFlowSaveIn = {
  internal_code: string
  model_code: string
  model_name?: string | null
  bom_model_id?: number | null
  steps: string[]
  modes?: Record<string, ProcessFlowScanMode | string>
  remark?: string | null
}

export type BomModelPick = {
  id?: number | null
  bom_model_id?: number | null
  internal_code: string
  model_code: string
  model_name?: string | null
  customer_name?: string
  purchase_no?: string
}

export async function fetchProcessFlowCatalog() {
  return apiFetch<ProcessFlowMajor[]>('/engineering/process-flows/catalog')
}

export async function fetchProcessFlows(params: { internal_code?: string; keyword?: string } = {}) {
  const u = new URLSearchParams()
  if (params.internal_code) u.set('internal_code', params.internal_code)
  if (params.keyword) u.set('keyword', params.keyword)
  const s = u.toString()
  return apiFetch<ProcessFlow[]>(`/engineering/process-flows${s ? `?${s}` : ''}`)
}

export async function lookupProcessFlow(internal_code: string, model_code: string) {
  const u = new URLSearchParams({ internal_code, model_code })
  return apiFetch<ProcessFlow>(`/engineering/process-flows/lookup?${u}`)
}

export async function saveProcessFlow(body: ProcessFlowSaveIn) {
  return apiFetch<ProcessFlow>('/engineering/process-flows', {
    method: 'PUT',
    body: JSON.stringify(body),
  })
}

export async function deleteProcessFlow(flowId: number) {
  return apiFetch<{ ok: boolean; message: string }>(`/engineering/process-flows/${flowId}`, {
    method: 'DELETE',
  })
}

export async function fetchEngModelsForFlow(params: { keyword?: string; internal_code?: string } = {}) {
  const u = new URLSearchParams()
  if (params.keyword) u.set('keyword', params.keyword)
  if (params.internal_code) u.set('internal_code', params.internal_code)
  const s = u.toString()
  return apiFetch<BomModelPick[]>(`/engineering/process-flows/models${s ? `?${s}` : ''}`)
}
