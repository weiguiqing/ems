<template>
  <KgwListPage
    v-model:keyword="q"
    :loading="loading"
    :total="result?.line_count || 0"
    search-placeholder="单号/客户/外部PO（先搜列表，勾选销售单后再运算）"
    @refresh="onRefresh"
    @search="onSearch"
    @clear="onClearSearch"
  >
    <template #extra-actions>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
      <el-button v-if="canExportPerm" size="small" :disabled="!canExport" @click="exportAll">导出Excel</el-button>
      <el-button
        v-if="canAudit"
        size="small"
        type="warning"
        :loading="batchLocking"
        :disabled="!canBatchLock"
        @click="onLockSelected"
      >
        锁帐给选中订单
      </el-button>
      <el-button
        v-if="canEdit"
        size="small"
        type="primary"
        :loading="running"
        :disabled="!selectedSoIds.length"
        @click="runCompute"
      >
        开始运算
      </el-button>
    </template>

    <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
    <div v-if="!result && !loading" class="kit-hint">
      请搜索单号/客户，勾选要运算的销售单，再点「开始运算」。运算后可锁帐占库；真正出库在领料时完成。
    </div>

    <div v-if="result?.hint" class="kit-hint">{{ result.hint }}</div>

    <div v-if="result" class="summary">
      <el-tag size="small" type="warning">已选 {{ selectedSoIds.length }} 单</el-tag>
      <el-tag size="small" :type="result.mode === 'run' ? 'success' : 'info'">
        {{ result.mode === 'run' ? '已运算' : '仅列表' }}
      </el-tag>
      <el-tag size="small">订单 {{ result.order_count }}</el-tag>
      <el-tag size="small">行 {{ result.line_count }}</el-tag>
      <template v-if="result.mode === 'run'">
        <el-tag size="small" type="success">齐套 {{ result.ready_count }}</el-tag>
        <el-tag size="small" type="danger">需跟进 {{ result.shortage_count }}</el-tag>
      </template>
      <span class="muted">{{ result.mode === 'run' ? '运算' : '加载' }}时间 {{ formatTime(result.run_at) }}</span>
      <span v-if="result.cached" class="muted">（缓存）</span>
      <span v-if="result.truncated" class="muted">（已截断，最多 {{ result.order_cap || 40 }} 单）</span>
      <el-button v-if="selectedSoIds.length" link size="small" @click="clearSelection">清空勾选</el-button>
    </div>

    <div v-if="(result?.owner_hints || []).length" class="owner-hints">
      <div v-for="h in result!.owner_hints" :key="h.customer_code" class="owner-hint">
        {{ h.hint }}
      </div>
    </div>

    <el-table
      ref="tableRef"
      v-loading="loading || running"
      :data="result?.items || []"
      border
      stripe
      size="small"
      max-height="520"
      row-key="line_id"
      @selection-change="onSelectionChange"
    >
      <el-table-column type="selection" width="42" reserve-selection />
      <el-table-column type="expand">
        <template #default="{ row }">
          <div v-if="result?.mode !== 'run'" class="muted" style="padding: 8px">
            当前为未运算列表。勾选销售单并点「开始运算」后可看元件缺口明细。
          </div>
          <template v-else>
            <div class="kit-export">
              <el-button size="small" @click="exportComponents(row)">导出Excel</el-button>
            </div>
            <el-table :data="row.components || []" size="small" border>
              <el-table-column prop="material_code" label="元件料号" width="140" />
              <el-table-column prop="material_name" label="名称" min-width="140" show-overflow-tooltip />
              <el-table-column prop="qty_per" label="单位用量" width="90" />
              <el-table-column prop="required_qty" label="需求" width="90" />
              <el-table-column prop="issued_qty" label="已领" width="90" />
              <el-table-column prop="available_qty" label="可用库存" width="90" />
              <el-table-column label="所在仓" min-width="160" show-overflow-tooltip>
                <template #default="{ row: c }">
                  <span class="muted">{{ c.stock_location_label || '—' }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="shortage_qty" label="缺口" width="90">
                <template #default="{ row: c }">
                  <span :class="{ danger: c.shortage_qty > 0 }">{{ c.shortage_qty }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="process" label="工序" width="100" />
            </el-table>
            <div v-if="!(row.components || []).length" class="muted" style="padding: 8px">无 BOM 元件明细</div>
          </template>
        </template>
      </el-table-column>
      <el-table-column
        v-for="col in visibleCols"
        :key="col.key"
        :prop="col.prop"
        :label="col.label"
        v-bind="colSizeProps(col.key, col.width)"
        :fixed="colFixed(col.key)"
        :align="col.align || 'left'"
        :show-overflow-tooltip="col.tooltip !== false"
      >
        <template #default="{ row }">
          <span v-if="col.key === 'stock_owners'" class="muted">{{
            (row.stock_owners || []).filter((o: string) => o !== 'internal' && o !== 'kgw').join('/') || '—'
          }}</span>
          <el-tag
            v-else-if="col.key === 'kitting_status'"
            :type="kitTag(row.kitting_status)"
            size="small"
            effect="plain"
          >
            {{ row.kitting_status_label }}
          </el-tag>
          <template v-else-if="col.key === 'lock'">
            <el-tag
              v-if="row.material_lock_status === 'posted'"
              type="warning"
              size="small"
              effect="plain"
            >
              {{ row.material_lock_status_label || '已锁帐' }}
            </el-tag>
            <span v-else class="muted">未锁</span>
          </template>
          <span v-else>{{ col.prop ? row[col.prop as keyof McKittingItem] : '' }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="canOps" label="操作" width="140" fixed="right">
        <template #default="{ row }">
          <el-button
            v-if="canAudit && result?.mode === 'run' && row.material_lock_status !== 'posted'"
            link
            type="warning"
            size="small"
            :loading="lockingSoId === row.so_id"
            @click="onLock(row)"
          >
            锁帐
          </el-button>
          <el-button
            v-if="canUnaudit && row.material_lock_status === 'posted'"
            link
            type="danger"
            size="small"
            :loading="unlockingSoId === row.so_id"
            @click="onUnlock(row)"
          >
            解锁
          </el-button>
        </template>
      </el-table-column>
    </el-table>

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
  </KgwListPage>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { usePagePerms } from '@/composables/usePagePerms'
import { useTableLayout } from '@/composables/useTableLayout'
import { ElMessage, ElMessageBox, type TableInstance } from 'element-plus'

const {
  canEdit,
  canAudit,
  canUnaudit,
  canExport: canExportPerm, canOps } = usePagePerms('plan-mc-kitting')
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { downloadExcel } from '@/utils/exportExcel'
import {
  fetchMcKittingPreview,
  lockMcKittingSo,
  runMcKitting,
  unlockMcKittingSo,
  type McKittingItem,
  type McKittingResult,
} from '@/api/planning'

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'so_no', label: '销售单号', prop: 'so_no', width: 140, tooltip: false },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 120, tooltip: true },
  { key: 'stock_owners', label: '货主', width: 100, tooltip: true },
  { key: 'material_code', label: '成品料号', prop: 'material_code', width: 130, tooltip: false },
  { key: 'material_name', label: '品名', prop: 'material_name', width: 140, tooltip: true },
  { key: 'qty', label: '数量', prop: 'qty', width: 80, tooltip: false },
  { key: 'due_date', label: '交期', prop: 'due_date', width: 110, tooltip: false },
  { key: 'kitting_status', label: '齐套状态', width: 100, tooltip: false },
  { key: 'lock', label: '锁帐', width: 110, tooltip: false },
  { key: 'component_count', label: '元件数', prop: 'component_count', width: 80, tooltip: false },
  { key: 'shortage_count', label: '缺料项', prop: 'shortage_count', width: 80, tooltip: false },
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
  tableKey: 'planning.mc-kitting',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})

async function guideAfterLock(opts: { soNo?: string; externalPo?: string; soId?: number }) {
  const hasSo = Boolean(opts.soId && opts.soId > 0)
  try {
    await ElMessageBox.confirm(
      '锁帐完成（已占库，未出库）。下一步：到生产指挥台挂线下达加工单，领料时再真正扣库存。',
      '下一步',
      {
        type: 'success',
        confirmButtonText: '去生产指挥台',
        cancelButtonText: hasSo ? '订单流程' : '稍后',
        distinguishCancelAndClose: true,
      },
    )
    const query: Record<string, string> = {}
    if (hasSo) query.so_id = String(opts.soId)
    const qv = (opts.externalPo || opts.soNo || '').trim()
    if (qv) query.q = qv
    await router.push({ path: '/planning/pmc-schedule', query })
  } catch (e) {
    if (e === 'cancel' && hasSo) {
      await router.push({ path: '/orders', query: { so_id: String(opts.soId), open: 'flow' } })
    }
  }
}

const loading = ref(false)
const running = ref(false)
const batchLocking = ref(false)
const lockingSoId = ref(0)
const unlockingSoId = ref(0)
const { q, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id'],
    seedFromSoId: true,
  })
const result = ref<McKittingResult | null>(null)
const tableRef = ref<TableInstance>()
const selectedRows = ref<McKittingItem[]>([])
/** 刷新后按单号恢复勾选 */
const stickySoIds = ref<number[]>(routeSoId.value ? [routeSoId.value] : [])

const selectedSoIds = computed(() => {
  const ids = new Set<number>()
  for (const r of selectedRows.value) {
    if (r.so_id) ids.add(r.so_id)
  }
  return [...ids]
})

const canExport = computed(
  () => result.value?.mode === 'run' && (result.value.items || []).some((r) => (r.components || []).length > 0),
)

const canBatchLock = computed(() => {
  if (result.value?.mode !== 'run' || !selectedSoIds.value.length) return false
  return (result.value.items || []).some(
    (r) => selectedSoIds.value.includes(r.so_id) && r.material_lock_status !== 'posted',
  )
})

function kitTag(st: string) {
  if (st === 'ready') return 'success'
  if (st === 'partial') return 'warning'
  if (st === 'shortage' || st === 'no_bom' || st === 'empty_bom') return 'danger'
  if (st === 'pending') return 'info'
  return 'info'
}

function formatTime(iso: string) {
  if (!iso) return '—'
  return iso.replace('T', ' ').slice(0, 19)
}

function onSelectionChange(rows: McKittingItem[]) {
  selectedRows.value = rows
  stickySoIds.value = [...new Set(rows.map((r) => r.so_id).filter(Boolean))]
}

function clearSelection() {
  tableRef.value?.clearSelection()
  selectedRows.value = []
  stickySoIds.value = []
}

async function restoreSelection() {
  await nextTick()
  const table = tableRef.value
  const items = result.value?.items || []
  if (!table || !stickySoIds.value.length || !items.length) return
  const want = new Set(stickySoIds.value)
  for (const row of items) {
    if (want.has(row.so_id)) {
      table.toggleRowSelection(row, true)
    }
  }
}

function exportComponents(row: McKittingItem) {
  const lines = row.components || []
  if (!lines.length) {
    ElMessage.warning('没有元件明细可导出')
    return
  }
  downloadExcel(
    `齐套明细_${row.so_no}_${row.material_code}`,
    ['销售单号', '成品料号', '元件料号', '名称', '单位用量', '需求', '已领', '可用库存', '所在仓', '缺口', '工序'],
    lines.map((c) => [
      row.so_no,
      row.material_code,
      c.material_code,
      c.material_name,
      c.qty_per,
      c.required_qty,
      c.issued_qty ?? 0,
      c.available_qty,
      c.stock_location_label || '',
      c.shortage_qty,
      c.process || '',
    ]),
  )
}

function exportAll() {
  const items = result.value?.items || []
  const rows = items.flatMap((row) =>
    (row.components || []).map((c) => [
      row.so_no,
      row.customer_name,
      row.material_code,
      row.due_date || '',
      c.material_code,
      c.material_name,
      c.qty_per,
      c.required_qty,
      c.issued_qty ?? 0,
      c.available_qty,
      c.stock_location_label || '',
      c.shortage_qty,
      c.process || '',
    ]),
  )
  if (!rows.length) {
    ElMessage.warning('没有元件明细可导出（请先运算）')
    return
  }
  downloadExcel(
    '物料齐套明细',
    ['销售单号', '客户', '成品料号', '交期', '元件料号', '名称', '单位用量', '需求', '已领', '可用库存', '所在仓', '缺口', '工序'],
    rows,
  )
}

async function loadPreview() {
  await ensureInitialSeed()
  loading.value = true
  try {
    result.value = await fetchMcKittingPreview({
      q: q.value || undefined,
      so_id: routeSoId.value,
    })
    if (routeSoId.value && !stickySoIds.value.includes(routeSoId.value)) {
      stickySoIds.value = [routeSoId.value, ...stickySoIds.value]
    }
    await restoreSelection()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载列表失败')
  } finally {
    loading.value = false
  }
}

async function onSearch() {
  await syncRouteFromInput()
  await loadPreview()
}

async function onClearSearch() {
  q.value = ''
  await syncRouteFromInput()
  await loadPreview()
}

async function guideAfterCompute() {
  if (result.value?.mode !== 'run') return
  const soIds = selectedSoIds.value
  if (soIds.length !== 1) return
  const sid = soIds[0]
  const lines = (result.value.items || []).filter((r) => r.so_id === sid)
  if (!lines.length) return
  const unlocked = lines.some((r) => r.material_lock_status !== 'posted')
  const ready = lines.every((r) => r.kitting_status === 'ready' || r.shortage_count === 0)
  if (!unlocked) {
    await guideAfterLock({
      soNo: lines[0].so_no,
      externalPo: lines[0].external_po_no,
      soId: sid,
    })
    return
  }
  if (!ready) return
  try {
    await ElMessageBox.confirm('本单齐套已就绪。下一步：锁帐占库，再下推加工单；领料时出库。', '下一步', {
      type: 'success',
      confirmButtonText: '去锁帐',
      cancelButtonText: '去生产指挥台',
      distinguishCancelAndClose: true,
    })
    await onLock(lines[0])
  } catch (e) {
    if (e === 'cancel') {
      const query: Record<string, string> = { so_id: String(sid) }
      const qv = (lines[0].external_po_no || lines[0].so_no || '').trim()
      if (qv) query.q = qv
      await router.push({ path: '/planning/pmc-schedule', query })
    }
  }
}

async function runCompute(opts: { offerHandoff?: boolean } = {}) {
  const soIds = selectedSoIds.value
  if (!soIds.length) {
    ElMessage.warning('请先勾选要运算的销售单')
    return
  }
  running.value = true
  try {
    result.value = await runMcKitting({ so_ids: soIds, q: q.value || undefined })
    const msg = result.value.cached
      ? `命中缓存：${result.value.order_count} 单 / ${result.value.line_count} 行`
      : `运算完成：${result.value.order_count} 单 / ${result.value.line_count} 行`
    ElMessage.success(msg)
    if (result.value.truncated) {
      ElMessage.warning(`已按上限 ${result.value.order_cap || 40} 张单截断，请缩小勾选`)
    }
    await restoreSelection()
    if (opts.offerHandoff) await guideAfterCompute()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '运算失败')
  } finally {
    running.value = false
  }
}

function unlockableSelectedSos(): McKittingItem[] {
  const seen = new Set<number>()
  const out: McKittingItem[] = []
  for (const r of result.value?.items || []) {
    if (!selectedSoIds.value.includes(r.so_id)) continue
    if (r.material_lock_status === 'posted') continue
    if (seen.has(r.so_id)) continue
    seen.add(r.so_id)
    out.push(r)
  }
  return out
}

async function onLockSelected() {
  if (result.value?.mode !== 'run') {
    ElMessage.warning('请先点「开始运算」再锁帐')
    return
  }
  const targets = unlockableSelectedSos()
  if (!targets.length) {
    ElMessage.warning('选中订单均已锁帐，或请先勾选未锁订单')
    return
  }
  const shortN = targets.filter((r) => (r.shortage_count || 0) > 0).length
  try {
    await ElMessageBox.confirm(
      `将为 ${targets.length} 张销售单锁帐占库（不扣库存；领料时再出库）。欠料也可锁：有库存的先占给该单，缺的部分继续欠着（约 ${shortN} 单有缺料）。`,
      '锁帐给选中订单',
      { type: 'warning', confirmButtonText: '锁帐', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  batchLocking.value = true
  let ok = 0
  const fails: string[] = []
  try {
    for (const row of targets) {
      try {
        const res = await lockMcKittingSo(row.so_id)
        ok += 1
        const tip = res.partial
          ? `${res.so_no} 已部分锁帐 ${res.line_count} 行（仍欠 ${res.short_count || 0} 项）`
          : `${res.so_no} 已锁帐 ${res.line_count} 行`
        ElMessage.success(tip)
      } catch (e) {
        fails.push(`${row.so_no}：${e instanceof Error ? e.message : '失败'}`)
      }
    }
    if (fails.length) {
      ElMessage.error(`成功 ${ok} 单；失败 ${fails.length} 单。${fails.slice(0, 3).join('；')}`)
    } else {
      ElMessage.success(`已锁帐 ${ok} 单`)
    }
    await runCompute()
    if (ok > 0) {
      const first = targets[0]
      // 多单锁帐时不带 so_id，避免「订单流程」误跳到第一张单
      await guideAfterLock(
        targets.length === 1
          ? { soNo: first.so_no, externalPo: first.external_po_no, soId: first.so_id }
          : {},
      )
    }
  } finally {
    batchLocking.value = false
  }
}

async function onLock(row: McKittingItem) {
  if (!row.so_id) return
  if (result.value?.mode !== 'run') {
    ElMessage.warning('请先点「开始运算」再锁帐')
    return
  }
  try {
    const tip =
      (row.shortage_count || 0) > 0
        ? `${row.so_no} 仍有缺料。将先把现有库存占给本单（不扣库），缺的部分继续欠着。确认锁帐？`
        : `确认对 ${row.so_no} 锁帐占库？其它订单不可再用这批可用量；真正出库在领料时完成。`
    await ElMessageBox.confirm(tip, '锁帐', {
      type: 'warning',
      confirmButtonText: '锁帐',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  lockingSoId.value = row.so_id
  try {
    const res = await lockMcKittingSo(row.so_id)
    const msg = res.partial
      ? `${res.so_no} 已部分锁帐 ${res.line_count} 行（仍欠 ${res.short_count || 0} 项），单号 ${res.lock_no}`
      : `${res.so_no} 已锁帐 ${res.line_count} 行，单号 ${res.lock_no}`
    ElMessage.success(msg)
    await runCompute()
    await guideAfterLock({
      soNo: res.so_no || row.so_no,
      externalPo: row.external_po_no,
      soId: row.so_id,
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '锁帐失败')
  } finally {
    lockingSoId.value = 0
  }
}

async function onUnlock(row: McKittingItem) {
  if (!row.so_id) return
  try {
    await ElMessageBox.confirm(
      `解锁 ${row.so_no}？将释放占库（未领部分），其它订单可再使用。`,
      '解锁',
      { type: 'warning', confirmButtonText: '解锁', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  unlockingSoId.value = row.so_id
  try {
    const res = await unlockMcKittingSo(row.so_id)
    ElMessage.success(`${res.so_no} 已解锁`)
    if (result.value?.mode === 'run' && selectedSoIds.value.length) await runCompute()
    else await loadPreview()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '解锁失败')
  } finally {
    unlockingSoId.value = 0
  }
}

function onRefresh() {
  if (result.value?.mode === 'run' && selectedSoIds.value.length) {
    void runCompute()
  } else {
    void loadPreview()
  }
}

async function bootstrapFromRoute() {
  await loadPreview()
  if (!routeSoId.value) return
  const hit = (result.value?.items || []).filter((r) => r.so_id === routeSoId.value)
  if (!hit.length) return
  selectedRows.value = hit
  stickySoIds.value = [routeSoId.value]
  await restoreSelection()
  await runCompute({ offerHandoff: true })
}

watch(
  () => [route.query.so_id, route.query.q],
  async () => {
    if (isSyncingFromInput()) return
    await seedFromRoute()
    void bootstrapFromRoute()
  },
  { immediate: true },
)
</script>

<style scoped>
.summary {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.kit-hint {
  font-size: 13px;
  color: var(--erp-text-muted);
  line-height: 1.6;
  padding: 12px 4px 16px;
}
.owner-hints {
  margin: 0 0 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.owner-hint {
  font-size: 12px;
  line-height: 1.5;
  color: #92400e;
  background: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 4px;
  padding: 8px 10px;
}
.kit-export {
  margin-bottom: 8px;
}
.muted {
  color: var(--erp-text-muted);
  font-size: 12px;
}
.danger {
  color: #b91c1c;
  font-weight: 600;
}
</style>
