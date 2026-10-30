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
