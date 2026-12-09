import { createRouter, createWebHistory } from 'vue-router'
import { defaultHomePath } from '@/auth/access'
import { canAccessPath } from '@/menu'
import { useAuthStore } from '@/stores/auth'

/** 未匹配路径回首页 */
const OUT_REDIRECT = '/home'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/change-password',
      name: 'change-password',
      component: () => import('@/views/ChangePasswordView.vue'),
    },
    {
      path: '/pda',
      component: () => import('@/views/pda/PdaLayout.vue'),
      children: [
        {
          path: '',
          name: 'pda-home',
          component: () => import('@/views/pda/PdaHomeView.vue'),
          meta: { title: 'PDA' },
        },
        {
          path: 'inbound',
          name: 'pda-inbound',
          component: () => import('@/views/pda/PdaInboundScanView.vue'),
          meta: { title: 'PDA扫码入库' },
        },
        {
          path: 'outbound-batch',
          name: 'pda-outbound-batch',
          component: () => import('@/views/pda/PdaOutboundBatchView.vue'),
          meta: { title: 'PDA出库批次' },
        },
        {
          path: 'plugin',
          name: 'pda-plugin',
          redirect: { name: 'pda-order-pick', query: { station: 'plugin' } },
        },
        {
          path: 'prep',
          name: 'pda-prep',
          // 成型改为订单进度人工确认，不再进 PDA 扫码
          redirect: { path: '/orders' },
        },
        {
          path: 'post-solder',
          name: 'pda-post-solder',
          redirect: { name: 'pda-order-pick', query: { station: 'post_solder' } },
        },
        {
          path: 'burn',
          name: 'pda-burn',
          redirect: { name: 'pda-order-pick', query: { station: 'burn' } },
        },
        {
          path: 'coating',
          name: 'pda-coating',
          redirect: { name: 'pda-order-pick', query: { station: 'coating' } },
        },
        {
          path: 'assy',
          name: 'pda-assy',
          redirect: { name: 'pda-order-pick', query: { station: 'assy' } },
        },
        {
          path: 'assy-fct',
          name: 'pda-assy-fct',
          redirect: { name: 'pda-order-pick', query: { station: 'assy_fct' } },
        },
        {
          path: 'orders',
          name: 'pda-order-pick',
          component: () => import('@/views/pda/PdaOrderPickView.vue'),
          meta: { title: 'PDA选订单' },
        },
        {
          path: 'scan',
          name: 'pda-scan',
          component: () => import('@/views/pda/PdaScanView.vue'),
          meta: { title: 'PDA过站扫码' },
        },
      ],
    },
    { path: '/floor/:pathMatch(.*)*', redirect: OUT_REDIRECT },
    {
      path: '/',
      component: () => import('@/layouts/ErpLayout.vue'),
      children: [
        {
          path: '',
          redirect: () => {
            const auth = useAuthStore()
            return defaultHomePath(auth.user)
          },
        },
        {
          path: 'home',
          name: 'home',
          component: () => import('@/views/home/HomeView.vue'),
          meta: { title: '首页' },
        },
        { path: 'dashboard', redirect: '/home' },

        // —— 组织 / 资料 ——
        {
          path: 'org/departments',
          name: 'org-departments',
          component: () => import('@/views/org/OrgDepartmentsView.vue'),
          meta: { title: '部门资料' },
        },
        {
          path: 'org/positions',
          redirect: '/org/roles',
        },
        {
          path: 'org/roles',
          name: 'org-roles',
          component: () => import('@/views/org/OrgRolesView.vue'),
          meta: { title: '角色管理' },
        },
        { path: 'org/:pathMatch(.*)*', redirect: '/org/departments' },

        {
          path: 'hr/staff',
          name: 'hr-staff',
          component: () => import('@/views/hr/HrStaffView.vue'),
          meta: { title: '在职人员' },
        },
        {
          path: 'hr/attendance',
          name: 'hr-attendance',
          component: () => import('@/views/hr/HrAttendanceView.vue'),
          meta: { title: '考勤请假' },
        },
        { path: 'hr/:pathMatch(.*)*', redirect: '/hr/staff' },

        // —— 主数据 ——
        {
          path: 'master/customers',
          name: 'master-customers',
          component: () => import('@/views/master/CustomersView.vue'),
          meta: { title: '客户资料' },
        },
        {
          path: 'master/suppliers',
          name: 'master-suppliers',
          component: () => import('@/views/master/PartnersView.vue'),
          meta: { title: '供应商资料', partnerKind: 'supplier' },
        },
        {
          path: 'master/warehouses',
          name: 'master-warehouses',
          component: () => import('@/views/master/WarehousesView.vue'),
          meta: { title: '仓库资料' },
        },
        {
          path: 'master/goods',
          name: 'master-goods',
          component: () => import('@/views/master/GoodsView.vue'),
          meta: { title: '货品库存' },
        },
        {
          path: 'master/boms',
          name: 'master-boms',
          component: () => import('@/views/master/BomListView.vue'),
          meta: { title: 'BOM清单' },
        },
        {
          path: 'master/boms/:id',
          name: 'master-bom-detail',
          component: () => import('@/views/master/BomDetailView.vue'),
          meta: { title: 'BOM详情' },
        },
        {
          path: 'engineering/docs',
          name: 'engineering-docs',
          component: () => import('@/views/master/BomImportView.vue'),
          meta: { title: 'BOM导入' },
        },
        {
          path: 'engineering/placement-import',
          name: 'engineering-placement-import',
          component: () => import('@/views/engineering/PlacementImportView.vue'),
          meta: { title: '坐标导入' },
        },
        {
          path: 'engineering/placements',
          name: 'engineering-placements',
          component: () => import('@/views/engineering/PlacementCatalogView.vue'),
          meta: { title: '坐标清单' },
        },
        {
          path: 'engineering/gerber-import',
          name: 'engineering-gerber-import',
          component: () => import('@/views/engineering/GerberImportView.vue'),
          meta: { title: 'Gerber导入' },
        },
        {
          path: 'engineering/gerbers',
          name: 'engineering-gerbers',
          component: () => import('@/views/engineering/GerberCatalogView.vue'),
          meta: { title: 'Gerber清单' },
        },
        {
          path: 'engineering/material-controls',
          name: 'engineering-material-controls',
          component: () => import('@/views/engineering/MaterialControlView.vue'),
          meta: { title: '替代料管制' },
        },
        {
          // 工程模块闭环：订单核对独立入口（财务通过后在此核 BOM/工序）
          path: 'engineering/order-confirm',
          name: 'engineering-order-confirm',
          component: () => import('@/views/engineering/OrderConfirmView.vue'),
          meta: { title: '订单核对' },
        },
        {
          path: 'engineering/barcode-print',
          name: 'engineering-barcode-print',
          component: () => import('@/views/engineering/BarcodePrintRegisterView.vue'),
          meta: { title: '条码打印登记' },
        },
        {
          path: 'engineering/process-flows',
          name: 'engineering-process-flows',
          component: () => import('@/views/engineering/ProcessFlowChartView.vue'),
          meta: { title: '机型工艺流程图' },
        },
        {
          path: 'engineering/std-work-hours',
          name: 'engineering-std-work-hours',
          component: () => import('@/views/engineering/StdWorkHoursView.vue'),
          meta: { title: '标准工时' },
        },
        {
          path: 'engineering/work-instructions',
          name: 'engineering-work-instructions',
          component: () => import('@/views/engineering/WorkInstructionsView.vue'),
          meta: { title: '作业指导书' },
        },
        {
          path: 'master/bom-import',
          redirect: '/engineering/docs',
        },
        {
          path: 'engineering',
          redirect: '/engineering/docs',
        },
        {
          path: 'engineering/:pathMatch(.*)*',
          redirect: '/engineering/docs',
        },
        { path: 'master/goods-catalog', redirect: '/master/goods' },
        { path: 'master/currency', redirect: '/master/customers' },
        { path: 'master/:pathMatch(.*)*', redirect: '/master/goods' },

        // —— SOP 扫码（仓库 / 车间）——
        {
          path: 'scan/resolve',
          name: 'scan-resolve',
          component: () => import('@/views/scan/ScanResolveView.vue'),
          meta: { title: '扫码认码/追溯' },
        },
        {
          path: 'scan/warehouse/inbound',
          name: 'scan-wh-inbound',
          component: () => import('@/views/scan/ScanWarehouseInboundView.vue'),
          meta: { title: '扫码入库' },
        },
        {
          path: 'scan/warehouse/pick',
          name: 'scan-wh-pick',
          component: () => import('@/views/scan/ScanWarehousePickView.vue'),
          meta: { title: 'SMT/DIP/组装扫码发出' },
        },
        {
          path: 'scan/warehouse/issue',
          name: 'scan-wh-issue',
          component: () => import('@/views/scan/ScanWarehouseIssueView.vue'),
          meta: { title: '发料/退仓扫码' },
        },
        // —— 销售（原流程页并入订单进度，点销售单号看主链）——
        {
          path: 'flow',
          redirect: (to) => ({
            path: '/orders',
            query: { ...to.query, open: String(to.query.open || 'flow') },
          }),
        },
        {
          path: 'sales/flow',
          redirect: (to) => ({
            path: '/orders',
            query: { ...to.query, open: String(to.query.open || 'flow') },
          }),
        },
        {
          path: 'sales/orders/board',
          name: 'sales-orders-board',
          component: () => import('@/views/sales/SalesOrderView.vue'),
          meta: { title: 'PCBA订单', orderCategory: 'board' },
        },
        {
          path: 'sales/orders/finished',
          name: 'sales-orders-finished',
          component: () => import('@/views/sales/SalesOrderView.vue'),
          meta: { title: '成品订单', orderCategory: 'finished' },
        },
        {
          path: 'sales/orders/repair',
          name: 'sales-orders-repair',
          component: () => import('@/views/sales/SalesOrderView.vue'),
          meta: { title: '返修订单', orderCategory: 'repair' },
        },
        {
          path: 'sales/orders/self-purchase',
          name: 'sales-orders-self-purchase',
          component: () => import('@/views/sales/SalesOrderView.vue'),
          meta: { title: '自购料订单', orderCategory: 'self_purchase' },
        },
        {
          path: 'sales/orders',
          redirect: '/sales/orders/board',
        },
        { path: 'sales/report-order-lines', redirect: '/sales/orders/board' },
        { path: 'sales/:pathMatch(.*)*', redirect: '/sales/orders/board' },

        // —— 订单进度 ——
        {
          path: 'orders/hub/:lineKey',
          name: 'orders-hub',
          component: () => import('@/views/orders/OrderHubView.vue'),
          meta: { title: '订单工作台' },
        },
        {
          path: 'orders/:section?',
          name: 'orders',
          component: () => import('@/views/orders/OrdersListView.vue'),
          meta: { title: '订单进度' },
        },

        // —— 计划 ——
        {
          path: 'planning/mc-kitting',
          redirect: (to) => ({
            path: '/planning/mc-workbench',
            query: to.query,
          }),
        },
        {
          path: 'planning/mc-workbench',
          name: 'planning-mc-workbench',
          component: () => import('@/views/planning/McWorkbenchView.vue'),
          meta: { title: 'MC工作台' },
        },
        {
          path: 'pmc/agent',
          name: 'pmc-agent',
          component: () => import('@/views/pmc/PmcAgentView.vue'),
          meta: { title: 'PMC智能体' },
        },
        {
          path: 'agents/center',
          name: 'agents-center',
          component: () => import('@/views/pmc/OrchestratorCenterView.vue'),
          meta: { title: '订单智能体中心' },
        },
        {
          path: 'agents/production',
          name: 'agents-production',
          component: () => import('@/views/agents/ProductionAgentView.vue'),
          meta: { title: '生产智能体' },
        },
        {
          path: 'agents/warehouse',
          name: 'agents-warehouse',
          component: () => import('@/views/agents/WarehouseAgentView.vue'),
          meta: { title: '仓管智能体' },
        },
        {
          path: 'agents/purchase',
          name: 'agents-purchase',
          component: () => import('@/views/agents/PurchaseAgentView.vue'),
          meta: { title: '采购智能体' },
        },
        {
          path: 'agents/quality',
          name: 'agents-quality',
          component: () => import('@/views/agents/QualityAgentView.vue'),
          meta: { title: '品质智能体' },
        },
        {
          // 预生产计划已下线：旧链接统一进待排池
          path: 'planning/pre-production',
          redirect: (to) => ({ path: '/planning/pmc-pool', query: to.query }),
        },
        {
          path: 'planning/pmc-pool',
          name: 'planning-pmc-pool',
          component: () => import('@/views/planning/PmcPoolView.vue'),
          meta: { title: '待排池' },
        },
        {
          path: 'planning/pmc-schedule',
          name: 'planning-pmc-schedule',
          component: () => import('@/views/planning/PmcScheduleView.vue'),
          meta: { title: '生产指挥台' },
        },
        {
          path: 'planning/pmc-clearance',
          name: 'planning-pmc-clearance',
          component: () => import('@/views/planning/PmcClearanceView.vue'),
          meta: { title: '订单清尾' },
        },
        {
          path: 'planning/ship-plan',
          name: 'planning-ship-plan',
          component: () => import('@/views/planning/ShipPlanView.vue'),
          meta: { title: '发货计划' },
        },
        {
          path: 'planning/pmc-today',
          name: 'planning-pmc-today',
          component: () => import('@/views/planning/PmcTodayProductionView.vue'),
          meta: { title: '今日生产' },
        },
        {
          path: 'planning/production-plan',
          name: 'planning-production-plan',
          redirect: (to) => ({
            path: '/planning/pmc-schedule',
            query: { ...to.query, from: 'production-plan' },
          }),
          meta: { title: '生产指挥台' },
        },
        {
          path: 'planning/purchase-plan',
          name: 'planning-purchase-plan',
          component: () => import('@/views/planning/PurchasePlanView.vue'),
          meta: { title: '采购计划' },
        },
        {
          path: 'planning/outsource-plan',
          name: 'planning-outsource-plan',
          component: () => import('@/views/planning/OutsourcePlanView.vue'),
          meta: { title: '委外计划' },
        },
        { path: 'planning/:pathMatch(.*)*', redirect: '/planning/pmc-schedule' },

        // —— 采购 / 客供 ——
        {
          path: 'warehouse/customer-supply',
          name: 'warehouse-customer-supply',
          component: () => import('@/views/warehouse/CustomerSupplyView.vue'),
          meta: { title: '订单物料核实' },
        },
        {
          path: 'purchase/orders',
          name: 'purchase-orders',
          component: () => import('@/views/purchase/PurchaseOrderView.vue'),
          meta: { title: '采购单' },
        },
        {
          path: 'purchase/inspect',
          name: 'purchase-inspect',
          component: () => import('@/views/purchase/PurchaseInspectView.vue'),
          meta: { title: '采购入库送检' },
        },
        {
          path: 'purchase/receipt',
          name: 'purchase-receipt',
          component: () => import('@/views/purchase/PurchaseReceiptReturnView.vue'),
          meta: { title: '采购入库 / 验收', purchaseKind: 'receipt' },
        },
        {
          path: 'purchase/return',
          name: 'purchase-return',
          component: () => import('@/views/purchase/PurchaseReceiptReturnView.vue'),
          meta: { title: '采购退货', purchaseKind: 'return' },
        },
        { path: 'purchase/:pathMatch(.*)*', redirect: '/purchase/orders' },

        // —— 仓储 / 库存 ——
        {
          path: 'warehouse/material-inbounds/manual',
          name: 'warehouse-inbound-manual',
          component: () => import('@/views/warehouse/MaterialInboundEntryView.vue'),
          meta: { title: '手动入库' },
        },
        {
          path: 'warehouse/material-inbounds/import',
          name: 'warehouse-inbound-import',
          component: () => import('@/views/warehouse/MaterialInboundEntryView.vue'),
          meta: { title: '导入入库' },
        },
        {
          path: 'warehouse/material-inbounds/scan',
          name: 'warehouse-inbound-scan',
          component: () => import('@/views/warehouse/MaterialInboundScanView.vue'),
          meta: { title: '扫码入库' },
        },
        {
          path: 'warehouse/material-inbounds',
          name: 'warehouse-material-inbounds',
          component: () => import('@/views/warehouse/MaterialInboundHubView.vue'),
          meta: { title: '物料入库' },
        },
        {
          path: 'warehouse/material-inbounds/:ownerCode/manual',
          name: 'warehouse-inbound-manual-owner',
          component: () => import('@/views/warehouse/MaterialInboundEntryView.vue'),
          meta: { title: '手动入库' },
        },
        {
          path: 'warehouse/material-inbounds/:ownerCode/import',
          name: 'warehouse-inbound-import-owner',
          component: () => import('@/views/warehouse/MaterialInboundEntryView.vue'),
          meta: { title: '导入入库' },
        },
        {
          path: 'warehouse/material-inbounds/:ownerCode',
          name: 'warehouse-material-inbounds-owner',
          component: () => import('@/views/warehouse/MaterialInboundHubView.vue'),
          meta: { title: '物料入库' },
        },
        {
          path: 'warehouse/material-progress',
          name: 'warehouse-material-progress',
          component: () => import('@/views/warehouse/MaterialProgressView.vue'),
          meta: { title: '物料进度' },
        },
        {
          path: 'warehouse/material',
          name: 'warehouse-material',
          component: () => import('@/views/production/ProductionMaterialView.vue'),
          meta: { title: '发料计划' },
        },
        {
          path: 'warehouse/line-side',
          name: 'warehouse-line-side',
          component: () => import('@/views/warehouse/LineSideStockView.vue'),
          meta: { title: '线边仓' },
        },
        {
          path: 'warehouse/fg/self-purchase',
          name: 'warehouse-fg-self-purchase',
          component: () => import('@/views/warehouse/FgCategoryWarehouseView.vue'),
          meta: {
            title: '整机成品仓',
            orderCategory: 'self_purchase',
            warehouseCode: 'FG_SELF',
            warehouseName: '整机成品仓',
          },
        },
        // 旧「库存明细/商品库」已由 /master/goods（货品库存）替代
        { path: 'warehouse/inventory', redirect: '/master/goods' },
        {
          path: 'warehouse/stocktake',
          name: 'warehouse-stocktake',
          component: () => import('@/views/warehouse/StocktakeTransferView.vue'),
          meta: { title: '库存盘点' },
        },
        { path: 'warehouse/inbound-detail', redirect: '/warehouse/material-inbounds' },
        {
          path: 'warehouse/pack-boxes',
          name: 'warehouse-pack-boxes',
          component: () => import('@/views/warehouse/ShipmentRecordsView.vue'),
          meta: { title: '批次记录' },
        },
        {
          path: 'warehouse/finished-goods',
          name: 'warehouse-finished-goods',
          component: () => import('@/views/warehouse/FinishedGoodsView.vue'),
          meta: { title: '库存查询' },
        },
        { path: 'warehouse/:pathMatch(.*)*', redirect: '/master/goods' },

        // —— 生产 ——
        {
          path: 'production/dispatch',
          name: 'production-dispatch',
          component: () => import('@/views/production/ProductionDispatchView.vue'),
          meta: { title: '生产派工' },
        },
        {
          path: 'production/orders',
          name: 'production-orders',
          component: () => import('@/views/production/ProductionOrderView.vue'),
          meta: { title: '生产加工单' },
        },
        {
          path: 'production/tasks',
          name: 'production-tasks',
          component: () => import('@/views/production/ProductionTasksView.vue'),
          meta: { title: '生产任务' },
        },
        {
          path: 'shop-board/smt',
          name: 'shop-board-smt',
          component: () => import('@/views/production/SmtBoardView.vue'),
          meta: { title: 'SMT车间看板' },
        },
        { path: 'production/smt-board', redirect: '/shop-board/smt' },
        { path: 'shop-board', redirect: '/shop-board/smt' },
        {
          path: 'production/material',
          redirect: (to) => ({ path: '/warehouse/material', query: to.query }),
        },
        {
          path: 'production/line-side-receive',
          redirect: (to) => {
            const q: Record<string, string> = {}
            if (to.query.doc_id) q.id = String(to.query.doc_id)
            const g = String(to.query.group || '').toUpperCase()
            if (g) q.group = g.includes('DIP') ? 'DIP' : g.includes('ASSY') ? 'ASSY' : 'SMT'
            return { path: '/warehouse/material', query: q }
          },
        },
        {
          path: 'production/floor',
          redirect: (to) => ({ path: '/production/stations', query: to.query }),
        },
        {
          path: 'production/stations',
          name: 'production-stations',
          component: () => import('@/views/production/ProcessStationView.vue'),
          // 非独立模块：标题由进站工序覆盖；无 station+单号上下文会踢回订单进度
          meta: { title: '工序扫码' },
        },
        {
          path: 'production/repairs/smt',
          name: 'production-repairs-smt',
          component: () => import('@/views/production/RepairSegmentView.vue'),
          props: { segment: 'smt' },
          meta: { title: 'SMT维修', repairSegment: 'smt' },
        },
        {
          path: 'production/repairs/dip',
          name: 'production-repairs-dip',
          component: () => import('@/views/production/RepairSegmentView.vue'),
          props: { segment: 'dip' },
          meta: { title: 'DIP维修', repairSegment: 'dip' },
        },
        {
          path: 'production/repairs/test',
          name: 'production-repairs-test',
          component: () => import('@/views/production/RepairSegmentView.vue'),
          props: { segment: 'test' },
          meta: { title: '单板功能维修', repairSegment: 'test' },
        },
        {
          path: 'production/repairs/assy',
          name: 'production-repairs-assy',
          component: () => import('@/views/production/RepairSegmentView.vue'),
          props: { segment: 'assy' },
          meta: { title: '整机维修', repairSegment: 'assy' },
        },
        {
          path: 'production/shop-supplements',
          name: 'production-shop-supplements',
          component: () => import('@/views/production/ShopSupplementView.vue'),
          meta: { title: '车间申补' },
        },
        {
          path: 'production/binds',
          name: 'production-binds',
          component: () => import('@/views/production/BindRecordsView.vue'),
          meta: { title: '绑料明细' },
        },
        {
          path: 'production/qa',
          name: 'production-qa',
          component: () => import('@/views/production/ProductionQaView.vue'),
          meta: { title: '生产检查 / QA' },
        },
        {
          path: 'production/fg-receipt',
          name: 'production-fg-receipt',
          component: () => import('@/views/production/FgReceiptView.vue'),
          meta: { title: '生产入库' },
        },
        {
          path: 'production/mrp',
          redirect: (to) => {
            const sid = String(to.query.so_id || '').trim()
            const q: Record<string, string> = {}
            if (sid) q.so_id = sid
            const qq = String(to.query.q || '').trim()
            if (qq) q.q = qq
            return { path: sid ? '/orders' : '/planning/pmc-schedule', query: q }
          },
        },
        {
          path: 'production/assemble',
          redirect: (to) => {
            const sid = String(to.query.so_id || '').trim()
            const q: Record<string, string> = {}
            if (sid) q.so_id = sid
            const qq = String(to.query.q || '').trim()
            if (qq) q.q = qq
            return { path: sid ? '/orders' : '/planning/pmc-schedule', query: q }
          },
        },
        { path: 'production/:pathMatch(.*)*', redirect: '/production/orders' },
        { path: 'production-daily', redirect: '/production/dispatch' },

        // —— 委外 ——
        {
          path: 'outsource/orders',
          name: 'outsource-orders',
          component: () => import('@/views/outsource/OutsourceOrderView.vue'),
          meta: { title: '委外单' },
        },
        {
          path: 'outsource/inspect',
          name: 'outsource-inspect',
          component: () => import('@/views/outsource/OutsourceInspectView.vue'),
          meta: { title: '委外入库送检 / IQC' },
        },
        {
          path: 'outsource/receipt',
          name: 'outsource-receipt',
          component: () => import('@/views/outsource/OutsourceReceiptReturnView.vue'),
          meta: { title: '委托入库', outsourceKind: 'receipt' },
        },
        {
          path: 'outsource/return',
          name: 'outsource-return',
          component: () => import('@/views/outsource/OutsourceReceiptReturnView.vue'),
          meta: { title: '委外退货', outsourceKind: 'return' },
        },
        { path: 'outsource/:pathMatch(.*)*', redirect: '/outsource/orders' },

        // —— 出货（侧栏不单列，由仓管智能体跳转；过账/确认仍人工） ——
        { path: 'shipping/packing', redirect: '/shipping/packing-scan' },
        {
          path: 'shipping/packing-scan',
          name: 'shipping-packing-scan',
          component: () => import('@/views/shipping/PackingScanView.vue'),
          meta: { title: 'PCBA包装', orderCategory: 'board' },
        },
        {
          path: 'shipping/finished-packing',
          name: 'shipping-finished-packing',
          component: () => import('@/views/shipping/PackingScanView.vue'),
          meta: { title: '整机包装', orderCategory: 'finished' },
        },
        {
          path: 'shipping/issues',
          name: 'shipping-issues',
          component: () => import('@/views/shipping/SalesIssueView.vue'),
          meta: { title: '销售出库单' },
        },
        {
          path: 'shipping/deliveries',
          name: 'shipping-deliveries',
          component: () => import('@/views/shipping/DeliveryNoteView.vue'),
          meta: { title: '发货单' },
        },
        {
          path: 'shipping/outbound-batches',
          name: 'shipping-outbound-batches',
          component: () => import('@/views/shipping/OutboundBatchView.vue'),
          meta: { title: '出库批次' },
        },
        { path: 'shipping/:pathMatch(.*)*', redirect: '/shipping/outbound-batches' },
        {
          path: 'aftersales/returns',
          name: 'aftersales-returns',
          component: () => import('@/views/aftersales/SalesReturnView.vue'),
          meta: { title: '销售退货 / 不良回流' },
        },
        { path: 'aftersales/:pathMatch(.*)*', redirect: '/aftersales/returns' },

        // —— 财务 ——
        {
          path: 'finance/order-confirm',
          name: 'finance-order-confirm',
          component: () => import('@/views/finance/OrderFinanceApproveView.vue'),
          meta: { title: '订单确认' },
        },
        {
          path: 'finance/order-approve',
          redirect: '/finance/order-confirm',
        },
        {
          path: 'finance/so-recon',
          name: 'finance-so-recon',
          component: () => import('@/views/finance/SoFinanceReconView.vue'),
          meta: { title: '核算对账' },
        },
        { path: 'finance/:pathMatch(.*)*', redirect: '/finance/order-confirm' },

        // —— 系统 ——
        { path: 'settings/account-permissions', redirect: '/org/roles' },
        { path: 'settings/:pathMatch(.*)*', redirect: '/org/roles' },

        // —— 品质中心 ——
        {
          path: 'quality/dashboard',
          name: 'quality-dashboard',
          component: () => import('@/views/quality/QualityDashboardView.vue'),
          meta: { title: '品质看板' },
        },
        {
          path: 'quality/sync',
          name: 'quality-sync',
          component: () => import('@/views/quality/QualitySyncView.vue'),
          meta: { title: '月报同步' },
        },
        {
          path: 'quality/sync/type/:typeId',
          name: 'quality-type-report',
          component: () => import('@/views/quality/QualityTypeReportView.vue'),
          meta: { title: '月报类型总结' },
        },
        {
          path: 'quality/lot-inspect',
          name: 'quality-lot-inspect',
          component: () => import('@/views/quality/QualityLotInspectView.vue'),
          meta: { title: 'IPQC批检' },
        },
        {
          path: 'quality/barcode-trace',
          name: 'quality-barcode-trace',
          component: () => import('@/views/quality/BarcodeTraceView.vue'),
          meta: { title: '板码追溯' },
        },
        {
          path: 'quality/repairs',
          name: 'quality-repairs',
          component: () => import('@/views/quality/QualityRepairsView.vue'),
          meta: { title: '维修管理' },
        },
        {
          path: 'quality/process-qc',
          name: 'quality-process-qc',
          redirect: '/quality/sync',
        },
        {
          // 旧入口：不再只跳类型5，进月报同步中心（含异常5与巡检9）
          path: 'quality/events',
          name: 'quality-events',
          redirect: '/quality/sync',
        },
        { path: 'quality', redirect: '/quality/dashboard' },
        { path: 'quality/:pathMatch(.*)*', redirect: '/quality/dashboard' },
        { path: 'presales/:pathMatch(.*)*', redirect: '/home' },
        { path: 'scheduling/:pathMatch(.*)*', redirect: '/home' },
        { path: 'quotation/:pathMatch(.*)*', redirect: '/home' },
        { path: ':pathMatch(.*)*', redirect: '/home' },
      ],
    },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (to.meta.public) return true
  if (!auth.token) return { name: 'login', query: { redirect: to.fullPath } }

  // 已有本地会话：先放行，后台校验；避免点菜单等 /auth/status
  if (auth.user) {
    void auth.checkStatus().then((ok) => {
      if (!ok) {
        router.replace({ name: 'login', query: { redirect: to.fullPath } })
      }
    })
  } else {
    const ok = await auth.checkStatus()
    if (!ok) return { name: 'login', query: { redirect: to.fullPath } }
  }

  if (auth.mustChangePassword) {
    if (to.name !== 'change-password') return { name: 'change-password' }
    return true
  }
  // 已登录用户可自愿进入修改密码；勿再强制踢回首页
  if (Array.isArray(auth.user?.module_pages)) {
    if (!canAccessPath(to.path, auth.user)) {
      return { path: defaultHomePath(auth.user) }
    }
  }
  return true
})

/** 发版后旧 chunk 404 时 Vue 懒加载失败 → Chrome 白屏；强制整页刷新一次 */
const CHUNK_RE =
  /Failed to fetch dynamically imported module|Loading chunk|Importing a module script failed|error loading dynamically imported module/i
let chunkReloadOnce = false
router.onError((err) => {
  const msg = err instanceof Error ? err.message : String(err || '')
  if (!CHUNK_RE.test(msg) || chunkReloadOnce) return
  chunkReloadOnce = true
  const key = 'ems_chunk_reload'
  if (sessionStorage.getItem(key) === '1') return
  sessionStorage.setItem(key, '1')
  window.location.reload()
})
router.afterEach(() => {
  sessionStorage.removeItem('ems_chunk_reload')
})

export default router
