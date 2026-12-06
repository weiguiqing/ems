<template>
  <KgwListPage
    :loading="loading"
    :total="mode === 'stock' ? rows.length : recvFiltered.length"
    :show-search="false"
    @refresh="load"
  >
    <template #filters>
      <el-radio-group v-model="mode" size="small" @change="onModeChange">
        <el-radio-button value="stock">结存明细</el-radio-button>
        <el-radio-button value="receive">线边领料</el-radio-button>
      </el-radio-group>
      <el-radio-group v-model="bin" size="small" class="ls-bin" @change="onBinChange">
        <el-radio-button v-for="b in bins" :key="b.code" :value="b.code">{{
          b.process_label || b.name
        }}</el-radio-button>
      </el-radio-group>
      <el-input
        v-model="q"
        clearable
        size="small"
        class="ls-search"
        :placeholder="mode === 'stock' ? '料号 / 名称 / 成品' : '单号 / 工单 / 料号'"
        @keyup.enter="load"
        @clear="load"
      />
      <template v-if="mode === 'stock'">
        <el-input
          v-model="customerCode"
          clearable
          size="small"
          placeholder="客户码"
          style="width: 110px"
          @keyup.enter="load"
          @clear="load"
        />
        <el-input
          v-model="soNo"
          clearable
          size="small"
          placeholder="订单号"
          style="width: 140px"
          @keyup.enter="load"
          @clear="load"
        />
      </template>
      <el-radio-group v-else v-model="recvFilter" size="small" @change="noop">
        <el-radio-button value="pending">待领出</el-radio-button>
        <el-radio-button value="done">已领出</el-radio-button>
        <el-radio-button value="all">全部</el-radio-button>
      </el-radio-group>
      <el-button size="small" type="primary" plain @click="load">查询</el-button>
    </template>
    <template #extra-actions>
      <span v-if="mode === 'stock'" class="hint">{{ binLabel(bin) }} · {{ rows.length }} 行</span>
      <span v-else class="hint">调入后点「确认领出」；超发留线边，欠发等下批</span>
      <template v-if="mode === 'stock'">
        <el-button size="small" :loading="exporting" :disabled="!rows.length" @click="exportCurrent">
          导出当前
        </el-button>
        <el-dropdown trigger="click" :disabled="exporting" @command="onExportBin">
          <el-button size="small" :loading="exporting">
            按仓导出 <el-icon class="el-icon--right"><ArrowDown /></el-icon>
          </el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="LS-SMT">导出 SMT 线边仓</el-dropdown-item>
              <el-dropdown-item command="LS-DIP">导出 DIP 线边仓</el-dropdown-item>
              <el-dropdown-item command="LS-ASSY">导出组装线边仓</el-dropdown-item>
              <el-dropdown-item divided command="ALL">三仓分表一并导出</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </template>
    </template>

    <!-- 结存：空态用表 empty-text，避免被 height:100% 挡住 -->
    <el-table
      v-if="mode === 'stock'"
      v-loading="loading"
      :data="groupedRows"
      border
      stripe
      size="small"
      height="100%"
      :span-method="spanMethod"
      empty-text="本仓暂无结存。发料入线边后按工序×客户×订单分仓显示。"
    >
      <el-table-column prop="process_label" label="工序" width="80" />
      <el-table-column prop="customer_code" label="客户" width="100" show-overflow-tooltip>
        <template #default="{ row }">{{ row.customer_code || '—' }}</template>
      </el-table-column>
      <el-table-column prop="so_no" label="订单" width="140" show-overflow-tooltip>
        <template #default="{ row }">{{ row.so_no || '未分单' }}</template>
      </el-table-column>
      <el-table-column label="成品/PCBA" min-width="160" show-overflow-tooltip>
        <template #default="{ row }">{{ row.pcba_label || row.pcba_code || '—' }}</template>
      </el-table-column>
      <el-table-column prop="material_code" label="物料编码" width="160" show-overflow-tooltip />
      <el-table-column prop="material_name" label="名称" min-width="160" show-overflow-tooltip />
      <el-table-column prop="spec" label="规格" min-width="120" show-overflow-tooltip />
      <el-table-column prop="unit" label="单位" width="70" />
      <el-table-column prop="qty" label="结存" width="100" align="right" />
    </el-table>

    <!-- 线边领料 -->
    <el-table
      v-if="mode === 'receive'"
      v-loading="loading"
      :data="recvFiltered"
      border
      stripe
      size="small"
      height="100%"
      highlight-current-row
      row-key="id"
      :expand-row-keys="expandedKeys"
      empty-text="暂无待领出调拨单；仓库调入线边后会出现在这里"
      @expand-change="onExpandChange"
    >
      <el-table-column type="expand" width="46">
        <template #default="{ row }">
          <div class="expand">
            <div class="bar">
              <span>销售单 {{ row.source_so_no || '—' }}</span>
              <span>客户 {{ row.customer_name || row.customer_code || '—' }}</span>
              <span>成品 {{ row.pcba_code || '—' }} {{ row.pcba_name || '' }}</span>
              <span>线边仓 {{ row.line_wh_name || '—' }}</span>
            </div>
            <el-table :data="row.lines || []" border size="small" max-height="360">
              <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" />
              <el-table-column prop="material_code" label="料号" width="150" show-overflow-tooltip />
              <el-table-column prop="material_name" label="名称" min-width="120" show-overflow-tooltip />
              <el-table-column prop="spec" label="规格" min-width="140" show-overflow-tooltip>
                <template #default="{ row: ln }">{{ ln.spec || '—' }}</template>
              </el-table-column>
              <el-table-column prop="unit" label="单位" width="56" />
              <el-table-column label="计划(=领出)" width="110" align="right">
                <template #default="{ row: ln }">
                  <b>{{ ln.qty ?? 0 }}</b>
                </template>
              </el-table-column>
              <el-table-column label="实发(线边)" width="100" align="right">
                <template #default="{ row: ln }">{{ ln.received_qty ?? 0 }}</template>
              </el-table-column>
            </el-table>
          </div>
        </template>
      </el-table-column>
      <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" />
      <el-table-column prop="doc_no" label="发料单号" width="140" show-overflow-tooltip />
      <el-table-column prop="mo_no" label="工单" width="140" show-overflow-tooltip />
      <el-table-column prop="source_so_no" label="销售单" width="130" show-overflow-tooltip />
      <el-table-column prop="pcba_code" label="成品/PCBA" width="140" show-overflow-tooltip />
      <el-table-column label="工艺段" width="80">
        <template #default="{ row }">{{ row.mount_group_label || '—' }}</template>
      </el-table-column>
      <el-table-column label="线边仓" width="110" show-overflow-tooltip>
        <template #default="{ row }">{{ row.line_wh_name || '—' }}</template>
      </el-table-column>
      <el-table-column label="物料行" width="72" align="right">
        <template #default="{ row }">{{ (row.lines || []).length }}</template>
      </el-table-column>
      <el-table-column label="计划合计" width="88" align="right">
        <template #default="{ row }">{{ planSum(row) }}</template>
      </el-table-column>
      <el-table-column label="实发合计" width="88" align="right">
        <template #default="{ row }">{{ issuedSum(row) }}</template>
      </el-table-column>
      <el-table-column label="状态" width="100">
        <template #default="{ row }">
          <el-tag :type="row.dept_received ? 'success' : 'warning'" size="small">
            {{ row.dept_received ? '已领出' : '待领出' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="领出人" width="100" show-overflow-tooltip>
        <template #default="{ row }">{{ row.dept_received_by || '—' }}</template>
      </el-table-column>
      <el-table-column label="领出时间" width="160">
        <template #default="{ row }">{{ fmtTime(row.dept_received_at) }}</template>
      </el-table-column>
      <el-table-column v-if="canOps" label="操作" width="200" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="toggleExpand(row)">明细</el-button>
          <el-button
            v-if="!row.dept_received && canReceive"
            link
            type="success"
            size="small"
            :loading="actingId === row.id"
            @click="onReceive(row)"
          >
            确认领出
          </el-button>
          <el-button
            v-if="row.dept_received && canReceive"
            link
            type="info"
            size="small"
            :loading="actingId === row.id"
            @click="onUnreceive(row)"
          >
            撤销领出
          </el-button>
        </template>
      </el-table-column>
    </el-table>
  </KgwListPage>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { TableColumnCtx } from 'element-plus'
import { ArrowDown } from '@element-plus/icons-vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import { fetchLineSideStock } from '@/api/warehouse'
import {
  deptReceiveMaterialDoc,
  deptUnreceiveMaterialDoc,
  fetchMaterialDocs,
  type MaterialDoc,
} from '@/api/production'
import { downloadExcel, downloadExcelSheets } from '@/utils/exportExcel'
import { fmtDateTimeLocal } from '@/utils/format'
import { usePageReload } from '@/composables/usePageReload'
import { usePerms } from '@/composables/usePerms'
import { useRoute, useRouter } from 'vue-router'
const { canOps } = usePagePerms('stock-lineside')


type LineSideRow = {
  id: number
  bin: string
  bin_name: string
  process_label: string
  customer_code: string
  so_no: string
  slot_label: string
  pcba_code?: string
  pcba_name?: string
  pcba_label?: string
  material_code: string
  material_name: string
  spec: string
  unit: string
  qty: number
  _procSpan?: number
  _custSpan?: number
  _soSpan?: number
}

const route = useRoute()
const router = useRouter()
const { can } = usePerms()

const mode = ref<'stock' | 'receive'>(
  String(route.query.tab || '').toLowerCase() === 'receive' ? 'receive' : 'stock',
)
const loading = ref(false)
const exporting = ref(false)
const actingId = ref(0)
const q = ref('')
// 默认进 SMT 单仓；URL ?bin= 可指定 DIP/ASSY
const bin = ref(normalizeBin(String(route.query.bin || '')) || 'LS-SMT')
const customerCode = ref(String(route.query.customer_code || route.query.customer || ''))
const soNo = ref(String(route.query.so_no || ''))
const bins = ref<Array<{ code: string; name: string; process_label?: string }>>([
  { code: 'LS-SMT', name: 'SMT线边仓', process_label: 'SMT' },
  { code: 'LS-DIP', name: 'DIP线边仓', process_label: 'DIP' },
  { code: 'LS-ASSY', name: '组装线边仓', process_label: '组装' },
])
const rows = ref<LineSideRow[]>([])
const recvDocs = ref<MaterialDoc[]>([])
const recvFilter = ref<'pending' | 'done' | 'all'>('pending')
const expandedKeys = ref<number[]>([])

const canReceive = computed(
  () =>
    can('prd-line-receive', 'edit') ||
    can('prd-process', 'edit') ||
    can('prd-pick', 'edit') ||
    can('stock-lineside', 'edit'),
)

const mountGroup = computed(() => {
  if (bin.value === 'LS-DIP') return 'DIP'
  if (bin.value === 'LS-ASSY') return 'ASSY'
  if (bin.value === 'LS-SMT') return 'SMT'
  return ''
})

const recvFiltered = computed(() => {
  let list = recvDocs.value.filter(
    (r) => r.status === 'confirmed' && (r.kind === 'issue' || r.kind === 'supplement'),
  )
  if (mountGroup.value) {
    list = list.filter((r) => String(r.mount_group || '').toUpperCase() === mountGroup.value)
  }
  if (recvFilter.value === 'pending') list = list.filter((r) => !r.dept_received)
  if (recvFilter.value === 'done') list = list.filter((r) => !!r.dept_received)
  const kw = q.value.trim().toLowerCase()
  if (kw) {
    list = list.filter((r) => {
      const blob = [
        r.doc_no,
        r.mo_no,
        r.source_so_no,
        r.pcba_code,
        r.pcba_name,
        r.customer_code,
        r.customer_name,
        ...(r.lines || []).flatMap((ln) => [ln.material_code, ln.material_name, ln.spec]),
      ]
        .join(' ')
        .toLowerCase()
      return blob.includes(kw)
    })
  }
  return list
})

const EXPORT_HEADERS = ['工序', '客户', '订单', '成品/PCBA', '物料编码', '名称', '规格', '单位', '结存']

function noop() {}

function normalizeBin(raw: string) {
  const u = (raw || '').trim().toUpperCase()
  if (u === 'SMT' || u === 'LS-SMT') return 'LS-SMT'
  if (u === 'DIP' || u === 'LS-DIP') return 'LS-DIP'
  if (u === 'ASSY' || u === 'LS-ASSY' || u.includes('组装')) return 'LS-ASSY'
  if (['LS-SMT', 'LS-DIP', 'LS-ASSY'].includes(u)) return u
  // 空/未知：由调用方回落默认 SMT，不再提供「全部工序」
  return ''
}

function groupToBin(g: string) {
  const u = (g || '').toUpperCase()
  if (u === 'DIP') return 'LS-DIP'
  if (u === 'ASSY') return 'LS-ASSY'
  if (u === 'SMT') return 'LS-SMT'
  return ''
}

function stamp() {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`
}

function toExportRows(list: LineSideRow[]) {
  return list.map((r) => [
    r.process_label || r.bin_name || r.bin || '',
    r.customer_code || '',
    r.so_no || '未分单',
    r.pcba_label || r.pcba_code || '',
    r.material_code || '',
    r.material_name || '',
    r.spec || '',
    r.unit || 'PCS',
    Number(r.qty) || 0,
  ])
}

function binLabel(code: string) {
  const hit = bins.value.find((b) => b.code === code)
  return hit?.process_label || hit?.name || code
}

function planSum(row: MaterialDoc) {
  return (row.lines || []).reduce((s, ln) => s + Number(ln.qty ?? 0), 0)
}

function issuedSum(row: MaterialDoc) {
  return (row.lines || []).reduce((s, ln) => s + Number(ln.received_qty ?? 0), 0)
}

function fmtTime(v?: string | null) {
  return fmtDateTimeLocal(v)
}

function syncQuery() {
  const query: Record<string, string> = {}
  if (mode.value === 'receive') query.tab = 'receive'
  if (bin.value) query.bin = bin.value
  if (mode.value === 'stock') {
    if (customerCode.value) query.customer_code = customerCode.value
    if (soNo.value) query.so_no = soNo.value
  }
  const docId = Number(route.query.doc_id || 0)
  if (mode.value === 'receive' && docId > 0) query.doc_id = String(docId)
  void router.replace({ path: '/warehouse/line-side', query })
}

function onModeChange() {
  expandedKeys.value = []
  syncQuery()
  void load()
}

function onBinChange() {
  expandedKeys.value = []
  syncQuery()
  void load()
}

function onExpandChange(_row: MaterialDoc, expanded: MaterialDoc[]) {
  expandedKeys.value = expanded.map((r) => r.id)
}

function toggleExpand(row: MaterialDoc) {
  if (expandedKeys.value.includes(row.id)) {
    expandedKeys.value = expandedKeys.value.filter((id) => id !== row.id)
  } else {
    expandedKeys.value = [...expandedKeys.value, row.id]
  }
}

function exportCurrent() {
  if (!rows.value.length) {
    ElMessage.warning('没有可导出的数据')
    return
  }
  const label = bin.value ? binLabel(bin.value) : '全部工序'
  downloadExcel(
    `线边仓_${label}_${stamp()}`,
    EXPORT_HEADERS,
    toExportRows(rows.value),
    label.slice(0, 31),
  )
  ElMessage.success(`已导出 ${rows.value.length} 行（${label}）`)
}

async function fetchBinItems(binCode: string) {
  const res = await fetchLineSideStock({
    bin: binCode,
    q: q.value,
    customer_code: customerCode.value,
    so_no: soNo.value,
  })
  const items = (res.items || []) as LineSideRow[]
  items.sort((a, b) => {
    const pa = `${a.process_label}|${a.customer_code}|${a.so_no}|${a.material_code}`
    const pb = `${b.process_label}|${b.customer_code}|${b.so_no}|${b.material_code}`
    return pa.localeCompare(pb, 'zh')
  })
  return items
}

async function onExportBin(cmd: string) {
  exporting.value = true
  try {
    if (cmd === 'ALL') {
      const codes = ['LS-SMT', 'LS-DIP', 'LS-ASSY'] as const
      const sheets = []
      let total = 0
      for (const code of codes) {
        const items = await fetchBinItems(code)
        total += items.length
        sheets.push({
          name: binLabel(code).slice(0, 31),
          headers: EXPORT_HEADERS,
          rows: toExportRows(items),
        })
      }
      if (!total) {
        ElMessage.warning('三个线边仓都没有结存可导出')
        return
      }
      downloadExcelSheets(`线边仓_SMT_DIP_组装_${stamp()}`, sheets)
      ElMessage.success(`已导出三仓合计 ${total} 行`)
      return
    }
    const items = await fetchBinItems(cmd)
    if (!items.length) {
      ElMessage.warning(`${binLabel(cmd)} 暂无结存`)
      return
    }
    downloadExcel(
      `线边仓_${binLabel(cmd)}_${stamp()}`,
      EXPORT_HEADERS,
      toExportRows(items),
      binLabel(cmd).slice(0, 31),
    )
    ElMessage.success(`已导出 ${items.length} 行（${binLabel(cmd)}）`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    exporting.value = false
  }
}

const groupedRows = computed(() => {
  // 浅拷贝行对象再写 span，避免在 computed 里 mutate 源 rows
  const list = rows.value.map((r) => ({ ...r, _procSpan: 1, _custSpan: 1, _soSpan: 1 }))
  let i = 0
  while (i < list.length) {
    const a = list[i]
    let j = i + 1
    while (j < list.length && list[j].process_label === a.process_label) j++
    a._procSpan = j - i
    for (let k = i + 1; k < j; k++) list[k]._procSpan = 0

    let p = i
    while (p < j) {
      const b = list[p]
      let q2 = p + 1
      while (
        q2 < j &&
        list[q2].customer_code === b.customer_code &&
        list[q2].process_label === b.process_label
      )
        q2++
      b._custSpan = q2 - p
      for (let k = p + 1; k < q2; k++) list[k]._custSpan = 0

      let r = p
      while (r < q2) {
        const c = list[r]
        let s = r + 1
        while (s < q2 && list[s].so_no === c.so_no && list[s].customer_code === c.customer_code) s++
        c._soSpan = s - r
        for (let k = r + 1; k < s; k++) list[k]._soSpan = 0
        r = s
      }
      p = q2
    }
    i = j
  }
  return list
})

function spanMethod(args: {
  row: LineSideRow
  column: TableColumnCtx<LineSideRow>
  rowIndex: number
  columnIndex: number
}) {
  const { row, columnIndex } = args
  if (columnIndex === 0) {
    const span = row._procSpan ?? 1
    return span ? { rowspan: span, colspan: 1 } : { rowspan: 0, colspan: 0 }
  }
  if (columnIndex === 1) {
    const span = row._custSpan ?? 1
    return span ? { rowspan: span, colspan: 1 } : { rowspan: 0, colspan: 0 }
  }
  if (columnIndex === 2) {
    const span = row._soSpan ?? 1
    return span ? { rowspan: span, colspan: 1 } : { rowspan: 0, colspan: 0 }
  }
  return { rowspan: 1, colspan: 1 }
}

async function loadStock() {
  const res = await fetchLineSideStock({
    bin: bin.value,
    q: q.value,
    customer_code: customerCode.value,
    so_no: soNo.value,
  })
  if (res.bins?.length) bins.value = res.bins
  const items = (res.items || []) as LineSideRow[]
  items.sort((a, b) => {
    const pa = `${a.process_label}|${a.customer_code}|${a.so_no}|${a.material_code}`
    const pb = `${b.process_label}|${b.customer_code}|${b.so_no}|${b.material_code}`
    return pa.localeCompare(pb, 'zh')
  })
  rows.value = items
}

async function loadReceive() {
  // 线边领料需要已入线边（confirmed）单据
  const res = await fetchMaterialDocs({ include_confirmed: true })
  recvDocs.value = (res.items || []).map((r) => ({
    ...r,
    dept_received: !!(r.dept_received || r.dept_received_at),
  }))
  const focusId = Number(route.query.doc_id || 0)
  if (focusId > 0) {
    expandedKeys.value = [focusId]
    const hit = recvDocs.value.find((r) => r.id === focusId)
    if (hit?.dept_received) recvFilter.value = 'done'
    else recvFilter.value = 'pending'
    if (!bin.value && hit?.mount_group) {
      bin.value = groupToBin(String(hit.mount_group))
    }
  }
}

async function load() {
  loading.value = true
  try {
    if (mode.value === 'stock') await loadStock()
    else await loadReceive()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function onReceive(row: MaterialDoc) {
  const g = row.mount_group_label || row.mount_group || '部门'
  const plan = planSum(row)
  const got = issuedSum(row)
  const out = Math.min(plan, got)
  try {
    await ElMessageBox.confirm(
      `确认从 ${g} 线边仓领出发料单 ${row.doc_no}？\n本单扣减 ${out}（计划 ${plan}、实发 ${got} 取小；超发留线边）。`,
      '线边领料',
      { type: 'warning', confirmButtonText: '确认领出', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  actingId.value = row.id
  try {
    const data = await deptReceiveMaterialDoc(row.id)
    ElMessage.success('已从线边仓领出')
    recvDocs.value = recvDocs.value.map((r) =>
      r.id === row.id ? { ...r, ...data, dept_received: true } : r,
    )
  } catch (e: any) {
    ElMessage.error(e?.message || '领出失败')
  } finally {
    actingId.value = 0
  }
}

async function onUnreceive(row: MaterialDoc) {
  try {
    await ElMessageBox.confirm(
      `撤销 ${row.doc_no} 的线边领出？数量将回补到线边仓，单据回到「待领出」。`,
      '撤销领出',
      { type: 'warning' },
    )
  } catch {
    return
  }
  actingId.value = row.id
  try {
    const data = await deptUnreceiveMaterialDoc(row.id)
    ElMessage.success('已撤销领出')
    recvDocs.value = recvDocs.value.map((r) =>
      r.id === row.id ? { ...r, ...data, dept_received: false } : r,
    )
  } catch (e: any) {
    ElMessage.error(e?.message || '撤销失败')
  } finally {
    actingId.value = 0
  }
}

watch(
  () => [route.query.tab, route.query.bin, route.query.doc_id, route.query.group],
  () => {
    const tab = String(route.query.tab || '').toLowerCase()
    if (tab === 'receive' || route.query.doc_id) mode.value = 'receive'
    else if (tab === 'stock') mode.value = 'stock'
    const fromGroup = groupToBin(String(route.query.group || ''))
    bin.value = normalizeBin(String(route.query.bin || fromGroup || '')) || 'LS-SMT'
    void load()
  },
)

usePageReload(load)
</script>

<style scoped>
.hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-right: 8px;
}
.ls-bin {
  margin-left: 12px;
}
.ls-search {
  width: 220px;
  margin-left: 8px;
}
.expand {
  padding: 8px 12px 12px 40px;
}
.bar {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
</style>
