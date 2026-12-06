import { type Ref } from 'vue'
import { type RouteLocationNormalizedLoaded } from 'vue-router'
import { fetchSalesOrder } from '@/api/sales'

/**
 * 智能体看板：从 route 的 q / so_id 同步筛选词（编排深链常用 so_id）。
 * 仅在深链有值时写入；干净入口不强制盖掉用户已输入内容。
 */
export async function syncAgentBoardQ(
  route: RouteLocationNormalizedLoaded,
  q: Ref<string>,
): Promise<void> {
  const qq = String(route.query.q || '').trim()
  if (qq) {
    if (qq !== q.value) q.value = qq
    return
  }
  const sid = Number(route.query.so_id || 0)
  if (!(sid > 0)) return
  try {
    const so = await fetchSalesOrder(sid)
    const no = (so.external_po_no || so.so_no || '').trim()
    if (no && no !== q.value) q.value = no
  } catch {
    /* 忽略：仍可无筛选加载 */
  }
}
