import { onActivated, onDeactivated, onMounted, onUnmounted } from 'vue'
import { useEmsDataSync, type EmsDataChangeDetail } from '@/composables/useEmsDataSync'

export type PageReloadFn = (opts?: { quiet?: boolean }) => void | Promise<void>

/**
 * keep-alive：挂载拉数、再次进入静默重拉；收到业务广播时防抖 quiet 重拉。
 * 后台缓存页不跟着重拉，切回标签时补拉，避免点完还要 F5。
 */
export function usePageReload(
  load: PageReloadFn,
  opts?: {
    match?: (detail: EmsDataChangeDetail) => boolean
  },
) {
  let skipNextActivated = false
  let quietBusy = false
  let active = true

  onMounted(() => {
    skipNextActivated = true
    active = true
    void load()
  })

  onActivated(() => {
    active = true
    if (skipNextActivated) {
      skipNextActivated = false
      return
    }
    void load({ quiet: true })
  })

  onDeactivated(() => {
    active = false
  })

  useEmsDataSync((detail) => {
    if (!active || quietBusy) return
    quietBusy = true
    const force = !!detail.force || detail.source === 'tab-refresh'
    Promise.resolve(load(force ? undefined : { quiet: true })).finally(() => {
      quietBusy = false
    })
  }, opts?.match)

  onUnmounted(() => {
    active = false
  })
}
