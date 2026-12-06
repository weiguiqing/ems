<template>
  <div class="erp-content erp-content--flush">
    <KgwListPage :loading="loading" :total="total" :show-search="false" @refresh="load">
      <template #actions>
        <span class="fin-title" title="核对客户合同、金额计税、交期、物料来源与备注后确认；确认时系统留存当时订单明细快照。通过后到业务订单做「订单核对」（BOM/工序）。">订单确认</span>
        <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
          列设置
        </el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </template>
      <template #filters>
        <el-radio-group v-model="listScope" size="small" @change="onScopeChange">
          <el-radio-button value="pending">待确认</el-radio-button>
          <el-radio-button value="retained">已确认留存</el-radio-button>
        </el-radio-group>
        <el-input
          v-model="keyword"
          clearable
          size="small"
          placeholder="单号 / 客户 / 料号"
          style="width: 240px"
          @keyup.enter="onSearch"
        />
        <el-button size="small" type="primary" plain @click="onSearch">查询</el-button>
      </template>
      <template #pager>
        <el-pagination
          :current-page="page"
          :page-size="pageSize"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          small
          background
          @current-change="onPageChange"
          @size-change="onPageSizeChange"
        />
      </template>

      <el-table
          v-loading="loading"
          :data="rows"
          stripe
          border
          size="small"
          style="width: 100%"
          class="fin-approve-table"
          height="100%"
        >
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="colSizeProps(col.key, col.width)"
            :fixed="colFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <span v-if="col.key === 'total_amount'">{{ money(row.total_amount) }}</span>
              <span v-else-if="col.key === 'approved_by'">{{ row.finance_approved_by || row.finance_confirm_snapshot?.saved_by || '—' }}</span>
              <span v-else>{{ col.prop ? row[col.prop as keyof SalesOrder] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" :min-width="listScope === 'retained' ? 260 : 120" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" @click="openDetail(row.id)">
                {{ listScope === 'retained' ? '查看留存' : '核对确认' }}
              </el-button>
              <template v-if="canRollbackStatus(row.status)">
                <el-button link type="warning" size="small" @click="onRollback(row)">退回改单</el-button>
                <el-button link type="danger" size="small" @click="onVoid(row)">取消订单</el-button>
              </template>
            </template>
          </el-table-column>
        </el-table>
    </KgwListPage>

    <el-dialog v-model="open" :title="dialogTitle" width="92vw" top="4vh" destroy-on-close align-center>
      <div v-loading="detailLoading">
        <template v-if="detail">
          <!-- 置顶操作：避免底部脚栏被长明细挡住 -->
          <div v-if="showRollbackActions" class="fin-action-bar">
            <span class="fin-action-hint">财务已确认 · 可退回改数量，或取消订单</span>
            <div class="fin-action-btns">
              <el-button type="warning" :loading="acting === 'rollback'" @click="onRollback(detail)">
                退回改单
              </el-button>
              <el-button type="danger" :loading="acting === 'void'" @click="onVoid(detail)">取消订单</el-button>
            </div>
          </div>
          <el-alert
            v-if="checkIssues.length"
            type="warning"
            :closable="false"
            show-icon
            style="margin-bottom: 12px"
            :title="`待补齐：${checkIssues.join('；')}`"
          />

          <div class="so-source-title">① 客户与合同</div>
          <el-descriptions :column="3" border size="small" style="margin-bottom: 14px">
            <el-descriptions-item label="订单号">{{ detail.so_no }}</el-descriptions-item>
            <el-descriptions-item label="订单类别">{{ detail.order_category_name || '—' }}</el-descriptions-item>
            <el-descriptions-item label="客户">{{ detail.customer_name || '—' }}</el-descriptions-item>
            <el-descriptions-item label="客户编码">{{ detail.customer_code || '—' }}</el-descriptions-item>
            <el-descriptions-item label="客户PO">{{ detail.external_po_no || '—' }}</el-descriptions-item>
            <el-descriptions-item label="业务员">{{ detail.salesperson || '—' }}</el-descriptions-item>
            <el-descriptions-item label="建单人">{{ detail.created_by || '—' }}</el-descriptions-item>
            <el-descriptions-item label="单据日期">{{ detail.doc_date || '—' }}</el-descriptions-item>
            <el-descriptions-item label="状态">{{ detail.status_name || detail.status }}</el-descriptions-item>
          </el-descriptions>

          <div class="so-source-title">② 金额与计税</div>
          <el-descriptions :column="3" border size="small" style="margin-bottom: 10px">
            <el-descriptions-item label="订单合计">
              <strong class="amt">{{ money(detail.total_amount) }}</strong>
            </el-descriptions-item>
            <el-descriptions-item label="计税方式">{{ detail.tax_method || '—' }}</el-descriptions-item>
            <el-descriptions-item label="税率">
              {{ Number(detail.tax_rate || 0) ? `${detail.tax_rate}%` : '—' }}
            </el-descriptions-item>
            <el-descriptions-item label="行数">{{ (detail.lines || []).length }}</el-descriptions-item>
            <el-descriptions-item label="数量合计">{{ lineQtyTotal }}</el-descriptions-item>
            <el-descriptions-item label="明细合计">
              <strong class="amt">{{ money(lineAmountTotal) }}</strong>
            </el-descriptions-item>
          </el-descriptions>

          <el-table
            :data="detail.lines || []"
            border
            size="small"
            show-summary
            :summary-method="lineSummary"
            style="margin-bottom: 14px"
            max-height="320"
          >
            <el-table-column type="index" label="#" width="48" />
            <el-table-column prop="material_code" label="成品编码" min-width="120" show-overflow-tooltip />
            <el-table-column prop="material_name" label="名称" min-width="130" show-overflow-tooltip />
            <el-table-column prop="spec" label="规格" min-width="100" show-overflow-tooltip />
            <el-table-column prop="qty" label="数量" width="90" align="right" />
            <el-table-column prop="unit" label="单位" width="56" />
            <el-table-column prop="unit_price" label="单价" width="100" align="right">
              <template #default="{ row }">{{ money(row.unit_price) }}</template>
            </el-table-column>
            <el-table-column prop="engineering_fee" label="工程费" width="100" align="right">
              <template #default="{ row }">{{ money(row.engineering_fee) }}</template>
            </el-table-column>
            <el-table-column prop="amount" label="行金额" width="110" align="right">
              <template #default="{ row }">
                <strong>{{ money(row.amount) }}</strong>
              </template>
            </el-table-column>
            <el-table-column prop="tax_rate" label="税率%" width="70" align="right" />
            <el-table-column prop="due_date" label="行交期" width="110" />
            <el-table-column prop="remark" label="行备注" min-width="100" show-overflow-tooltip />
          </el-table>

          <div class="so-source-title">③ 交期与物料来源</div>
          <el-descriptions :column="3" border size="small" style="margin-bottom: 14px">
            <el-descriptions-item label="订单交期">{{ detail.delivery_date || '—' }}</el-descriptions-item>
            <el-descriptions-item label="物料来源">{{ detail.material_source || '—' }}</el-descriptions-item>
            <el-descriptions-item label="钢网">{{ detail.stencil_source || '—' }}</el-descriptions-item>
            <el-descriptions-item label="波峰治具">{{ detail.wave_fixture_source || '—' }}</el-descriptions-item>
            <el-descriptions-item label="测试治具">{{ detail.test_fixture_source || '—' }}</el-descriptions-item>
          </el-descriptions>

          <div class="so-source-title">④ 备注 / 特殊条款</div>
          <div class="remark-box">{{ detail.remark?.trim() || '—' }}</div>
        </template>
      </div>
      <template #footer>
        <el-button @click="open = false">关闭</el-button>
        <template v-if="showApproveActions">
          <el-button type="danger" :loading="acting === 'no'" @click="onReject">驳回</el-button>
          <el-button type="primary" :loading="acting === 'ok'" :disabled="!!blockReason" @click="onApprove">
            确认订单
          </el-button>
        </template>
        <template v-else-if="showRollbackActions">
          <el-button type="warning" :loading="acting === 'rollback'" @click="onRollback(detail)">
            退回改单
          </el-button>
          <el-button type="danger" :loading="acting === 'void'" @click="onVoid(detail)">取消订单</el-button>
        </template>
      </template>
    </el-dialog>

    <TableLayoutDialog
      v-model="layoutDialogOpen"
      :order="layoutOrder"
      :widths="layoutWidths"
      :visible="layoutVisible"
      :frozen="layoutFrozen"
      :order-labels="ORDER_LABELS"
      :default-order="DEFAULT_ORDER"
      :default-widths="DEFAULT_WIDTHS"
      @apply="applyLayout"
    />
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { usePageReload } from '@/composables/usePageReload'
import { usePersistedPager } from '@/composables/usePersistedPager'
import { useTableLayout } from '@/composables/useTableLayout'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import type { SalesOrder } from '@/api/sales'
import {
  fetchFinanceOrderDetail,
  fetchFinancePendingOrders,
  financeApproveOrder,
  financeRejectOrder,
  financeRollbackOrder,
  financeVoidOrder,
} from '@/api/financeOrderApprove'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
const { canOps } = usePagePerms('fin-order-confirm')


const route = useRoute()
const router = useRouter()
const loading = ref(false)
const acting = ref('')
const keyword = ref('')
const listScope = ref<'pending' | 'retained'>('pending')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  /** 可随表格拉宽，吃掉右侧空白 */
  flex?: boolean
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'so_no', label: '订单号', prop: 'so_no', width: 150, flex: true, tooltip: true },
  { key: 'order_category_name', label: '类别', prop: 'order_category_name', width: 90 },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 160, flex: true, tooltip: true },
  { key: 'external_po_no', label: '客户PO', prop: 'external_po_no', width: 140, flex: true, tooltip: true },
  { key: 'salesperson', label: '业务员', prop: 'salesperson', width: 90 },
  { key: 'total_amount', label: '金额', prop: 'total_amount', width: 110, align: 'right' },
  { key: 'delivery_date', label: '交期', prop: 'delivery_date', width: 110 },
  { key: 'material_source', label: '物料来源', prop: 'material_source', width: 120, flex: true },
  { key: 'status_name', label: '状态', prop: 'status_name', width: 110 },
  { key: 'approved_by', label: '确认人', width: 100, tooltip: true },
]
const colMeta = Object.fromEntries(COL_DEFS.map((c) => [c.key, c])) as Record<string, ColDef>
const DEFAULT_ORDER = COL_DEFS.map((c) => c.key)
const DEFAULT_WIDTHS = Object.fromEntries(COL_DEFS.map((c) => [c.key, c.width])) as Record<string, number>
const ORDER_LABELS = COL_DEFS.map((c) => ({ key: c.key, label: c.label }))

const {
  order: layoutOrder,
  widths: layoutWidths,
  visible: layoutVisible,
  frozen: layoutFrozen,
  colWidth,
  colSizeProps,
  colFixed,
  isColVisible,
  applyLayout,
} = useTableLayout({
  tableKey: 'finance.order-approve',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
  flexKeys: COL_DEFS.filter((c) => c.flex).map((c) => c.key),
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value
    .map((k) => colMeta[k])
    .filter((c): c is ColDef => {
      if (!c || !isColVisible(c.key)) return false
      if (c.key === 'approved_by' && listScope.value !== 'retained') return false
      return true
    }),
)
const { page, pageSize, applyPageSize, applyCurrentPage } = usePersistedPager({
  key: 'fin.order-approve',
  defaultPageSize: 50,
})
const total = ref(0)
const rows = ref<SalesOrder[]>([])
const open = ref(false)
const detailLoading = ref(false)
const detail = ref<SalesOrder | null>(null)

const dialogTitle = computed(() => (detail.value ? `核对确认 ${detail.value.so_no || ''}` : '核对确认'))

/** 待财务审核：显示确认/驳回 */
const showApproveActions = computed(
  () => !!detail.value && String(detail.value.status || '') === 'pending_finance',
)
/** 财务已通过（待工程/已确认/计划中）：显示退回改单、取消 */
const showRollbackActions = computed(
  () => !!detail.value && canRollbackStatus(detail.value.status),
)

const lineQtyTotal = computed(() =>
  (detail.value?.lines || []).reduce((s, r) => s + Number(r.qty || 0), 0),
)
const lineAmountTotal = computed(() =>
  (detail.value?.lines || []).reduce((s, r) => s + Number(r.amount || 0), 0),
)

/** 硬阻断：缺客户 / 无明细（金额可为 0，允许确认） */
const blockReason = computed(() => {
  const d = detail.value
  if (!d) return '未加载订单'
  if (!(d.customer_name || '').trim()) return '缺少客户'
  if (!(d.lines || []).length) return '无订单明细'
  return ''
})

/** 软提示：交期、物料来源、计税、客户PO 等（不含金额，0 元可确认） */
const checkIssues = computed(() => {
  const d = detail.value
  if (!d) return [] as string[]
  const issues: string[] = []
  if (!(d.customer_name || '').trim()) issues.push('客户')
  if (!(d.external_po_no || '').trim()) issues.push('客户PO')
  if (!(d.salesperson || '').trim()) issues.push('业务员')
  if (!(d.delivery_date || '').trim()) issues.push('交期')
  if (!(d.material_source || '').trim()) issues.push('物料来源')
  if (!(d.tax_method || '').trim() && !Number(d.tax_rate || 0)) issues.push('计税方式/税率')
  if (!(d.lines || []).length) issues.push('订单明细')
  const head = Number(d.total_amount || 0)
  const lines = lineAmountTotal.value
  if (head > 0 && lines > 0 && Math.abs(head - lines) > 0.05) {
    issues.push(`抬头金额(${money(head)})与明细合计(${money(lines)})不一致`)
  }
  return issues
})

function money(v?: number | null) {
  return Number(v || 0).toFixed(2)
}

function lineSummary({ columns, data }: { columns: { property?: string }[]; data: SalesOrder['lines'] }) {
  const lines = data || []
  const qty = lines.reduce((s, r) => s + Number(r.qty || 0), 0)
  const amt = lines.reduce((s, r) => s + Number(r.amount || 0), 0)
  const fee = lines.reduce((s, r) => s + Number(r.engineering_fee || 0), 0)
  return columns.map((col, i) => {
    if (i === 0) return '合计'
    if (col.property === 'qty') return String(qty)
    if (col.property === 'engineering_fee') return money(fee)
    if (col.property === 'amount') return money(amt)
    return ''
  })
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const r = await fetchFinancePendingOrders({
      q: keyword.value.trim(),
      scope: listScope.value,
      page: page.value,
      page_size: pageSize.value,
    })
    rows.value = r.items || []
    total.value = r.total || 0
    // 待确认为空时自动切到已确认留存，避免「看起来没数据」
    if (listScope.value === 'pending' && !(r.total || 0) && !keyword.value.trim()) {
      listScope.value = 'retained'
      const r2 = await fetchFinancePendingOrders({
        scope: 'retained',
        page: 1,
        page_size: pageSize.value,
      })
      page.value = 1
      rows.value = r2.items || []
      total.value = r2.total || 0
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function onScopeChange() {
  page.value = 1
  void load()
}

function onSearch() {
  page.value = 1
  void load()
}

function onPageChange(p: number) {
  if (!applyCurrentPage(p)) return
  void load()
}

function onPageSizeChange(size: number) {
  if (!applyPageSize(size)) return
  void load()
}

async function openDetail(id: number) {
  open.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await fetchFinanceOrderDetail(id)
    if (String(route.query.so_id || '') !== String(id)) {
      await router.replace({ path: '/finance/order-confirm', query: { ...route.query, so_id: String(id) } })
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载订单失败')
    open.value = false
  } finally {
    detailLoading.value = false
  }
}

async function onApprove() {
  if (!detail.value?.id) return
  if (blockReason.value) {
    ElMessage.warning(blockReason.value)
    return
  }
  const soft = checkIssues.value.filter(
    (x) => !['客户', '订单明细'].includes(x) && !x.includes('不一致'),
  )
  const mismatch = checkIssues.value.find((x) => x.includes('不一致'))
  let tip = `确认订单 ${detail.value.so_no}？\n将留存当前订单头与明细快照，并进入业务订单「订单核对」。`
  if (mismatch) tip += `\n\n注意：${mismatch}`
  if (soft.length) tip += `\n\n以下项为空，请确认可接受：${soft.join('、')}`
  try {
    await ElMessageBox.confirm(tip, '财务订单确认', {
      type: mismatch || soft.length ? 'warning' : 'success',
      confirmButtonText: '确认订单',
      dangerouslyUseHTMLString: false,
    })
  } catch {
    return
  }
  acting.value = 'ok'
  const soId = detail.value.id
  const soNo = detail.value.so_no
  try {
    await financeApproveOrder(soId)
    ElMessage.success('订单已确认并留存快照，请工程继续核对')
    open.value = false
    await load()
    await offerNextStep(router, NextStepPresets.afterFinanceApprove({ so_id: soId, q: soNo }))
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '确认失败')
  } finally {
    acting.value = ''
  }
}

async function onReject() {
  if (!detail.value?.id) return
  let remark = ''
  try {
    const { value } = await ElMessageBox.prompt(`驳回 ${detail.value.so_no}，将退回草稿。可填原因：`, '财务驳回', {
      confirmButtonText: '驳回',
      cancelButtonText: '取消',
      inputPlaceholder: '驳回原因（可选）',
      type: 'warning',
    })
    remark = String(value || '').trim()
  } catch {
    return
  }
  acting.value = 'no'
  try {
    await financeRejectOrder(detail.value.id, remark)
    ElMessage.success(`${detail.value.so_no} 已驳回`)
    open.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '驳回失败')
  } finally {
    acting.value = ''
  }
}

function canRollbackStatus(status?: string) {
  const st = String(status || '').trim()
  return st === 'pending_eng' || st === 'confirmed' || st === 'planning'
}

async function onRollback(row: SalesOrder | null) {
  if (!row?.id) return
  let remark = ''
  try {
    const { value } = await ElMessageBox.prompt(
      `退回 ${row.so_no} 到草稿？\n可改数量/明细后，由业务重新提交财务审核。`,
      '退回改单',
      {
        confirmButtonText: '退回草稿',
        cancelButtonText: '取消',
        inputPlaceholder: '原因（可选）',
        type: 'warning',
      },
    )
    remark = String(value || '').trim()
  } catch {
    return
  }
  acting.value = 'rollback'
  try {
    await financeRollbackOrder(row.id, remark)
    ElMessage.success(`${row.so_no} 已退回草稿，请到业务订单修改后重新提审`)
    open.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '退回失败')
  } finally {
    acting.value = ''
  }
}

async function onVoid(row: SalesOrder | null) {
  if (!row?.id) return
  let remark = ''
  try {
    const { value } = await ElMessageBox.prompt(
      `取消（作废）订单 ${row.so_no}？此操作不可恢复为执行中状态。`,
      '取消订单',
      {
        confirmButtonText: '确认作废',
        cancelButtonText: '返回',
        inputPlaceholder: '取消原因（可选）',
        type: 'error',
      },
    )
    remark = String(value || '').trim()
  } catch {
    return
  }
  acting.value = 'void'
  try {
    await financeVoidOrder(row.id, remark)
    ElMessage.success(`${row.so_no} 已作废`)
    open.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '取消失败')
  } finally {
    acting.value = ''
  }
}

watch(
  () => route.query.so_id,
  (id) => {
    const n = Number(id)
    if (n > 0 && (!detail.value || detail.value.id !== n)) void openDetail(n)
  },
)

usePageReload(load)
onMounted(async () => {
  await load()
  const n = Number(route.query.so_id)
  if (n > 0) void openDetail(n)
})
</script>

<style scoped>
.fin-title {
  font-size: 14px;
  font-weight: 600;
  margin-right: 8px;
  white-space: nowrap;
}
.fin-approve-table {
  width: 100%;
}
.so-source-title {
  margin: 4px 0 8px;
  font-size: 13px;
  font-weight: 600;
}
.amt {
  color: var(--el-color-danger);
  font-size: 15px;
}
.fin-action-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 14px;
  padding: 10px 12px;
  border: 1px solid var(--el-color-warning-light-5, #f5dab1);
  border-radius: 6px;
  background: var(--el-color-warning-light-9, #fdf6ec);
}
.fin-action-hint {
  font-size: 13px;
  color: var(--el-color-warning-dark-2, #b88230);
  font-weight: 600;
}
.fin-action-btns {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.remark-box {
  min-height: 56px;
  padding: 10px 12px;
  border: 1px solid var(--el-border-color);
  border-radius: 4px;
  background: var(--el-fill-color-blank);
  white-space: pre-wrap;
  font-size: 13px;
  line-height: 1.5;
  color: var(--erp-text, inherit);
}
</style>
