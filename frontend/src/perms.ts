import type { AuthUser } from '@/types/auth'

/** MRS 界面动作，名称固定；ops=列表「操作」列 */
export const MRS_ACTIONS = [
  { key: 'view', title: '查看' },
  { key: 'add', title: '新增' },
  { key: 'edit', title: '修改' },
  { key: 'delete', title: '删除' },
  { key: 'audit', title: '审核' },
  { key: 'unaudit', title: '反审核' },
  { key: 'export', title: '导出' },
  { key: 'ops', title: '操作列' },
] as const

export type MrsAction = (typeof MRS_ACTIONS)[number]['key']

import { isGlobalAdminUser } from '@/menu'

export function canAction(user: AuthUser | null | undefined, page: string, action: MrsAction = 'view'): boolean {
  if (!user) return false
  if (isGlobalAdminUser(user)) return true
  const matrix = user.module_actions
  const have = matrix?.[page]
  if (Array.isArray(have) && have.length) {
    return have.includes(action)
  }
  const pages = user.module_pages
  if (Array.isArray(pages) && pages.length > 0) {
    if (!pages.includes(page)) return false
    if (!matrix || !Object.keys(matrix).length) return true
    return action === 'view'
  }
  return false
}

export function formatActions(acts?: string[]): string {
  if (!acts?.length) return '不可查看'
  const titles = MRS_ACTIONS.filter((a) => acts.includes(a.key)).map((a) => a.title)
  if (titles.length === 1 && titles[0] === '查看') return '只可查看'
  return titles.join('/')
}
