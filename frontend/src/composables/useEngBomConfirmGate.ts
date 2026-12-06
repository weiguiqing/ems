import { computed, type ComputedRef, type Ref } from 'vue'

/** 工程核对：有 BOM 行先核完；已就绪行可先核对通过，无 BOM 行后续补充 */
export type EngGateLine = {
  id?: number | null
  material_code?: string | null
  bom_model_id?: number | null
}

export function useEngBomConfirmGate(opts: {
  lines: Ref<EngGateLine[]> | ComputedRef<EngGateLine[]>
  /** 订单是否要求绑 BOM；默认 true */
  requireBom?: Ref<boolean> | ComputedRef<boolean>
  isViewed: (row: EngGateLine) => boolean
  processCount: (row: EngGateLine) => number
}) {
  const needBom = computed(() => {
    if (!opts.requireBom) return true
    return opts.requireBom.value !== false
  })

  /** 已选定 BOM 的行（与是否「强制 BOM」无关；强制只影响「0 行是否允许通过」） */
  const withBomLines = computed(() =>
    (opts.lines.value || []).filter((l) => Number(l.bom_model_id || 0) > 0),
  )

  const withoutBomLines = computed(() => {
    if (!needBom.value) return [] as EngGateLine[]
    return (opts.lines.value || []).filter((l) => !(Number(l.bom_model_id || 0) > 0))
  })

  function isWithBomLineReady(row: EngGateLine) {
    if (!(Number(row.bom_model_id || 0) > 0)) return false
    return opts.isViewed(row) && opts.processCount(row) > 0
  }

  /** 已有 BOM 的行全部：看过明细 + 至少一道工序 */
  const withBomPhaseDone = computed(() => {
    const rows = withBomLines.value
    if (!rows.length) return true
    return rows.every((r) => isWithBomLineReady(r))
  })

  const withBomReadyCount = computed(
    () => withBomLines.value.filter((r) => isWithBomLineReady(r)).length,
  )

  /** 无 BOM 行：在有 BOM 阶段未完成前禁止搜绑 */
  function isBomSelectLocked(row: EngGateLine) {
    if (!needBom.value) return false
    if (Number(row.bom_model_id || 0) > 0) return false
    if (!withBomLines.value.length) return false
    return !withBomPhaseDone.value
  }

  function bomSelectLockTitle(row: EngGateLine) {
    if (!isBomSelectLocked(row)) return ''
    return `请先完成有 BOM 机型（已就绪 ${withBomReadyCount.value}/${withBomLines.value.length}：查看明细+勾选工序），再处理无 BOM 行`
  }

  const phaseTip = computed(() => {
    if (!needBom.value) return ''
    const withN = withBomLines.value.length
    const withoutN = withoutBomLines.value.length
    if (!withN || !withoutN) return ''
    if (!withBomPhaseDone.value) {
      return `请先完成有 BOM 的 ${withN} 行（查看明细+勾选工序），当前 ${withBomReadyCount.value}/${withN}；完成后可先核对通过，无 BOM 的 ${withoutN} 行稍后补充。`
    }
    return `有 BOM 机型已就绪（${withBomReadyCount.value}/${withN}），可先点「核对通过」；剩余 ${withoutN} 行无 BOM 可之后补充核对。`
  })

  return {
    needBom,
    withBomLines,
    withoutBomLines,
    withBomPhaseDone,
    withBomReadyCount,
    isWithBomLineReady,
    isBomSelectLocked,
    bomSelectLockTitle,
    phaseTip,
  }
}
