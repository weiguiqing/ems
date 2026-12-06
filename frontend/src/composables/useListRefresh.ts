import { onActivated, onDeactivated, ref } from 'vue'
import { emitEmsDataChanged, useEmsDataSync, type EmsDataChangeDetail } from '@/composables/useEmsDataSync'
import { isEditingField } from '@/utils/mergeListByKey'

/**
 * 列表页操作后立刻刷新：强制表格重挂载 + 重拉数据。
 * 远端广播只 quiet 重拉，不 bumpList，避免鼠标旁按钮因整表重挂而点不到。
 * busy / 正在输入时跳过远端 quiet，避免勾选被冲掉。
 */
export function useListRefresh(opts?: {
  scope?: string
  match?: (detail: EmsDataChangeDetail) => boolean
  onRemote?: (opts?: { quiet?: boolean }) => void | Promise<void>
  /** 勾选、抽屉、展开等交互中返回 true */
  busy?: () => boolean
}) {
  const listKey = ref(0)
  let suppressRemoteUntil = 0
  let active = true

  function bumpList() {
    listKey.value += 1
  }

  async function refreshAfterAction(
    load: (opts?: { quiet?: boolean }) => void | Promise<void>,
    detail: EmsDataChangeDetail = {},
  ) {
    bumpList()
    suppressRemoteUntil = Date.now() + 800
    await load()
    emitEmsDataChanged({ scope: opts?.scope || 'all', ...detail })
  }

  onActivated(() => {
    active = true
  })
  onDeactivated(() => {
    active = false
  })

  if (opts?.onRemote) {
    useEmsDataSync((detail) => {
      if (!active) return
      if (Date.now() < suppressRemoteUntil) return
      // 只接受用户主动刷新，忽略全站自动广播
      const force = !!detail.force || detail.source === 'tab-refresh'
      if (!force) return
      if (opts.busy?.() || isEditingField()) return
      void opts.onRemote!()
    }, opts.match)
  }

  return { listKey, bumpList, refreshAfterAction, emitEmsDataChanged }
}
