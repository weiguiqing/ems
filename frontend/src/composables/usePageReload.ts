import { onActivated, onDeactivated, onMounted, onUnmounted } from 'vue'
import { useEmsDataSync, type EmsDataChangeDetail } from '@/composables/useEmsDataSync'
import { isEditingField } from '@/utils/mergeListByKey'

export type PageReloadFn = (opts?: { quiet?: boolean }) => void | Promise<void>

/**
 * keep-alive：仅首次挂载拉数。
 * 切回标签、其它页写库、data-rev 一律不自动刷。
 * 只响应用户点的标签「刷新」(force / tab-refresh) 或页内刷新按钮。
 */
export function usePageReload(
  load: PageReloadFn,
  opts?: {
    match?: (detail: EmsDataChangeDetail) => boolean
    /** 勾选、抽屉、展开明细等：返回 true 则跳过非强制静默刷新 */
    busy?: () => boolean
  },
) {
  let quietBusy = false
  let active = true

  function shouldSkipQuiet(force: boolean): boolean {
    if (force) return false
    if (opts?.busy?.()) return true
    if (isEditingField()) return true
    return false
  }

  onMounted(() => {
    active = true
    void load()
  })

  onActivated(() => {
    active = true
  })

  onDeactivated(() => {
    active = false
  })

  useEmsDataSync((detail) => {
    if (!active || quietBusy) return
    // 只接受用户主动刷新，忽略全站自动广播
    const force = !!detail.force || detail.source === 'tab-refresh'
    if (!force) return
    if (shouldSkipQuiet(force)) return
    quietBusy = true
    Promise.resolve(load()).finally(() => {
      quietBusy = false
    })
  }, opts?.match)

  onUnmounted(() => {
    active = false
  })
}
