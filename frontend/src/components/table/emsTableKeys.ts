/** 表头筛选：页面可提供服务端筛选（分页列表仅本地筛无效） */
export const EMS_TABLE_SERVER_FILTER = 'emsTableServerFilter'

export type EmsTableServerFilterPayload = {
  prop: string
  keyword: string
}

/** 返回 true 表示已由服务端处理；false/undefined 则回退本地包含筛选 */
export type EmsTableServerFilterFn = (
  payload: EmsTableServerFilterPayload,
) => boolean | void

/** 表头冻结：由 useTableLayout provide，表头小窗点「冻结到此列」 */
export const EMS_TABLE_LAYOUT_FREEZE = 'emsTableLayoutFreeze'

export type EmsTableLayoutFreezeApi = {
  /** prop / 列标题 → 布局列 key；不支持则 null */
  resolveKey: (prop: string, label?: string) => string | null
  /** 冻到该主列（含左侧）；成功 true */
  freezeUpTo: (key: string) => boolean
  unfreezeAll: () => void
  hasFrozen: () => boolean
  /** 当前冻结边界是否正好是该列 */
  isFrozenBoundary: (key: string) => boolean
}
