<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar life-toolbar">
        <div class="toolbar-left">
          <el-radio-group v-model="phase" size="small" @change="load">
            <el-radio-button
              v-for="tab in phaseTabs"
              :key="tab.value"
              :value="tab.value"
            >
              {{ tab.label }}
              <span class="tab-n">{{ counts[tab.countKey] || 0 }}</span>
            </el-radio-button>
          </el-radio-group>
          <el-select v-model="segment" clearable placeholder="分段" style="width: 100px" @change="load">
            <el-option label="全部" value="" />
            <el-option label="SMT" value="smt" />
            <el-option label="DIP" value="dip" />
            <el-option label="单板功能" value="test" />
            <el-option label="整机" value="assy" />
          </el-select>
          <el-date-picker
            v-model="dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始"
            end-placeholder="结束"
            clearable
            style="width: 220px"
          />
          <el-input v-model="purchaseNo" clearable placeholder="订单号" style="width: 130px" />
          <el-input v-model="barcode" clearable placeholder="板码" style="width: 150px" />
          <el-input
            v-model="keyword"
            clearable
            placeholder="料号/现象/位号/措施"
            style="width: 150px"
            @keyup.enter="load"
          />
          <el-button type="primary" :loading="loading" @click="load">查询</el-button>
          <el-button :disabled="!rows.length" @click="onExport">导出</el-button>
          <el-button title="调整列显隐/顺序/宽度" @click="layoutDialogOpen = true">列设置</el-button>
        </div>
        <span class="muted">品质盯闭环 · 现场修 / QA放 / AOI复测</span>
      </div>
      <div class="erp-page-body">
        <el-table v-loading="loading" :data="rows" size="small" border height="100%" row-class-name="life-row">
          <el-table-column type="index" label="序号" width="52" :index="1" />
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
              <template v-if="col.key === 'lifecycle'">
                <el-tag size="small" :type="lifeTagType(row.lifecycle)" effect="plain">
                  {{ row.lifecycle_label || row.status_label || row.status || '—' }}
                </el-tag>
              </template>
              <span v-else-if="col.key === 'repair_segment'">{{ segmentLabel(row.repair_segment) }}</span>
              <span v-else-if="col.key === 'fail_station'">
                {{ row.fail_station_label || row.fail_station || '—' }}
              </span>
              <span v-else-if="col.key === 'defect_pairs'">
                {{ row.defect_pairs || row.defect_symptom || '—' }}
              </span>
              <span v-else-if="col.key === 'retest_hint'" class="hint-cell">
                {{ row.retest_hint || (row.aoi_final ? `AOI ${row.aoi_final}` : '—') }}
              </span>
              <span v-else-if="col.key === 'supp'">
                <el-tag v-if="row.supp_badge" size="small" effect="plain">{{ row.supp_badge }}</el-tag>
                <span v-else class="muted">—</span>
              </span>
              <span v-else-if="col.key === 'opened_at'">{{ row.defect_at || row.opened_at || '—' }}</span>
              <span v-else>{{ col.prop ? row[col.prop as keyof RepairTicket] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="200" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="goDesk(row)">维修台</el-button>
              <el-button
                v-if="row.lifecycle === 'wait_qa' || row.lifecycle === 'repairing'"
                link
                type="warning"
                @click="goQa(row)"
              >
                维修QA
              </el-button>
              <el-button
                v-if="row.lifecycle === 'wait_retest' || row.lifecycle === 'closed_ok'"
                link
                type="success"
                @click="goAoi(row)"
              >
                AOI复测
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
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  fetchRepairTickets,
  type RepairLifecycleCounts,
  type RepairTicket,
} from '@/api/processScan'
import { downloadExcel } from '@/utils/exportExcel'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { useTabsStore } from '@/stores/tabs'
import { isQuietReload, mergeListByKey } from '@/utils/mergeListByKey'
const { canOps } = usePagePerms('qc-repair')


type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'lifecycle', label: '链路状态', width: 120 },
  { key: 'repair_segment', label: '分段', width: 64 },
  { key: 'barcode', label: '板码', prop: 'barcode', width: 150, tooltip: true },
  { key: 'purchase_no', label: '订单', prop: 'purchase_no', width: 120, tooltip: true },
  { key: 'model_code', label: '料号', prop: 'model_code', width: 110, tooltip: true },
  { key: 'fail_station', label: '不良站', width: 96, tooltip: true },
  { key: 'defect_pairs', label: '位号+现象', width: 150, tooltip: true },
  { key: 'repair_action', label: '怎么修好', prop: 'repair_action', width: 140, tooltip: true },
  { key: 'started_by', label: '维修人', prop: 'started_by', width: 84, tooltip: true },
  { key: 'supp', label: '补料', width: 72 },
  { key: 'retest_hint', label: '跟进提示', width: 160, tooltip: true },
  { key: 'opened_at', label: '不良时间', prop: 'opened_at', width: 140 },
  { key: 'closed_at', label: '关单时间', prop: 'closed_at', width: 140 },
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
  colSizeProps,
  colFixed,
  isColVisible,
  applyLayout,
} = useTableLayout({
  tableKey: 'quality.repairs.lifecycle',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const router = useRouter()
const tabs = useTabsStore()
const loading = ref(false)
const phase = ref('open_loop')
const segment = ref('')
const dateRange = ref<[string, string] | null>(null)
const purchaseNo = ref('')
const barcode = ref('')
const keyword = ref('')
const rows = ref<RepairTicket[]>([])
const counts = reactive<RepairLifecycleCounts>({
  open: 0,
  repairing: 0,
  wait_qa: 0,
  wait_retest: 0,
  closed_ok: 0,
  open_loop: 0,
})

const phaseTabs = [
  { value: 'open_loop', label: '未闭环', countKey: 'open_loop' as const },
  { value: 'open', label: '待修', countKey: 'open' as const },
  { value: 'repairing', label: '维修中', countKey: 'repairing' as const },
  { value: 'wait_qa', label: '待QA', countKey: 'wait_qa' as const },
  { value: 'wait_retest', label: '待复测', countKey: 'wait_retest' as const },
  { value: 'closed_ok', label: '已闭环', countKey: 'closed_ok' as const },
]

function segmentLabel(seg?: string) {
  const s = String(seg || '').toLowerCase()
  if (s === 'smt') return 'SMT'
  if (s === 'dip') return 'DIP'
  if (s === 'test') return '单板功能'
  if (s === 'assy') return '整机'
  return '—'
}

function lifeTagType(life?: string) {
  const t = (life || '').trim()
  if (t === 'closed_ok') return 'success'
  if (t === 'wait_retest') return 'warning'
  if (t === 'wait_qa') return ''
  if (t === 'repairing') return 'info'
  if (t === 'open') return 'danger'
  return 'info'
}

function openPath(path: string, title: string) {
  const p = (path || '').trim()
  if (!p) return
  tabs.openTab(p, title)
  void router.push(p)
}

function goDesk(row: RepairTicket) {
  openPath(row.desk_path || `/production/repairs/${row.repair_segment || 'smt'}`, '维修台')
}

function goQa(row: RepairTicket) {
  openPath(row.qa_path || '/production/stations?station=repair_qa', '维修QA')
}

function goAoi(row: RepairTicket) {
  openPath(row.aoi_path || '/production/stations?station=smt', 'SMT AOI')
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = isQuietReload(opts, rows.value.length > 0)
  if (!quiet) loading.value = true
  try {
    const out = await fetchRepairTickets({
      status: phase.value || 'open_loop',
      segment: segment.value || undefined,
      purchase_no: purchaseNo.value.trim() || undefined,
      barcode: barcode.value.trim() || undefined,
      keyword: keyword.value.trim() || undefined,
      date_from: dateRange.value?.[0] || undefined,
      date_to: dateRange.value?.[1] || undefined,
      limit: 300,
      with_lifecycle: true,
      with_counts: true,
    })
    const next = out.items || []
    rows.value = quiet
      ? mergeListByKey(rows.value, next, (r) => `${r.source || 't'}-${r.id || 0}-${r.barcode || ''}`)
      : next
    const c = out.counts
    if (c) {
      counts.open = c.open || 0
      counts.repairing = c.repairing || 0
      counts.wait_qa = c.wait_qa || 0
      counts.wait_retest = c.wait_retest || 0
      counts.closed_ok = c.closed_ok || 0
      counts.open_loop = c.open_loop || 0
    }
  } catch (e) {
    if (!quiet) ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function onExport() {
  if (!rows.value.length) {
    ElMessage.warning('没有可导出的数据')
    return
  }
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')
  downloadExcel(
    `维修管理_${stamp}`,
    [
      '序号',
      '链路状态',
      '分段',
      '板码',
      '订单',
      '料号',
      '不良站',
      '位号+现象',
      '怎么修好',
      '维修人',
      '补料',
      '跟进提示',
      'AOI最终',
      '不良时间',
      '关单时间',
    ],
    rows.value.map((r, i) => [
      i + 1,
      r.lifecycle_label || r.status_label || r.status || '',
      segmentLabel(r.repair_segment),
      r.barcode || '',
      r.purchase_no || '',
      r.model_code || '',
      r.fail_station_label || r.fail_station || '',
      r.defect_pairs || r.defect_symptom || '',
      r.repair_action || '',
      r.started_by || '',
      r.supp_badge || '',
      r.retest_hint || '',
      r.aoi_final || '',
      r.defect_at || r.opened_at || '',
      r.closed_at || '',
    ]),
  )
  ElMessage.success(`已导出 ${rows.value.length} 条`)
}

usePageReload(load)
</script>

<style scoped>
.life-toolbar {
  flex-wrap: wrap;
  gap: 8px;
}
.toolbar-left {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.tab-n {
  margin-left: 4px;
  opacity: 0.75;
  font-variant-numeric: tabular-nums;
}
.muted {
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.hint-cell {
  color: var(--el-color-warning-dark-2);
  font-size: 12px;
}
.erp-page-body {
  min-height: 360px;
}
</style>
