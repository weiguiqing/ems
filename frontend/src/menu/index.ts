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
const R_WH = ['admin', 'warehouse', 'pmc']
const R_PROD = ['admin', 'pmc', 'planner', 'production', 'warehouse', 'quality', 'floor']
const R_QA = ['admin', 'quality', 'pmc', 'purchasing', 'production']
const R_IQC = ['admin', 'quality', 'warehouse', 'pmc']
const R_CLOSE = ['admin', 'pmc', 'finance']
const R_HR = ['admin', 'hr', 'pmc']

/** 与后端 is_global_admin_username 对齐：最高权限，菜单/路由不受 module_pages 白名单限制 */
const GLOBAL_ADMIN_USERNAMES = new Set(['admin', 'wgq', 'dx001', '10033'])

export function isGlobalAdminUser(user: AuthUser | null | undefined): boolean {
  if (!user) return false
  const name = String(user.username || '')
    .trim()
    .toLowerCase()
  return GLOBAL_ADMIN_USERNAMES.has(name) || user.role === 'admin'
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

  const pages = user.module_pages
  if (Array.isArray(pages) && pages.length > 0) {
    if (item.children?.length) {
      return item.children.some((c) => canAccessMenu(c, user))
    }
    if (!pages.includes(item.key)) {
      const inboundOk =
        item.key === 'stock-inbound' && pages.some((p) => p === 'stock-inbound' || p.startsWith('stock-inbound-'))
      const flowOk =
        (item.key === 'so-flow' || item.key === 'prd-order-track') &&
        pages.some(
          (p) =>
            p === 'so-flow' ||
            p === 'prd-order-track' ||
            p === 'prd-kit' ||
            p === 'prd-floor' ||
            p.startsWith('sales-order') ||
            p === 'prd-plan' ||
            p === 'eng-order-confirm' ||
            p === 'fin-order-confirm' ||
            p === 'fin-order-approve',
        )
      const battlefieldOk =
        item.key === 'prd-battlefield' &&
        pages.some(
          (p) =>
            p === 'prd-battlefield' ||
            p === 'prd-floor' ||
            p === 'prd-process' ||
            p === 'production-daily',
        )
      const repairOk =
        (item.key === 'prd-repair-smt' ||
          item.key === 'prd-repair-dip' ||
          item.key === 'prd-repair-assy') &&
        pages.some(
          (p) =>
            p === item.key ||
            p === 'prd-repair' ||
            p === 'prd-battlefield' ||
            p === 'prd-floor' ||
            p === 'prd-process' ||
            p === 'production-daily',
        )
      const bindsOk =
        item.key === 'prd-binds' &&
        pages.some(
          (p) =>
            p === 'prd-binds' ||
            p === 'prd-battlefield' ||
            p === 'prd-floor' ||
            p === 'prd-process' ||
            p === 'prd-repair' ||
            p === 'prd-repair-smt' ||
            p === 'prd-repair-dip' ||
            p === 'production-daily',
        )
      const finOk =
        (item.key === 'fin-order-confirm' || item.key === 'fin-order-approve') &&
        pages.some((p) => p === 'fin-order-confirm' || p === 'fin-order-approve' || p === 'ship-so-recon')
      const hrOk =
        (item.key === 'flow-hr' || item.key === 'hr-staff' || item.key === 'hr-attendance') &&
        (['admin', 'hr', 'pmc'].includes(user.role) || pages.includes('hr-staff') || pages.includes('hr-attendance'))
      if (!inboundOk && !flowOk && !battlefieldOk && !repairOk && !bindsOk && !finOk && !hrOk) return false
    }
    if (hasUsers && !hasRoles && !inUsers) return false
    return true
  }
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
 * 侧栏主序：业务→PMC→财务→工程→采购→仓库→生产→出货→品质→人事→系统。
 * 「订单进度」挂在 PMC；叶子 key/path 尽量沿用，避免旧账号 module_pages 失效。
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
      { key: 'prd-order-track', title: '订单进度', path: '/orders', group: '进度', roles: R_PROD },
      { key: 'prd-plan', title: '生产计划', path: '/planning/production-plan', group: '计划', roles: R_PLAN },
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
      { key: 'stock-inbound', title: '物料入库', path: '/warehouse/material-inbounds', group: '单据', roles: R_WH },
      {
        key: 'prd-pick',
        title: '发料计划',
        path: '/warehouse/material',
        group: '单据',
        roles: [...new Set([...R_WH, ...R_PLAN])],
      },
      { key: 'stock-customer-supply', title: '订单物料核实', path: '/warehouse/customer-supply', group: '单据', roles: R_WH, menuHidden: true },
      { key: 'info-goods', title: '货品库存', path: '/master/goods', group: '库存', roles: R_WH },
      { key: 'stock-lineside', title: '线边仓', path: '/warehouse/line-side', group: '库存', roles: [...new Set([...R_WH, ...R_PROD])] },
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
      { key: 'prd-process', title: '生产制令单', path: '/production/orders', group: '工单', roles: R_PROD },
      { key: 'prd-battlefield', title: '生产统筹', path: '/production/battlefield', group: '现场', roles: R_PROD },
      { key: 'prd-repair-smt', title: 'SMT维修', path: '/production/repairs/smt', group: '维修', roles: R_PROD },
      { key: 'prd-repair-dip', title: 'DIP维修', path: '/production/repairs/dip', group: '维修', roles: R_PROD },
      { key: 'prd-repair-assy', title: '整机维修', path: '/production/repairs/assy', group: '维修', roles: R_PROD },
      { key: 'prd-binds', title: '绑料明细', path: '/production/binds', group: '绑料', roles: R_PROD },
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
        title: 'PCBA入库',
        path: '/production/fg-receipt?category=board',
        group: '入库',
        roles: R_WH,
      },
      {
        key: 'prd-in-finished',
        title: '成品入库',
        path: '/production/fg-receipt?category=finished',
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
      { key: 'qc-repair', title: '维修管理', path: '/quality/repairs', group: '维修', roles: R_QA },
      { key: 'qc-process-qc', title: '制程QC', path: '/quality/process-qc', group: '月报', roles: R_QA },
      { key: 'qc-events', title: '异常与巡检', path: '/quality/events', group: '月报', roles: R_QA },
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
  'warehouse-tooling': '工装登记',
  'eng-docs': '工程资料',
  'eng-control': '替代料管制',
  'eng-barcode-print': '条码打印登记',
  'eng-sub': '替代料',
  'eng-process': '工序对照',
  'plan-home': '计划首页',
  'plan-mc-kitting': 'MC齐套运算',
  'plan-pmc-schedule': 'PMC排产',
  'qc-aoi-repair': 'AOI维修改判',
  'qc-process-defects': '制程不良看板',
  'qc-complaints': '客诉看板',
  'qc-barcode-trace': '条码追溯',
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
