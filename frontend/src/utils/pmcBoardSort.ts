/** 与生产指挥台看板同一套排序：已排日计划优先 → 线体 → sort_order（加急置顶）→ id */

export type PmcBoardSortable = {
  id?: number | null
  line_no?: string | null
  sort_order?: number | null
  day_qty_sum?: number | null
}

export function sortPmcBoardTasks<T extends PmcBoardSortable>(list: T[]): T[] {
  return [...list].sort((a, b) => {
    const ap = Number(a.day_qty_sum || 0) > 0 ? 0 : 1
    const bp = Number(b.day_qty_sum || 0) > 0 ? 0 : 1
    if (ap !== bp) return ap - bp
    const al = String(a.line_no || '')
    const bl = String(b.line_no || '')
    if (al !== bl) return al.localeCompare(bl, 'zh-CN')
    const so = Number(a.sort_order || 0) - Number(b.sort_order || 0)
    if (so) return so
    return Number(a.id || 0) - Number(b.id || 0)
  })
}
