import type { Component } from 'vue'
import type { AuthUser } from '@/types/auth'

export interface MenuItem {
  key: string
  title: string
  icon?: Component | string
  path?: string
  classicPage?: string
  roles?: string[]
  usernames?: string[]
  children?: MenuItem[]
  comingSoon?: boolean
  menuHidden?: boolean
  phase?: string
  group?: string
}

const R_SYS = ['admin']
const R_SALES = ['admin', 'sales', 'pmc']
const R_ENG = ['admin', 'pmc', 'planner', 'engineering', 'eng_importer', 'eng_auditor']
const R_PLAN = ['admin', 'pmc', 'planner', 'purchasing']
const R_PUR = ['admin', 'purchasing', 'pmc']
/** 与后端 outsource OS_ROLES 对齐 */
const R_OS = ['admin', 'purchasing', 'pmc', 'planner', 'production', 'warehouse', 'quality']
const R_WH = ['admin', 'warehouse', 'pmc']
const R_PROD = ['admin', 'pmc', 'planner', 'production', 'warehouse', 'quality', 'floor']
const R_QA = ['admin', 'quality', 'pmc', 'purchasing', 'production']
const R_IQC = ['admin', 'quality', 'warehouse', 'pmc']
const R_CLOSE = ['admin', 'pmc', 'finance']
const R_HR = ['admin', 'hr', 'pmc']

/** 与后端 is_global_admin_username 对齐：最高权限，菜单/路由不受 module_pages 白名单限制 */
const GLOBAL_ADMIN_USERNAMES = new Set(['admin', 'wgq', 'dx001', '10033'])

/** 财务敏感菜单：须财务角色 + 页面（与后端双闸一致） */
const FIN_MENU_KEYS = new Set(['fin-order-confirm', 'fin-order-approve', 'ship-so-recon'])
const FIN_ROLES = new Set(['admin', 'finance', 'pmc'])
/** 工程订单核对：须工程核对角色 + 页面 */
const ENG_CONFIRM_MENU_KEYS = new Set(['eng-order-confirm'])
const ENG_CONFIRM_ROLES = new Set([
  'admin',
  'pmc',
  'planner',
  'engineering',
  'eng_importer',
  'eng_auditor',
])

export function isGlobalAdminUser(user: AuthUser | null | undefined): boolean {
  if (!user) return false
  const name = String(user.username || '')
    .trim()
    .toLowerCase()
  return GLOBAL_ADMIN_USERNAMES.has(name) || user.role === 'admin'
}

/** 无 module_pages 白名单时的敏感页角色闸（有白名单时以勾选为准） */
function passesSensitiveRoleGate(itemKey: string, role: string): boolean {
  if (FIN_MENU_KEYS.has(itemKey) && !FIN_ROLES.has(role)) return false
  if (ENG_CONFIRM_MENU_KEYS.has(itemKey) && !ENG_CONFIRM_ROLES.has(role)) return false
  return true
}

export function canAccessMenu(item: MenuItem, user: AuthUser | null): boolean {
  if (!user) return false
  const name = String(user.username || '')
    .trim()
    .toLowerCase()
  const hasUsers = !!(item.usernames && item.usernames.length)
  const inUsers = hasUsers && item.usernames!.map((u) => u.toLowerCase()).includes(name)
  const hasRoles = !!(item.roles && item.roles.length)

  // 最高权限账号：不走白名单过滤（避免 OrgRole 冻结矩阵漏新菜单）
  if (isGlobalAdminUser(user)) {
    if (hasUsers && !hasRoles && !inUsers) return false
    return true
  }

  // 有 module_pages（含空数组）：与角色勾选 1:1——勾了必显，没勾不显（不做互通扩权）
  const pages = user.module_pages
  if (Array.isArray(pages)) {
    if (item.children?.length) {
      return item.children.some((c) => canAccessMenu(c, user))
    }
    if (!pages.includes(item.key)) return false
    if (hasUsers && !hasRoles && !inUsers) return false
    return true
  }

  // 无白名单时的遗留回退（按角色/账号）
  if (item.children?.length) {
    return item.children.some((c) => canAccessMenu(c, user))
  }
  if (!passesSensitiveRoleGate(item.key, user.role || '')) return false
  if (inUsers) return true
  if (hasRoles) return item.roles!.includes(user.role)
  if (hasUsers) return false
  return true
}

export function filterMenu(items: MenuItem[], user: AuthUser | null): MenuItem[] {
  return items
    .map((item) => {
      if (item.comingSoon || item.menuHidden) return null
      if (item.children?.length) {
        const children = filterMenu(item.children, user)
        if (!children.length) return null
        return { ...item, children }
      }
      return canAccessMenu(item, user) ? item : null
    })
    .filter(Boolean) as MenuItem[]
}

/**
 * 侧栏主序：业务→PMC→财务→工程→采购→委外→仓库→生产→出货→品质→人事→系统。
 * 「订单进度」挂在生产；PMC 待排池与指挥台分入口；叶子 key/path 尽量沿用。
 */
export const menuTree: MenuItem[] = [
  {
    key: 'flow-biz',
    title: '业务',
    icon: 'sales',
    roles: R_SALES,
    children: [
      { key: 'info-customer', title: '客户档案', path: '/master/customers', group: '档案', roles: R_SALES },
      { key: 'sales-order-board', title: 'PCBA订单', path: '/sales/orders/board', group: '订单', roles: R_SALES },
      { key: 'sales-order-finished', title: '成品订单', path: '/sales/orders/finished', group: '订单', roles: R_SALES },
      { key: 'sales-order-repair', title: '返修订单', path: '/sales/orders/repair', group: '订单', roles: R_SALES },
      { key: 'sales-order-self', title: '自购料订单', path: '/sales/orders/self-purchase', group: '订单', roles: R_SALES },
    ],
  },
  {
    key: 'flow-pmc',
    title: 'PMC',
    icon: 'pmc',
    roles: [...new Set([...R_PLAN, ...R_WH, ...R_PROD])],
    children: [
      { key: 'plan-pmc-pool', title: '待排池', path: '/planning/pmc-pool', group: '计划', roles: R_PLAN },
      { key: 'plan-pmc-schedule', title: '生产指挥台', path: '/planning/pmc-schedule', group: '计划', roles: R_PLAN },
      {
        key: 'plan-pmc-today',
        title: '今日生产',
        path: '/planning/pmc-today',
        group: '计划',
        roles: R_PLAN,
      },
      {
        key: 'plan-pmc-clearance',
        title: '订单清尾',
        path: '/planning/pmc-clearance',
        group: '计划',
        roles: R_PLAN,
      },
      {
        key: 'plan-ship-plan',
        title: '发货计划',
        path: '/planning/ship-plan',
        group: '计划',
        roles: [...new Set([...R_PLAN, ...R_WH])],
      },
      {
        key: 'plan-mc-workbench',
        title: 'MC工作台',
        path: '/planning/mc-workbench',
        group: '计划',
        roles: [...new Set([...R_PLAN, ...R_WH])],
      },
      // 预生产计划已下线；排产计划已并入生产指挥台；prd-plan 权限仍保留作 API/兼容
    ],
  },
  {
    key: 'flow-close',
    title: '财务',
    icon: 'docs',
    roles: R_CLOSE,
    children: [
      {
        key: 'fin-order-confirm',
        title: '订单确认',
        path: '/finance/order-confirm',
        group: '财务',
        roles: R_CLOSE,
      },
      {
        key: 'ship-so-recon',
        title: '核算对账',
        path: '/finance/so-recon',
        group: '财务',
        roles: R_CLOSE,
      },
    ],
  },
  {
    key: 'flow-eng',
    title: '工程',
    icon: 'engineering',
    roles: R_ENG,
    children: [
      {
        key: 'eng-order-confirm',
        title: '订单核对',
        path: '/engineering/order-confirm',
        group: '核对',
        roles: R_ENG,
      },
      {
        key: 'info-bom-import',
        title: 'BOM导入',
        path: '/engineering/docs',
        group: 'BOM',
        roles: [...new Set([...R_ENG, 'admin', 'sales', 'pmc', 'purchasing', 'warehouse', 'production', 'quality'])],
      },
      {
        key: 'info-bom',
        title: 'BOM清单',
        path: '/master/boms',
        group: 'BOM',
        roles: [...new Set([...R_ENG, 'admin', 'sales', 'pmc', 'purchasing', 'warehouse', 'production', 'quality'])],
      },
      {
        key: 'eng-placement-import',
        title: '坐标导入',
        path: '/engineering/placement-import',
        group: '坐标',
        roles: R_ENG,
      },
      {
        key: 'eng-placement',
        title: '坐标清单',
        path: '/engineering/placements',
        group: '坐标',
        roles: R_ENG,
      },
      {
        key: 'eng-gerber-import',
        title: 'Gerber导入',
        path: '/engineering/gerber-import',
        group: 'Gerber',
        roles: R_ENG,
      },
      {
        key: 'eng-gerber',
        title: 'Gerber清单',
        path: '/engineering/gerbers',
        group: 'Gerber',
        roles: R_ENG,
      },
      {
        key: 'eng-material-control',
        title: '替代料管制',
        path: '/engineering/material-controls',
        group: '工程',
        roles: R_ENG,
      },
      {
        key: 'eng-process-flow',
        title: '机型工艺流程图',
        path: '/engineering/process-flows',
        group: '工程',
        roles: R_ENG,
      },
      {
        key: 'eng-std-hours',
        title: '标准工时',
        path: '/engineering/std-work-hours',
        group: '工程',
        roles: [...new Set([...R_ENG, 'admin', 'pmc', 'planner'])],
      },
      {
        key: 'eng-work-sop',
        title: '作业指导书',
        path: '/engineering/work-instructions',
        group: '工程',
        roles: R_ENG,
      },
      {
        key: 'eng-barcode-print',
        title: '条码打印登记',
        path: '/engineering/barcode-print',
        group: '工程',
        roles: [...new Set([...R_ENG, ...R_WH, 'admin', 'pmc', 'planner'])],
      },
    ],
  },
  {
    key: 'flow-pur',
    title: '采购',
    icon: 'docs',
    roles: R_PUR,
    children: [
      { key: 'prd-purchase-plan', title: '采购计划', path: '/planning/purchase-plan', group: '采购', roles: R_PUR },
      { key: 'prd-purchase-order', title: '采购单', path: '/purchase/orders', group: '采购', roles: R_PUR },
      { key: 'prd-purchase-inspect', title: '采购送检', path: '/purchase/inspect', group: '采购', roles: R_PUR },
      { key: 'prd-purchase-receipt', title: '采购收货', path: '/purchase/receipt', group: '采购', roles: R_PUR },
      { key: 'prd-purchase-return', title: '采购退货', path: '/purchase/return', group: '采购', roles: R_PUR },
    ],
  },
  {
    key: 'flow-os',
    title: '委外',
    icon: 'docs',
    roles: R_OS,
    children: [
      { key: 'plan-outsource', title: '委外计划', path: '/planning/outsource-plan', group: '计划', roles: R_OS },
      { key: 'prd-outsource-order', title: '委外单', path: '/outsource/orders', group: '执行', roles: R_OS },
      { key: 'prd-outsource-inspect', title: '委外送检', path: '/outsource/inspect', group: '执行', roles: R_OS },
      { key: 'prd-outsource-receipt', title: '委托入库', path: '/outsource/receipt', group: '执行', roles: R_OS },
      { key: 'prd-outsource-return', title: '委外退货', path: '/outsource/return', group: '执行', roles: R_OS },
    ],
  },
  {
    key: 'flow-wh',
    title: '仓库',
    icon: 'stock',
    roles: [...new Set([...R_WH, ...R_IQC])],
    children: [
      // 仓库扫码改走 PDA，电脑端菜单不再挂扫码入口（路由仍保留供 PDA/深链）
      {
        key: 'scan-resolve',
        title: '扫码认码/追溯',
        path: '/scan/resolve',
        group: '扫码',
        roles: [...new Set([...R_WH, ...R_PROD, ...R_QA])],
        menuHidden: true,
      },
      {
        key: 'scan-wh-inbound',
        title: '扫码入库',
        path: '/scan/warehouse/inbound',
        group: '扫码',
        roles: R_WH,
        menuHidden: true,
      },
      {
        key: 'scan-wh-pick',
        title: 'SMT/DIP/组装扫码发出',
        path: '/scan/warehouse/pick',
        group: '扫码',
        roles: [...new Set([...R_WH, ...R_PROD])],
        menuHidden: true,
      },
      {
        key: 'scan-wh-issue',
        title: '发料/退仓扫码',
        path: '/scan/warehouse/issue',
        group: '扫码',
        roles: R_WH,
        menuHidden: true,
      },
      {
        key: 'stock-material-progress',
        title: '物料进度',
        path: '/warehouse/material-progress',
        group: '进度',
        roles: [...new Set([...R_WH, ...R_PLAN])],
      },
      {
        key: 'stock-inbound',
        title: '物料入库',
        path: '/warehouse/material-inbounds',
        group: '单据',
        roles: R_WH,
      },
      {
        key: 'prd-pick',
        title: '发料计划',
        path: '/warehouse/material',
        group: '单据',
        roles: [...new Set([...R_WH, ...R_PLAN])],
      },
      { key: 'stock-customer-supply', title: '订单物料核实', path: '/warehouse/customer-supply', group: '单据', roles: R_WH },
      { key: 'info-goods', title: '货品库存', path: '/master/goods', group: '库存', roles: R_WH },
      { key: 'stock-lineside', title: '线边仓', path: '/warehouse/line-side', group: '库存', roles: [...new Set([...R_WH, ...R_PROD])] },
      { key: 'stock-fg-self', title: '整机成品仓', path: '/warehouse/fg/self-purchase', group: '库存', roles: R_WH },
      { key: 'stock-stocktake', title: '库存盘点', path: '/warehouse/stocktake', group: '库存', roles: R_WH },
      // 仓主数据已内置，日常不改；菜单隐藏（路由仍保留）
      { key: 'stock-wh', title: '仓库档案', path: '/master/warehouses', group: '库存', roles: R_WH, menuHidden: true },
    ],
  },
  {
    key: 'flow-prod',
    title: '生产',
    icon: 'produce',
    roles: R_PROD,
    children: [
      { key: 'prd-order-track', title: '订单进度', path: '/orders', group: '进度', roles: R_PROD },
      { key: 'prd-process', title: '生产制令单', path: '/production/orders', group: '工单', roles: R_PROD },
      { key: 'prd-tasks', title: '生产任务', path: '/production/tasks', group: '工单', roles: R_PROD },
      // 工序扫码不再做独立模块：仅订单进度/维修带 station+单号进入 /production/stations
      { key: 'prd-repair-smt', title: 'SMT维修', path: '/production/repairs/smt', group: '维修', roles: R_PROD },
      { key: 'prd-repair-dip', title: 'DIP维修', path: '/production/repairs/dip', group: '维修', roles: R_PROD },
      {
        key: 'prd-repair-test',
        title: '单板功能维修',
        path: '/production/repairs/test',
        group: '维修',
        roles: R_PROD,
      },
      { key: 'prd-repair-assy', title: '整机维修', path: '/production/repairs/assy', group: '维修', roles: R_PROD },
      { key: 'prd-shop-supp', title: '车间申补', path: '/production/shop-supplements', group: '维修', roles: R_PROD },
      { key: 'prd-binds', title: '绑料明细', path: '/production/binds', group: '绑料', roles: R_PROD },
    ],
  },
  {
    key: 'flow-shop-board',
    title: '车间看板',
    icon: 'board',
    roles: R_PROD,
    children: [
      { key: 'prd-smt-board', title: 'SMT车间看板', path: '/shop-board/smt', group: 'SMT', roles: R_PROD },
    ],
  },
  {
    key: 'flow-ship',
    title: '出货',
    icon: 'track',
    roles: R_WH,
    children: [
      {
        key: 'prd-in-board',
        title: 'PCBA半成品仓',
        path: '/warehouse/finished-goods?category=board',
        group: '入库',
        roles: R_WH,
      },
      {
        key: 'prd-in-finished',
        title: '整机成品仓',
        path: '/warehouse/finished-goods?category=finished',
        group: '入库',
        roles: R_WH,
      },
      {
        key: 'ship-packing-scan',
        title: 'PCBA包装',
        path: '/shipping/packing-scan',
        group: '入库',
        roles: R_WH,
      },
      {
        key: 'ship-finished-packing',
        title: '整机包装',
        path: '/shipping/finished-packing',
        group: '入库',
        roles: R_WH,
      },
      { key: 'ship-issue', title: '销售出库', path: '/shipping/issues', group: '出库发货', roles: R_WH },
      { key: 'ship-delivery', title: '发货单', path: '/shipping/deliveries', group: '出库发货', roles: R_WH },
      {
        key: 'warehouse-pack-boxes',
        title: '批次记录',
        path: '/warehouse/pack-boxes',
        group: '出库发货',
        roles: R_WH,
      },
    ],
  },
  {
    key: 'flow-qa',
    title: '品质',
    icon: 'quality',
    roles: R_QA,
    children: [
      { key: 'qc-dashboard', title: '品质看板', path: '/quality/dashboard', group: '中心', roles: R_QA },
      { key: 'qc-monthly-sync', title: '月报同步', path: '/quality/sync', group: '中心', roles: R_QA },
      { key: 'qc-lot-inspect', title: 'IPQC批检', path: '/quality/lot-inspect', group: '月报', roles: R_QA },
      { key: 'qc-barcode-trace', title: '板码追溯', path: '/quality/barcode-trace', group: '追溯', roles: R_QA },
      { key: 'qc-repair', title: '维修管理', path: '/quality/repairs', group: '维修', roles: R_QA },
      { key: 'qc-type5', title: '制程异常', path: '/quality/sync/type/5', group: '月报', roles: R_QA },
      { key: 'qc-type9', title: 'IPQC巡检', path: '/quality/sync/type/9', group: '月报', roles: R_QA },
    ],
  },
  {
    key: 'flow-hr',
    title: '人事',
    icon: 'hr',
    roles: R_HR,
    children: [
      { key: 'hr-staff', title: '在职人员', path: '/hr/staff', group: '档案', roles: R_HR },
      { key: 'hr-attendance', title: '考勤请假', path: '/hr/attendance', group: '考勤', roles: R_HR },
    ],
  },
  {
    key: 'flow-sys',
    title: '系统',
    icon: 'settings',
    roles: R_SYS,
    children: [
      { key: 'org-roles', title: '角色管理', path: '/org/roles', group: '系统', roles: R_SYS },
    ],
  },
]

export function findMenuByPath(path: string, items: MenuItem[] = menuTree): MenuItem | null {
  const raw = path || ''
  const bare = raw.split('?')[0]
  for (const item of items) {
    const ip = item.path || ''
    if (ip && (ip === raw || ip === bare || ip.split('?')[0] === bare)) return item
    if (item.children) {
      const found = findMenuByPath(path, item.children)
      if (found) return found
    }
  }
  return null
}

export function findTopByPath(path: string): MenuItem | null {
  for (const top of menuTree) {
    if (top.path && (top.path === path || top.path.split('?')[0] === path.split('?')[0])) return top
    if (top.children?.some((c) => findMenuByPath(path, [c]))) return top
  }
  return null
}

export function collectMenuPaths(items: MenuItem[] = menuTree): string[] {
  const out: string[] = []
  const walk = (list: MenuItem[]) => {
    for (const it of list) {
      if (it.path) out.push(it.path)
      if (it.children) walk(it.children)
    }
  }
  walk(items)
  return out
}

/** 旧子页编码的中文名（角色里可能仍存这些 key） */
const EXTRA_PAGE_TITLES: Record<string, string> = {
  dashboard: '首页看板',
  quotation: '订单报价',
  'orders-list': '订单列表',
  'laser-register': '镭雕登记',
  'production-daily': '生产日报',
  'warehouse-materials': '物料明细',
  'warehouse-finished': '成品库存',
  'warehouse-pack-boxes': '批次记录',
  'ship-packing-scan': 'PCBA包装',
  'ship-finished-packing': '整机包装',
  'warehouse-tooling': '工装登记',
  'eng-docs': '工程资料',
  'eng-order-confirm': '订单核对',
  'eng-control': '替代料管制',
  'eng-barcode-print': '条码打印登记',
  'eng-sub': '替代料',
  'eng-process': '工序对照',
  'eng-process-flow': '机型工艺流程图',
  'eng-std-hours': '标准工时',
  'eng-work-sop': '作业指导书',
  'plan-home': '计划首页',
  'plan-mc-kitting': 'MC齐套运算',
  'plan-pmc-pool': '待排池',
  'plan-pmc-schedule': '生产指挥台',
  'plan-pmc-today': '今日生产',
  'plan-pmc-clearance': '订单清尾',
  'plan-ship-plan': '发货计划',
  'plan-mc-workbench': 'MC工作台',
  'stock-material-progress': '物料进度',
  'prd-purchase-inspect': '采购送检',
  'prd-purchase-receipt': '采购收货',
  'prd-purchase-return': '采购退货',
  'plan-outsource': '委外计划',
  'prd-outsource-order': '委外单',
  'prd-outsource-inspect': '委外送检',
  'prd-outsource-receipt': '委托入库',
  'prd-outsource-return': '委外退货',
  'prd-floor': '工序扫码',
  'qc-aoi-repair': 'AOI维修改判',
  'qc-process-defects': '制程不良看板',
  'qc-complaints': '客诉看板',
  'qc-barcode-trace': '板码追溯',
  'qc-dip-first-article': 'DIP首件',
  'qc-smt-ipqc': 'SMT巡检',
  pda: 'PDA扫码',
  'settings-sync': '同步状态',
}

export function collectMenuPageOptions(): { key: string; title: string; group: string }[] {
  const list: { key: string; title: string; group: string }[] = []
  for (const top of menuTree) {
    const group = top.title
    if (top.path && top.key && !top.menuHidden) {
      list.push({ key: top.key, title: top.title, group })
    }
    for (const child of top.children || []) {
      if (child.menuHidden || !child.key || !child.path) continue
      list.push({ key: child.key, title: child.title, group })
    }
  }
  return list
}

export function pageKeyTitle(key: string): string {
  const k = (key || '').trim()
  if (!k) return ''
  const hit = collectMenuPageOptions().find((p) => p.key === k)
  if (hit) return `${hit.group} / ${hit.title}`
  return EXTRA_PAGE_TITLES[k] || k
}

export function collectMenuKeys(items: MenuItem[] = menuTree): string[] {
  const out: string[] = []
  const walk = (list: MenuItem[]) => {
    for (const it of list) {
      out.push(it.key)
      if (it.children) walk(it.children)
    }
  }
  walk(items)
  return out
}

export function menuBreadcrumb(path: string): MenuItem[] {
  const walk = (items: MenuItem[], acc: MenuItem[]): MenuItem[] | null => {
    for (const it of items) {
      const next = [...acc, it]
      const ip = it.path || ''
      const bare = path.split('?')[0]
      if (ip && (ip === path || ip === bare || ip.split('?')[0] === bare)) return next
      if (it.children) {
        const hit = walk(it.children, next)
        if (hit) return hit
      }
    }
    return null
  }
  return walk(menuTree, []) || []
}

/** 路由守卫：按菜单权限判断 path 是否可进 */
export function canAccessPath(path: string, user: AuthUser | null): boolean {
  if (!user) return false
  if (user.role === 'admin') return true
  const bare = (path || '').split('?')[0]
  if (!bare || bare === '/' || bare === '/home' || bare === '/dashboard') return true
  if (bare.startsWith('/settings/change-password')) return true
  const item = findMenuByPath(path)
  if (!item) {
    // 未挂菜单的业务子页：放行（由页面自身鉴权），避免误拦
    return true
  }
  return canAccessMenu(item, user)
}
