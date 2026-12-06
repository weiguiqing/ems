/** PDA 会话状态（本地 sessionStorage） */

export type PdaStation =
  | 'prep'
  | 'plugin'
  | 'post_solder'
  | 'burn'
  | 'coating'
  | 'assy'
  | 'assy_fct'
  | 'smt'
  | 'packing'
  | 'dip_fai'
  | 'smt_ipqc'

export interface PdaOrderPick {
  line_key: string
  purchase_no: string
  product_goods_no?: string
  customer_name?: string
  product_name?: string
  output_qty?: number
  packing_pending_qty?: number
  packing_shipped_qty?: number
  /** 销售订单 id，出库交接用 */
  so_id?: number | null
  pending_ship_qty?: number
  shipped_local_qty?: number
}

/** 与全链路工序产出人工站对齐（AOI/ICT/ATE 为机台自动，不做 PDA 入口） */
export const PDA_MANUAL_STATIONS: Array<{
  code: PdaStation
  label: string
  desc: string
}> = [
  // 成型改为订单进度人工确认，不做 PDA 扫码
  { code: 'plugin', label: '插件', desc: '选订单 → 扫板码过站' },
  { code: 'post_solder', label: '后焊', desc: '手工扫码过站' },
  { code: 'burn', label: '烧录', desc: '选订单 → 扫板码过站' },
  { code: 'coating', label: '涂覆', desc: '选订单 → 扫板码过站' },
  { code: 'assy', label: '组装', desc: '选订单 → 扫板码过站' },
  { code: 'assy_fct', label: '整测', desc: '选订单 → 扫板码过站' },
]

export const PDA_STATION_LABELS: Record<PdaStation, string> = {
  prep: '成型',
  plugin: '插件',
  post_solder: '后焊',
  burn: '烧录',
  coating: '涂覆',
  assy: '组装',
  assy_fct: '整测',
  smt: 'SMT',
  packing: '包装入库',
  dip_fai: 'DIP首件',
  smt_ipqc: 'SMT巡检',
}

/** PDA 站码 → 过站 API 本厂站码 */
const PDA_TO_API: Partial<Record<PdaStation, string>> = {
  prep: 'prep',
  plugin: 'plugin',
  post_solder: 'post_solder',
  burn: 'burn',
  coating: 'coating',
  assy: 'assy',
  assy_fct: 'assy_fct',
  smt: 'smt',
}

/** 历史智硕 W → 本厂码（旧 PDA 会话兜底） */
const W_TO_PLANT: Record<string, string> = {
  W01: 'prep',
  W04: 'smt_bind',
  W07: 'smt',
  W10: 'plugin',
  W14: 'post_solder',
  W44: 'post_solder',
  W13: 'ict',
  W15: 'burn',
  W16: 'ate',
  W17: 'coating',
  W21: 'assy',
  W24: 'assy_fct',
  W28: 'packing',
  W40: 'repair',
  W41: 'repair_qa',
  W42: 'pre_oven',
  W05: 'pre_oven',
}

/** 提交扫码 API 用的站码 */
export function toProcessApiStation(station: string): string {
  const s = (station || '').trim()
  if (!s || s === 'packing' || s === 'dip_fai' || s === 'smt_ipqc') return s
  const up = s.toUpperCase()
  if (/^W\d+$/i.test(s) && W_TO_PLANT[up]) return W_TO_PLANT[up]
  return PDA_TO_API[s as PdaStation] || s.toLowerCase()
}

const K_STATION = 'ems_pda_station'
const K_ORDER = 'ems_pda_order'
const K_GUARD = 'ems_pda_guard'

export function getPdaStation(): PdaStation | '' {
  const v = (sessionStorage.getItem(K_STATION) || '').trim()
  return (v as PdaStation) || ''
}

export function setPdaStation(station: PdaStation | '') {
  if (!station) sessionStorage.removeItem(K_STATION)
  else sessionStorage.setItem(K_STATION, station)
}

export function getPdaOrder(): PdaOrderPick | null {
  try {
    const raw = sessionStorage.getItem(K_ORDER)
    if (!raw) return null
    return JSON.parse(raw) as PdaOrderPick
  } catch {
    return null
  }
}

export function setPdaOrder(order: PdaOrderPick | null) {
  if (!order) sessionStorage.removeItem(K_ORDER)
  else sessionStorage.setItem(K_ORDER, JSON.stringify(order))
}

/** 用采购/客户 PO 号解析销售单 so_id，供包装封箱→出库交接 */
export async function resolvePdaSoId(purchaseNo: string): Promise<number | undefined> {
  const q = (purchaseNo || '').trim()
  if (!q) return undefined
  try {
    const { fetchSalesOrders } = await import('@/api/sales')
    const res = await fetchSalesOrders({ q, page_size: 5 })
    const items = res.items || []
    const hit =
      items.find((x) => (x.external_po_no || '').trim() === q) ||
      items.find((x) => (x.so_no || '').trim() === q) ||
      items[0]
    const sid = Number(hit?.id || 0)
    return sid > 0 ? sid : undefined
  } catch {
    return undefined
  }
}

export function clearPdaOrder() {
  sessionStorage.removeItem(K_ORDER)
}

export function getPdaGuard(): boolean {
  return sessionStorage.getItem(K_GUARD) === '1'
}

export function setPdaGuard(on: boolean) {
  if (on) sessionStorage.setItem(K_GUARD, '1')
  else sessionStorage.removeItem(K_GUARD)
}
