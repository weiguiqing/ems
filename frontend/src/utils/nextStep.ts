/**
 * 统一「下一步」引导：成功推进后在顶栏显示常驻条（可点跳转），不靠易关掉的弹窗。
 * 连续扫码场景仍可调用；条不阻断扫码焦点。
 */
import type { Router } from 'vue-router'
import { setNextStepBar } from '@/composables/useNextStepBar'

export type NextStepTarget = {
  label: string
  path?: string
  query?: Record<string, string>
  /** 本地动作（打开抽屉等）；有则优先于 path */
  run?: () => void | Promise<void>
}

export type OfferNextStepOptions = {
  message: string
  primary: NextStepTarget
  secondary?: NextStepTarget
  laterText?: string
  type?: 'success' | 'warning' | 'info'
  title?: string
}

export type OfferNextStepResult = 'bar' | 'primary' | 'secondary' | 'later' | 'dismiss'

/**
 * 展示顶栏「下一步」条。返回 'bar'（不自动跳转，等人点按钮）。
 * 保留 router 参数以兼容旧调用方。
 */
export async function offerNextStep(
  _router: Router,
  opts: OfferNextStepOptions,
): Promise<OfferNextStepResult> {
  setNextStepBar({
    message: opts.message,
    primary: opts.primary,
    secondary: opts.secondary,
    type: opts.type || 'success',
  })
  return 'bar'
}

export function nextCtx(q?: {
  q?: string
  so_id?: number | string | null
  mo_no?: string
  mo_id?: number | string | null
  doc_id?: number | string | null
  group?: string
  id?: number | string | null
  open?: string
}) {
  const query: Record<string, string> = {}
  const kw = String(q?.q || q?.mo_no || '').trim()
  if (kw) query.q = kw
  if (q?.so_id) query.so_id = String(q.so_id)
  if (q?.mo_id) query.mo_id = String(q.mo_id)
  if (q?.doc_id) query.doc_id = String(q.doc_id)
  if (q?.group) query.group = String(q.group)
  if (q?.id) query.id = String(q.id)
  if (q?.open) query.open = String(q.open)
  return query
}

export const NextStepPresets = {
  afterPoolAssign(ctx?: { q?: string; so_id?: number | null }) {
    return {
      message: '已挂线。下一步：到生产指挥台看日排 / 下达。',
      primary: { label: '去指挥台', path: '/planning/pmc-schedule', query: nextCtx(ctx) },
      laterText: '继续排线',
      type: 'success' as const,
    }
  },
  afterReleaseOk(ctx?: { q?: string; so_id?: number | null; mo_no?: string }) {
    return {
      message: '齐套已下达：备料/发料计划已生成。下一步：仓库调拨发料，车间领料。',
      primary: { label: '去发料调拨', path: '/warehouse/material', query: nextCtx(ctx) },
      type: 'success' as const,
    }
  },
  afterReleaseShortage(ctx?: { q?: string; so_id?: number | null; mo_no?: string }, shortageSummary = '') {
    const tip = shortageSummary ? `：${shortageSummary}` : ''
    return {
      message: `本单欠料已下达${tip}，未建备料计划。下一步：到 MC 工作台跟料。`,
      primary: { label: '去 MC 工作台', path: '/planning/mc-workbench', query: nextCtx(ctx) },
      type: 'warning' as const,
    }
  },
  afterUnassign() {
    return {
      message: '已回到待排池。下一步：重新排线或调整顺序。',
      primary: { label: '去待排池', path: '/planning/pmc-pool' },
      type: 'success' as const,
    }
  },
  afterMcClose(ctx?: { q?: string; so_id?: number | null; mo_no?: string }) {
    return {
      message: '欠料通知已关闭。下一步：审核发料（或回指挥台确认）。',
      primary: { label: '去发料', path: '/warehouse/material', query: nextCtx(ctx) },
      secondary: { label: '回指挥台', path: '/planning/pmc-schedule', query: nextCtx(ctx) },
      type: 'success' as const,
    }
  },
  afterMaterialAudit(ctx: { doc_id: number | string; group?: string; doc_no?: string }) {
    return {
      message: `发料单 ${ctx.doc_no || ctx.doc_id} 已审核。下一步：扫码发出。`,
      primary: {
        label: '去扫码发出',
        path: '/scan/warehouse/pick',
        query: nextCtx({ doc_id: ctx.doc_id, group: ctx.group }),
      },
      type: 'success' as const,
    }
  },
  afterFinanceApprove(ctx: { so_id: number | string; q?: string }) {
    return {
      message: '财务已确认订单。下一步：工程核对 BOM / 工序。',
      primary: {
        label: '去工程核对',
        path: '/engineering/order-confirm',
        query: nextCtx({ so_id: ctx.so_id, q: ctx.q }),
      },
      type: 'success' as const,
    }
  },
  afterEngConfirm(ctx: { so_id: number | string; q?: string }) {
    return {
      message: '工程核对已通过。下一步：待排池排线（或先做齐套）。',
      primary: {
        label: '去待排池',
        path: '/planning/pmc-pool',
        query: nextCtx({ so_id: ctx.so_id, q: ctx.q }),
      },
      secondary: {
        label: '打开全流程',
        path: '/orders',
        query: nextCtx({ so_id: ctx.so_id, q: ctx.q, open: 'flow' }),
      },
      type: 'success' as const,
    }
  },
  afterSalesSubmitFinance(ctx: { so_id: number | string; q?: string }) {
    return {
      message: '订单已提交财务。下一步：财务确认。',
      primary: {
        label: '去财务确认',
        path: '/finance/order-confirm',
        query: nextCtx({ so_id: ctx.so_id, q: ctx.q }),
      },
      type: 'success' as const,
    }
  },
  afterPreProdCreated(opts: { onConfirm: () => void | Promise<void> }) {
    return {
      message: '预生产计划已生成。下一步：确认后到指挥台挂线下达。',
      primary: { label: '确认本单', run: opts.onConfirm },
      type: 'success' as const,
    }
  },
  afterPreProdConfirmed(ctx: { so_id?: number | null; q?: string }) {
    return {
      message: '预生产已确认。下一步：齐套锁料，或到指挥台挂线。',
      primary: {
        label: '去 MC 工作台',
        path: '/planning/mc-workbench',
        query: nextCtx({ so_id: ctx.so_id, q: ctx.q }),
      },
      secondary: {
        label: '去指挥台',
        path: '/planning/pmc-schedule',
        query: nextCtx({ so_id: ctx.so_id, q: ctx.q }),
      },
      type: 'success' as const,
    }
  },
  afterFgCreated(opts: { onOpen: () => void | Promise<void> }) {
    return {
      message: '入库单已生成。下一步：打开并过账。',
      primary: { label: '打开入库单', run: opts.onOpen },
      type: 'success' as const,
    }
  },
  afterFgApproved(opts: { onShip: () => void | Promise<void> }) {
    return {
      message: '入库已过账。下一步：建/打开销售出库单。',
      primary: { label: '去销售出库', run: opts.onShip },
      type: 'success' as const,
    }
  },
  afterSalesIssueApproved(ctx: { id?: number | string; q?: string; so_id?: number | null }) {
    return {
      message: '出库单已审核。下一步：打包条码 / 开送货单。',
      primary: {
        label: '去打包',
        path: '/shipping/packing-scan',
        query: nextCtx({ id: ctx.id, q: ctx.q, so_id: ctx.so_id }),
      },
      secondary: {
        label: '去送货单',
        path: '/shipping/deliveries',
        query: nextCtx({ q: ctx.q, so_id: ctx.so_id }),
      },
      type: 'success' as const,
    }
  },
  afterDeliveryConfirmed(ctx?: { q?: string; so_id?: number | null }) {
    return {
      message: '发货已确认。下一步：财务对账（如需）。',
      primary: {
        label: '去财务对账',
        path: '/finance/so-recon',
        query: nextCtx(ctx),
      },
      type: 'success' as const,
    }
  },
  afterMaterialInboundSubmitted(ctx?: { q?: string }) {
    return {
      message: '入库草稿已提交。下一步：到入库中心审核。',
      primary: {
        label: '去入库审核',
        path: '/warehouse/material-inbounds',
        query: nextCtx(ctx),
      },
      type: 'success' as const,
    }
  },
  afterMaterialInboundApproved(ctx?: { q?: string; so_id?: number | null; readyPreProd?: boolean }) {
    return {
      message: ctx?.readyPreProd
        ? '入库已审核。物料汇合就绪，下一步：MC 齐套锁料。'
        : '入库已审核。下一步：MC 齐套锁料。',
      primary: {
        label: '去 MC 工作台',
        path: '/planning/mc-workbench',
        query: nextCtx(ctx),
      },
      secondary: {
        label: '去待排池',
        path: '/planning/pmc-pool',
        query: nextCtx(ctx),
      },
      type: 'success' as const,
    }
  },
  afterPurchasePlanConfirmed(ctx: { customerSupply?: boolean; q?: string }) {
    if (ctx.customerSupply) {
      return {
        message: '客供计划已确认。下一步：客供入库。',
        primary: {
          label: '去物料入库',
          path: '/warehouse/material-inbounds',
          query: nextCtx({ q: ctx.q }),
        },
        type: 'success' as const,
      }
    }
    return {
      message: '采购计划已确认。下一步：建/打开采购订单。',
      primary: {
        label: '去采购订单',
        path: '/purchase/orders',
        query: nextCtx({ q: ctx.q }),
      },
      type: 'success' as const,
    }
  },
  afterPurchaseOrderApproved(ctx?: { q?: string; id?: number | string }) {
    return {
      message: '采购订单已审核。下一步：登记到货。',
      primary: {
        label: '去登记到货',
        path: '/purchase/orders',
        query: nextCtx({ q: ctx?.q, id: ctx?.id }),
      },
      laterText: '稍后',
      type: 'success' as const,
    }
  },
  afterPurchaseArrival(ctx?: { q?: string }) {
    return {
      message: '到货已登记。下一步：采购送检。',
      primary: {
        label: '去采购送检',
        path: '/purchase/inspect',
        query: nextCtx(ctx),
      },
      type: 'success' as const,
    }
  },
  afterPurchaseInspectPass(ctx?: { q?: string }) {
    return {
      message: '检验合格。下一步：采购入库。',
      primary: {
        label: '去采购入库',
        path: '/purchase/receipt',
        query: nextCtx(ctx),
      },
      type: 'success' as const,
    }
  },
  afterPurchaseReceiptPosted(ctx?: { q?: string }) {
    return {
      message: '采购已入库。下一步：物料入库汇合 / MC 齐套。',
      primary: {
        label: '去物料入库',
        path: '/warehouse/material-inbounds',
        query: nextCtx(ctx),
      },
      secondary: {
        label: '去 MC 工作台',
        path: '/planning/mc-workbench',
        query: nextCtx(ctx),
      },
      type: 'success' as const,
    }
  },
  afterOutsourcePlanConfirmed(ctx?: { q?: string }) {
    return {
      message: '委外计划已确认。下一步：委外订单。',
      primary: { label: '去委外订单', path: '/outsource/orders', query: nextCtx(ctx) },
      type: 'success' as const,
    }
  },
  afterOutsourceShipped(ctx?: { q?: string }) {
    return {
      message: '委外已发料。下一步：委外送检 / 收回。',
      primary: { label: '去委外送检', path: '/outsource/inspect', query: nextCtx(ctx) },
      type: 'success' as const,
    }
  },
  afterOutsourceInspectPass(ctx?: { q?: string }) {
    return {
      message: '委外检验合格。下一步：委托入库。',
      primary: { label: '去委托入库', path: '/outsource/receipt', query: nextCtx(ctx) },
      type: 'success' as const,
    }
  },
  afterStationToRepairQa(path: string) {
    return {
      message: '已进维修。下一步：过维修 QA。',
      primary: { label: '去维修QA', path },
      laterText: '继续扫',
      type: 'success' as const,
    }
  },
  afterStationRepairQaDone(path: string, stationLabel = '原站') {
    return {
      message: `维修QA完成。回${stationLabel}重测？`,
      primary: { label: '去原站重测', path },
      laterText: '继续扫',
      type: 'success' as const,
    }
  },
  afterStationSentRepair(path: string, message?: string) {
    return {
      message: message || '已送维修。下一步：到维修台处理。',
      primary: { label: '去维修台', path },
      type: 'warning' as const,
    }
  },
  afterStationReadyFg(path: string) {
    return {
      message: '末站已过，可生成成品入库。',
      primary: { label: '去成品入库', path },
      laterText: '继续扫',
      type: 'success' as const,
    }
  },
  afterRepairComplete(path: string) {
    return {
      message: '维修完成。下一步：维修 QA。',
      primary: { label: '去维修QA', path },
      laterText: '继续修',
      type: 'success' as const,
    }
  },
  afterShopSupplementL2(ctx?: { q?: string }) {
    return {
      message: '申补已二级通过并推仓。下一步：仓库发料。',
      primary: { label: '去发料', path: '/warehouse/material', query: nextCtx(ctx) },
      type: 'success' as const,
    }
  },
  afterDeptReceive(ctx?: { q?: string; so_id?: number | null; group?: string }) {
    return {
      message: '已确认领用。请到订单进度进入对应工序扫码。',
      primary: {
        label: '去订单进度',
        path: '/orders',
        query: nextCtx(ctx),
      },
      laterText: '稍后',
      type: 'success' as const,
    }
  },
}
