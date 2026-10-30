/** PDA 会话状态（本地 sessionStorage） */

export type PdaStation =
  | 'smt'
  | 'plugin'
  | 'post_solder'
  | 'coating'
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

export const PDA_STATION_LABELS: Record<PdaStation, string> = {
  smt: 'SMT',
  plugin: '插件',
  post_solder: '后焊',
  coating: '三防',
  packing: '包装入库',
  dip_fai: 'DIP首件',
  smt_ipqc: 'SMT巡检',
}

/** PDA 旧站码 → MRS W 站（扫码写库唯一用 W；包装站除外） */
const PDA_TO_MRS: Partial<Record<PdaStation, string>> = {
  smt: 'W07',
  plugin: 'W10',
  post_solder: 'W14',
  coating: 'W17',
}

/** 提交扫码 API 用的站码：统一 MRS W */
export function toProcessApiStation(station: string): string {
  const s = (station || '').trim()
  if (!s || s === 'packing' || s === 'dip_fai' || s === 'smt_ipqc') return s
  if (/^W\d+$/i.test(s)) return s.toUpperCase()
  return PDA_TO_MRS[s as PdaStation] || s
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
