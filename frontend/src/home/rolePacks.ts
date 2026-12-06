/** 首页角色包：壳相同，KPI/快捷入口按角色 + module_pages 裁剪 */

export type HomePackId =
  | 'admin'
  | 'pmc'
  | 'floor'
  | 'warehouse'
  | 'quality'
  | 'engineering'
  | 'finance'
  | 'sales'
  | 'hr'
  | 'default'

export type HomeKpiDef = {
  key: string
  label: string
  pageKey: string
  path: string
  /** 数据源类型，由 HomeView 拉取 */
  source:
    | 'pmc_pool'
    | 'repair_open_loop'
    | 'repair_open'
    | 'repair_repairing'
    | 'repair_wait_qa'
    | 'repair_wait_retest'
    | 'mc_active'
    | 'mc_overdue'
    | 'todo_critical'
    | 'todo_warning'
    | 'eng_pending'
}

export type HomeShortcut = {
  pageKey: string
  title: string
  path: string
  hint?: string
}

export type HomePack = {
  id: HomePackId
  title: string
  blurb: string
  kpis: HomeKpiDef[]
  shortcuts: HomeShortcut[]
}

const PACKS: Record<HomePackId, HomePack> = {
  admin: {
    id: 'admin',
    title: '总览工作台',
    blurb: '全厂堵点与待办一览',
    kpis: [
      { key: 'pmc_pool', label: '待排池', pageKey: 'plan-pmc-pool', path: '/planning/pmc-pool', source: 'pmc_pool' },
      {
        key: 'repair_loop',
        label: '维修未闭环',
        pageKey: 'qc-repair',
        path: '/quality/repairs',
        source: 'repair_open_loop',
      },
      {
        key: 'mc_active',
        label: '缺料跟进中',
        pageKey: 'plan-mc-workbench',
        path: '/planning/mc-workbench',
        source: 'mc_active',
      },
      {
        key: 'todo_crit',
        label: '紧急待办',
        pageKey: 'prd-order-track',
        path: '/orders',
        source: 'todo_critical',
      },
      {
        key: 'todo_warn',
        label: '关注待办',
        pageKey: 'prd-order-track',
        path: '/orders',
        source: 'todo_warning',
      },
      {
        key: 'eng_pending',
        label: '工程待办',
        pageKey: 'eng-order-confirm',
        path: '/engineering/order-confirm',
        source: 'eng_pending',
      },
    ],
    shortcuts: [
      { pageKey: 'plan-pmc-schedule', title: '生产指挥台', path: '/planning/pmc-schedule', hint: '排产' },
      { pageKey: 'plan-pmc-pool', title: '待排池', path: '/planning/pmc-pool', hint: 'PMC' },
      { pageKey: 'plan-pmc-today', title: '今日生产', path: '/planning/pmc-today', hint: '现场' },
      { pageKey: 'qc-repair', title: '维修管理', path: '/quality/repairs', hint: '品质' },
      { pageKey: 'prd-order-track', title: '订单进度', path: '/orders', hint: '主链' },
      { pageKey: 'stock-inbound', title: '物料入库', path: '/warehouse/material-inbounds', hint: '仓库' },
      { pageKey: 'eng-order-confirm', title: '订单核对', path: '/engineering/order-confirm', hint: '工程' },
      { pageKey: 'fin-order-confirm', title: '财务确认', path: '/finance/order-confirm', hint: '财务' },
    ],
  },
  pmc: {
    id: 'pmc',
    title: 'PMC 工作台',
    blurb: '待排 · 齐套 · 清尾 · 今日生产',
    kpis: [
      { key: 'pmc_pool', label: '待排池', pageKey: 'plan-pmc-pool', path: '/planning/pmc-pool', source: 'pmc_pool' },
      {
        key: 'mc_active',
        label: '缺料跟进',
        pageKey: 'plan-mc-workbench',
        path: '/planning/mc-workbench',
        source: 'mc_active',
      },
      {
        key: 'mc_overdue',
        label: '缺料逾期',
        pageKey: 'plan-mc-workbench',
        path: '/planning/mc-workbench',
        source: 'mc_overdue',
      },
      {
        key: 'repair_loop',
        label: '维修未闭环',
        pageKey: 'qc-repair',
        path: '/quality/repairs',
        source: 'repair_open_loop',
      },
      {
        key: 'todo_crit',
        label: '紧急待办',
        pageKey: 'prd-order-track',
        path: '/orders',
        source: 'todo_critical',
      },
    ],
    shortcuts: [
      { pageKey: 'plan-pmc-schedule', title: '生产指挥台', path: '/planning/pmc-schedule' },
      { pageKey: 'plan-pmc-pool', title: '待排池', path: '/planning/pmc-pool' },
      { pageKey: 'plan-pmc-today', title: '今日生产', path: '/planning/pmc-today' },
      { pageKey: 'plan-mc-workbench', title: 'MC工作台', path: '/planning/mc-workbench' },
      { pageKey: 'plan-pmc-clearance', title: '订单清尾', path: '/planning/pmc-clearance' },
      { pageKey: 'plan-ship-plan', title: '发货计划', path: '/planning/ship-plan' },
      { pageKey: 'prd-order-track', title: '订单进度', path: '/orders' },
    ],
  },
  floor: {
    id: 'floor',
    title: '现场工作台',
    blurb: '本班维修闭环与过站',
    kpis: [
      { key: 'r_open', label: '待修', pageKey: 'qc-repair', path: '/quality/repairs', source: 'repair_open' },
      {
        key: 'r_ing',
        label: '维修中',
        pageKey: 'qc-repair',
        path: '/quality/repairs',
        source: 'repair_repairing',
      },
      {
        key: 'r_qa',
        label: '待QA',
        pageKey: 'qc-repair',
        path: '/quality/repairs',
        source: 'repair_wait_qa',
      },
      {
        key: 'r_retest',
        label: '待复测',
        pageKey: 'qc-repair',
        path: '/quality/repairs',
        source: 'repair_wait_retest',
      },
      {
        key: 'todo_warn',
        label: '关注待办',
        pageKey: 'prd-floor',
        path: '/production/stations',
        source: 'todo_warning',
      },
    ],
    shortcuts: [
      { pageKey: 'prd-floor', title: '工序扫码', path: '/production/stations', hint: '过站' },
      { pageKey: 'qc-repair', title: '维修管理', path: '/quality/repairs', hint: '闭环' },
      { pageKey: 'prd-smt-board', title: 'SMT看板', path: '/shop-board/smt' },
      { pageKey: 'stock-lineside', title: '线边仓', path: '/warehouse/line-side' },
      { pageKey: 'prd-shop-supp', title: '车间申补', path: '/production/shop-supplements' },
      { pageKey: 'prd-order-track', title: '订单进度', path: '/orders' },
    ],
  },
  warehouse: {
    id: 'warehouse',
    title: '仓库工作台',
    blurb: '收发 · 缺料 · 线边',
    kpis: [
      {
        key: 'mc_active',
        label: '缺料跟进',
        pageKey: 'plan-mc-workbench',
        path: '/planning/mc-workbench',
        source: 'mc_active',
      },
      {
        key: 'todo_crit',
        label: '紧急待办',
        pageKey: 'stock-inbound',
        path: '/warehouse/material-inbounds',
        source: 'todo_critical',
      },
      {
        key: 'todo_warn',
        label: '关注待办',
        pageKey: 'prd-pick',
        path: '/warehouse/material',
        source: 'todo_warning',
      },
    ],
    shortcuts: [
      { pageKey: 'stock-inbound', title: '物料入库', path: '/warehouse/material-inbounds' },
      { pageKey: 'prd-pick', title: '发料计划', path: '/warehouse/material' },
      { pageKey: 'stock-lineside', title: '线边仓', path: '/warehouse/line-side' },
      { pageKey: 'stock-material-progress', title: '物料进度', path: '/warehouse/material-progress' },
      { pageKey: 'info-goods', title: '货品库存', path: '/master/goods' },
      { pageKey: 'ship-issue', title: '销售出库', path: '/shipping/issues' },
    ],
  },
  quality: {
    id: 'quality',
    title: '品质工作台',
    blurb: '维修闭环与品质看板',
    kpis: [
      {
        key: 'repair_loop',
        label: '未闭环',
        pageKey: 'qc-repair',
        path: '/quality/repairs',
        source: 'repair_open_loop',
      },
      { key: 'r_open', label: '待修', pageKey: 'qc-repair', path: '/quality/repairs', source: 'repair_open' },
      {
        key: 'r_qa',
        label: '待QA',
        pageKey: 'qc-repair',
        path: '/quality/repairs',
        source: 'repair_wait_qa',
      },
      {
        key: 'r_retest',
        label: '待复测',
        pageKey: 'qc-repair',
        path: '/quality/repairs',
        source: 'repair_wait_retest',
      },
    ],
    shortcuts: [
      { pageKey: 'qc-repair', title: '维修管理', path: '/quality/repairs' },
      { pageKey: 'qc-dashboard', title: '品质看板', path: '/quality/dashboard' },
      { pageKey: 'qc-monthly-sync', title: '月报同步', path: '/quality/sync' },
      { pageKey: 'qc-aoi-repair', title: 'AOI改判', path: '/quality/aoi-pre-oven' },
      { pageKey: 'prd-order-track', title: '订单进度', path: '/orders' },
    ],
  },
  engineering: {
    id: 'engineering',
    title: '工程工作台',
    blurb: '核对 · 资料 · 工艺',
    kpis: [
      {
        key: 'eng_pending',
        label: '工程待办',
        pageKey: 'eng-order-confirm',
        path: '/engineering/order-confirm',
        source: 'eng_pending',
      },
      {
        key: 'todo_warn',
        label: '关注待办',
        pageKey: 'eng-order-confirm',
        path: '/engineering/order-confirm',
        source: 'todo_warning',
      },
    ],
    shortcuts: [
      { pageKey: 'eng-order-confirm', title: '订单核对', path: '/engineering/order-confirm' },
      { pageKey: 'info-bom', title: 'BOM清单', path: '/master/boms' },
      { pageKey: 'eng-work-sop', title: '作业指导书', path: '/engineering/work-instructions' },
      { pageKey: 'eng-std-hours', title: '标准工时', path: '/engineering/std-work-hours' },
      { pageKey: 'eng-process-flow', title: '工艺流程', path: '/engineering/process-flows' },
      { pageKey: 'eng-barcode-print', title: '条码打印', path: '/engineering/barcode-print' },
    ],
  },
  finance: {
    id: 'finance',
    title: '财务工作台',
    blurb: '确认 · 对账',
    kpis: [
      {
        key: 'todo_crit',
        label: '紧急待办',
        pageKey: 'fin-order-confirm',
        path: '/finance/order-confirm',
        source: 'todo_critical',
      },
      {
        key: 'todo_warn',
        label: '关注待办',
        pageKey: 'ship-so-recon',
        path: '/finance/so-recon',
        source: 'todo_warning',
      },
    ],
    shortcuts: [
      { pageKey: 'fin-order-confirm', title: '订单确认', path: '/finance/order-confirm' },
      { pageKey: 'ship-so-recon', title: '核算对账', path: '/finance/so-recon' },
      { pageKey: 'prd-order-track', title: '订单进度', path: '/orders' },
    ],
  },
  sales: {
    id: 'sales',
    title: '业务工作台',
    blurb: '录单 · 交期 · 出货',
    kpis: [
      {
        key: 'todo_crit',
        label: '紧急待办',
        pageKey: 'sales-order-board',
        path: '/sales/orders/board',
        source: 'todo_critical',
      },
      {
        key: 'todo_warn',
        label: '关注待办',
        pageKey: 'prd-order-track',
        path: '/orders',
        source: 'todo_warning',
      },
    ],
    shortcuts: [
      { pageKey: 'sales-order-board', title: 'PCBA订单', path: '/sales/orders/board' },
      { pageKey: 'sales-order-finished', title: '成品订单', path: '/sales/orders/finished' },
      { pageKey: 'info-customer', title: '客户档案', path: '/master/customers' },
      { pageKey: 'prd-order-track', title: '订单进度', path: '/orders' },
      { pageKey: 'ship-delivery', title: '发货单', path: '/shipping/deliveries' },
    ],
  },
  hr: {
    id: 'hr',
    title: '人事工作台',
    blurb: '档案 · 请假',
    kpis: [
      {
        key: 'todo_warn',
        label: '关注待办',
        pageKey: 'hr-attendance',
        path: '/hr/attendance',
        source: 'todo_warning',
      },
    ],
    shortcuts: [
      { pageKey: 'hr-staff', title: '员工档案', path: '/hr/staff' },
      { pageKey: 'hr-attendance', title: '请假登记', path: '/hr/attendance' },
    ],
  },
  default: {
    id: 'default',
    title: '我的工作台',
    blurb: '按权限显示待办与入口',
    kpis: [
      {
        key: 'todo_crit',
        label: '紧急待办',
        pageKey: 'prd-order-track',
        path: '/orders',
        source: 'todo_critical',
      },
      {
        key: 'todo_warn',
        label: '关注待办',
        pageKey: 'prd-order-track',
        path: '/orders',
        source: 'todo_warning',
      },
    ],
    shortcuts: [
      { pageKey: 'prd-order-track', title: '订单进度', path: '/orders' },
      { pageKey: 'plan-pmc-today', title: '今日生产', path: '/planning/pmc-today' },
      { pageKey: 'qc-repair', title: '维修管理', path: '/quality/repairs' },
      { pageKey: 'prd-floor', title: '工序扫码', path: '/production/stations' },
    ],
  },
}

const ROLE_TO_PACK: Record<string, HomePackId> = {
  admin: 'admin',
  pmc: 'pmc',
  planner: 'pmc',
  smtlineleader: 'floor',
  floor: 'floor',
  production: 'floor',
  productionmanager: 'floor',
  productionmaintenance: 'floor',
  warehouse: 'warehouse',
  quality: 'quality',
  engineering: 'engineering',
  eng_importer: 'engineering',
  eng_auditor: 'engineering',
  finance: 'finance',
  sales: 'sales',
  hr: 'hr',
  packing: 'warehouse',
  purchasing: 'pmc',
}

export function resolveHomePack(role: string, isGlobalAdmin: boolean): HomePack {
  if (isGlobalAdmin) return PACKS.admin
  const id = ROLE_TO_PACK[(role || '').trim()] || 'default'
  return PACKS[id] || PACKS.default
}

export function filterPackByPages(pack: HomePack, pages: string[] | null | undefined): HomePack {
  const allow = Array.isArray(pages) ? new Set(pages) : null
  // 无白名单（极少见）时不过滤；有白名单则严格裁剪
  const ok = (pageKey: string) => !allow || allow.has(pageKey)
  return {
    ...pack,
    kpis: pack.kpis.filter((k) => ok(k.pageKey)),
    shortcuts: pack.shortcuts.filter((s) => ok(s.pageKey)).slice(0, 8),
  }
}

/** 智能待办码 → 需要任一 pageKey 才展示（与菜单勾选 1:1） */
const TODO_CODE_PAGE_KEYS: Record<string, string[]> = {
  so_overdue: [
    'sales-order-board',
    'sales-order-finished',
    'sales-order-repair',
    'sales-order-self',
    'plan-pmc-pool',
    'plan-pmc-schedule',
    'plan-pmc-clearance',
  ],
  so_no_lines: [
    'sales-order-board',
    'sales-order-finished',
    'sales-order-repair',
    'sales-order-self',
    'plan-pmc-pool',
    'plan-pmc-schedule',
    'plan-pmc-clearance',
  ],
  so_no_mo: ['plan-pmc-schedule', 'plan-pmc-pool', 'eng-order-confirm'],
  so_urge_pick: ['prd-pick'],
  mo_urge_pick: ['prd-pick'],
  so_station: ['prd-floor'],
  mo_station: ['prd-floor'],
  so_urge_fg: ['prd-in-board', 'prd-in-finished', 'stock-fg-self'],
  mo_urge_fg: ['prd-in-board', 'prd-in-finished', 'stock-fg-self'],
  so_pack: ['ship-packing-scan', 'ship-finished-packing'],
  so_ship: ['ship-issue'],
  so_delivery: ['ship-delivery'],
  so_finance: ['ship-so-recon'],
  mo_stock_short: ['plan-mc-workbench', 'prd-process'],
  mo_rework_risk: ['qc-repair'],
  mo_stalled: ['prd-process', 'plan-pmc-schedule'],
  mo_need_release: ['prd-process', 'plan-pmc-schedule'],
}

/**
 * 按 module_pages 过滤智能待办。
 * - 全局管理员：不过滤
 * - 无白名单：不过滤（极少见）
 * - 未映射的 code：仅管理员可见（此处返回 false）
 */
export function filterTodosByPages<T extends { code: string }>(
  items: T[],
  pages: string[] | null | undefined,
  opts?: { isGlobalAdmin?: boolean; limit?: number },
): T[] {
  if (opts?.isGlobalAdmin) {
    const lim = opts.limit
    return typeof lim === 'number' ? items.slice(0, lim) : items
  }
  if (!Array.isArray(pages)) {
    const lim = opts?.limit
    return typeof lim === 'number' ? items.slice(0, lim) : items
  }
  const allow = new Set(pages)
  const out: T[] = []
  const lim = opts?.limit
  for (const t of items) {
    const keys = TODO_CODE_PAGE_KEYS[t.code]
    if (!keys || !keys.length) continue
    if (!keys.some((k) => allow.has(k))) continue
    out.push(t)
    if (typeof lim === 'number' && out.length >= lim) break
  }
  return out
}
