/** 机型工艺流程图 → 工程核对行工序勾选 */

import { lookupProcessFlow, type ProcessFlow } from '@/api/processFlows'

export type FlowHydrateBucket = Record<string, boolean | string>

/** 流程图细站 → 工程核对目录 key（route_no） */
const FLOW_STEP_TO_ORDER_KEY: Record<string, string> = {
  smt_load: 'smt',
  spi: 'smt',
  smt_bind: 'smt',
  smt_bind_t: 'smt',
  smt_bind_b: 'smt',
  smt_t: 'smt',
  smt_b: 'smt',
  smt: 'smt',
  prep: 'prep',
  dip_load: 'plugin',
  plugin: 'plugin',
  plugin_bind: 'plugin',
  pre_oven: 'pre_oven',
  post_oven: 'post_oven',
  ict: 'ict',
  post_solder: 'post_solder',
  post_solder_bind: 'post_solder',
  burn: 'burn',
  ate: 'ate',
  coating_load: 'coating',
  coating_pre: 'coating',
  coating_post: 'coating',
  coating: 'coating',
  qa: 'packing',
  packing: 'packing',
  pallet_pack: 'packing',
  assy: 'assy',
  assy_aging: 'assy',
  assy_pack: 'packing',
  assy_pallet: 'packing',
  assy_fct: 'assy_fct',
}

const SCAN_MODE_KEYS = new Set(['plugin', 'post_solder', 'assy'])

export function isModelFlowConfigured(flow: ProcessFlow | null | undefined): boolean {
  if (!flow) return false
  if (!(Number(flow.id || 0) > 0)) return false
  return (flow.steps || []).length > 0
}

/** 把已保存流程图落成工程核对行勾选（含扫码模式） */
export function bucketFromModelFlow(flow: ProcessFlow): FlowHydrateBucket {
  const bucket: FlowHydrateBucket = {}
  const steps = (flow.steps || []).map((s) => String(s || '').trim().toLowerCase()).filter(Boolean)
  for (const step of steps) {
    bucket[step] = true
    const orderKey = FLOW_STEP_TO_ORDER_KEY[step] || step
    bucket[orderKey] = true
  }
  const modes = flow.modes || {}
  for (const k of SCAN_MODE_KEYS) {
    if (!bucket[k]) continue
    const mode = String(modes[k] || '').trim().toLowerCase()
    bucket[`${k}_scan_mode`] = mode === 'bind' ? 'bind' : 'single'
  }
  return bucket
}

export async function lookupModelFlowForMaterial(
  internalCode: string,
  materialCode: string,
): Promise<ProcessFlow | null> {
  const mc = String(materialCode || '').trim()
  if (!mc) return null
  try {
    const flow = await lookupProcessFlow(String(internalCode || '').trim().toUpperCase(), mc)
    return isModelFlowConfigured(flow) ? flow : null
  } catch {
    return null
  }
}
