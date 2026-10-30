<template>
  <div class="scan-pick-panel" v-loading="loading">
    <p v-if="hint" class="hint">{{ hint }}</p>
    <el-radio-group
      v-if="!lockGroup"
      v-model="group"
      size="small"
      style="margin-bottom: 12px"
      @change="onGroupChange"
    >
      <el-radio-button value="SMT">SMT</el-radio-button>
      <el-radio-button value="DIP">DIP</el-radio-button>
      <el-radio-button value="ASSY">组装</el-radio-button>
    </el-radio-group>
    <el-tag v-else type="info" size="small" style="margin-bottom: 12px">
      {{ groupLabel }}
    </el-tag>

    <h3 v-if="!autoOpened" class="sub">① 扫工单码</h3>
    <BarcodeScanInput
      v-if="!autoOpened"
      placeholder="扫工单码 WO:加工单号"
      :loading="loading"
      @scan="onWoScan"
    />
    <div v-if="pick?.wo" class="wo-box">
      <el-tag type="success" size="small">{{ pick.mount_group_label || groupLabel }}</el-tag>
      <span>{{ pick.wo.wo_no || pick.wo.wo_barcode }}</span>
      <span class="muted">{{ pick.wo.product_model || '' }}</span>
      <span v-if="pick.doc_no" class="muted">发料单 {{ pick.doc_no }}</span>
      <span v-if="pick.line_wh_name" class="muted">→ {{ pick.line_wh_name }}</span>
    </div>
    <div v-if="needGroups.length" class="wo-box">
      <span>本工单有多张已审核发料单，请选工艺段：</span>
      <el-button
        v-for="g in needGroups"
        :key="g.doc_id"
        size="small"
        type="primary"
        plain
        @click="openGroup(g)"
      >
        {{ g.mount_group_label }} · {{ g.doc_no }}
      </el-button>
    </div>

    <template v-if="pick && pick.pick_id">
      <div class="sub-row">
        <h3 class="sub">{{ autoOpened ? '①' : '②' }} 扫物料批次码或料号（防错料）</h3>
        <el-button size="small" :disabled="!(pick.lines || []).length" @click="exportPickLines">
          导出明细
        </el-button>
      </div>
      <el-alert
        v-if="allowOver"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 8px"
        title="SMT 可整盘超发：数量填 0 再扫批次=按盘剩余整盘发出；也可手改数量（可大于计划）。多出进线边仓。"
      />
      <el-table :data="pick.lines" border size="small" highlight-current-row @current-change="onRow">
        <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" />
        <el-table-column prop="material_code" label="应发料号" min-width="130" show-overflow-tooltip />
        <el-table-column prop="material_name" label="名称" min-width="100" show-overflow-tooltip />
        <el-table-column prop="spec" label="规格" min-width="120" show-overflow-tooltip>
          <template #default="{ row }">{{ row.spec || '—' }}</template>
        </el-table-column>
        <el-table-column prop="need_qty" label="计划" width="80" align="right" />
        <el-table-column prop="picked_qty" label="已扫" width="80" align="right">
          <template #default="{ row }">
            <span :class="{ 'over-wh': isOverWh(row) }">{{ row.picked_qty ?? 0 }}</span>
          </template>
        </el-table-column>
        <el-table-column label="主仓结存" width="88" align="right">
          <template #default="{ row }">
            <span :title="whTip(row)">{{ fmtLs(row.wh_qty) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="SMT边" width="78" align="right" :class-name="lsColClass('SMT')">
          <template #default="{ row }">
            <span :class="{ 'ls-cur': group === 'SMT', muted: !(Number(row.ls_smt_qty) > 0) }">
              {{ fmtLs(row.ls_smt_qty) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="DIP边" width="78" align="right" :class-name="lsColClass('DIP')">
          <template #default="{ row }">
            <span :class="{ 'ls-cur': group === 'DIP', muted: !(Number(row.ls_dip_qty) > 0) }">
              {{ fmtLs(row.ls_dip_qty) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="组装边" width="78" align="right" :class-name="lsColClass('ASSY')">
          <template #default="{ row }">
            <span :class="{ 'ls-cur': group === 'ASSY', muted: !(Number(row.ls_assy_qty) > 0) }">
              {{ fmtLs(row.ls_assy_qty) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column v-if="allowOver" label="超发" width="68" align="right">
          <template #default="{ row }">
            <span v-if="overOf(row) > 0">{{ overOf(row) }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="88" align="center" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="Number(row.picked_qty) > 0"
              link
              type="warning"
              size="small"
              :loading="loading"
              @click="onUnpickLine(row)"
            >
              退回已扫
            </el-button>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
      </el-table>
      <p class="hint" style="margin: 6px 0 0">线边结存=各部门线边仓该料合计（含按客户/订单分仓）；当前工艺段列加粗。</p>
      <p v-if="curLine" class="pending">
        当前行：{{ curLine.material_code }} · 不选行也可直接扫，系统按料号匹配
      </p>
      <BarcodeScanInput placeholder="扫物料批次码 / 料号" :loading="loading" @scan="onLotScan" />
      <el-form inline size="small" style="margin-top: 8px">
        <el-form-item :label="allowOver ? '本次数量(0=整盘)' : '本次数量'">
          <el-input-number v-model="pickQty" :min="allowOver ? 0 : 0.001" :precision="4" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="loading" :disabled="!pickedAny" @click="onComplete">
            确认调入{{ pick.line_wh_name || '线边仓' }}
          </el-button>
          <el-button :loading="loading" :disabled="!pickedAny" @click="onUnpickAll">全部退回已扫</el-button>
        </el-form-item>
      </el-form>
    </template>
    <el-alert v-if="msg" :type="msgType" :title="msg" show-icon :closable="false" style="margin-top: 12px" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import BarcodeScanInput from '@/components/scan/BarcodeScanInput.vue'
import { scanPickByWo, scanPickComplete, scanPickLine, scanPickUnpick } from '@/api/scan'
import { downloadExcel } from '@/utils/exportExcel'

type PickLine = {
  line_id: number
  material_code: string
  material_name?: string
  spec?: string
  unit?: string
  need_qty: number
  picked_qty: number
  expected_material_code: string
  ls_smt_qty?: number
  ls_dip_qty?: number
  ls_assy_qty?: number
  wh_qty?: number
  wh_locked?: number
  wh_avail?: number
}

type PickDoc = {
  pick_id: number
  need_group?: boolean
  groups?: Array<{ doc_id: number; doc_no: string; mount_group: string; mount_group_label: string }>
  doc_no?: string
  mount_group?: string
  mount_group_label?: string
  allow_over_issue?: boolean
  soft_lock_for_so?: boolean
  line_wh_name?: string
  wo?: { wo_id?: number; wo_barcode?: string; wo_no?: string; product_model?: string }
  lines: PickLine[]
}

const props = withDefaults(
  defineProps<{
    mountGroup?: string
    lockGroup?: boolean
    woId?: number
    woBarcode?: string
    docId?: number
    hint?: string
    autoOpen?: boolean
  }>(),
  {
    mountGroup: 'SMT',
    lockGroup: false,
    woId: 0,
    woBarcode: '',
    docId: 0,
    hint: '',
    autoOpen: false,
  },
)

const emit = defineEmits<{
  completed: []
  opened: []
}>()

const loading = ref(false)
const msg = ref('')
const msgType = ref<'success' | 'error' | 'warning'>('success')
const group = ref(normalizeGroup(props.mountGroup))
const pick = ref<PickDoc | null>(null)
const curLine = ref<PickLine | null>(null)
const pickQty = ref(1)
const autoOpened = ref(false)

const needGroups = computed(() => pick.value?.groups || [])
const pickedAny = computed(() => (pick.value?.lines || []).some((l) => Number(l.picked_qty) > 0))
const groupLabel = computed(() => (group.value === 'ASSY' ? '组装' : group.value))
const allowOver = computed(() => {
  if (pick.value?.allow_over_issue) return true
  const g = String(pick.value?.mount_group || group.value || '').toUpperCase()
  return g === 'SMT'
})

function normalizeGroup(g?: string) {
  const u = String(g || 'SMT').toUpperCase()
  if (u === 'DIP') return 'DIP'
  if (u === 'ASSY' || u.includes('组装')) return 'ASSY'
  return 'SMT'
}

function remainOf(row: PickLine) {
  return Math.max(0.001, Number(row.need_qty) - Number(row.picked_qty) || 0.001)
}

function overOf(row: PickLine) {
  return Math.max(0, Math.round((Number(row.picked_qty) - Number(row.need_qty)) * 10000) / 10000)
}

function fmtLs(v?: number) {
  const n = Number(v || 0)
  if (!(n > 0)) return '—'
  return Number.isInteger(n) ? String(n) : String(Math.round(n * 10000) / 10000)
}

function isOverWh(row: PickLine) {
  // 本单软锁：可用可能为 0，但仍可按结存发（锁量留给本单）
  if (row.wh_qty == null) return false
  const picked = Number(row.picked_qty || 0)
  const wh = Number(row.wh_qty)
  return picked > wh + 1e-9
}

function whTip(row: PickLine) {
  const locked = Number(row.wh_locked || 0)
  const avail = Number(row.wh_avail || 0)
  if (pick.value?.soft_lock_for_so && locked > 0) {
    return `结存 ${fmtLs(row.wh_qty)} · 本单已锁 ${fmtLs(locked)} · 可用 ${fmtLs(avail)}（锁料不扣结存，本单可发至结存）`
  }
  if (locked > 0) return `结存 ${fmtLs(row.wh_qty)} · 已锁 ${fmtLs(locked)} · 可用 ${fmtLs(avail)}（锁定不扣结存）`
  return `结存 ${fmtLs(row.wh_qty)} · 可用 ${fmtLs(avail)}`
}

function lsColClass(which: 'SMT' | 'DIP' | 'ASSY') {
  return group.value === which ? 'ls-col-cur' : ''
}

function exportPickLines() {
  const doc = pick.value
  const lines = doc?.lines || []
  if (!doc || !lines.length) {
    ElMessage.warning('没有可导出的明细')
    return
  }
  const g = doc.mount_group_label || groupLabel.value
  const stamp = (() => {
    const d = new Date()
    const p = (n: number) => String(n).padStart(2, '0')
    return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`
  })()
  const headers = [
    '序号',
    '工艺段',
    '发料单号',
    '工单号',
    '目标线边仓',
    '应发料号',
    '名称',
    '规格',
    '单位',
    '计划',
    '已扫',
    '超发',
    'SMT边结存',
    'DIP边结存',
    '组装边结存',
  ]
  downloadExcel(
    `扫码发出_${g}_${doc.doc_no || doc.wo?.wo_no || ''}_${stamp}`,
    headers,
    lines.map((ln, i) => [
      i + 1,
      g,
      doc.doc_no || '',
      String(doc.wo?.wo_no || doc.wo?.wo_barcode || ''),
      doc.line_wh_name || '',
      ln.material_code || '',
      ln.material_name || '',
      ln.spec || '',
      ln.unit || 'PCS',
      Number(ln.need_qty) || 0,
      Number(ln.picked_qty) || 0,
      overOf(ln),
      Number(ln.ls_smt_qty) || 0,
      Number(ln.ls_dip_qty) || 0,
      Number(ln.ls_assy_qty) || 0,
    ]),
    `${g}发料`.slice(0, 31),
  )
  ElMessage.success(`已导出 ${lines.length} 行`)
}

function defaultQty(row: PickLine | null) {
  if (!row) return allowOver.value ? 0 : 1
  // SMT：默认 0 = 扫批次整盘；DIP/组装：默认还能发
  if (allowOver.value) return 0
  return remainOf(row)
}

async function openPick(params: { wo_barcode?: string; wo_id?: number; doc_id?: number; mount_group?: string }) {
  loading.value = true
  msg.value = ''
  try {
    const res = await scanPickByWo({
      wo_barcode: params.wo_barcode,
      wo_id: params.wo_id,
      doc_id: params.doc_id,
      mount_group: params.mount_group || group.value,
    })
    pick.value = res
    if (res.mount_group) group.value = normalizeGroup(res.mount_group)
    curLine.value = res.lines[0] || null
    if (curLine.value) pickQty.value = defaultQty(curLine.value)
    if (res.need_group) {
      msgType.value = 'warning'
      msg.value = '请选择 SMT / DIP / 组装'
    } else {
      emit('opened')
      ElMessage.success(`已打开${res.mount_group_label || ''}发料单，请扫物料`)
    }
  } catch (e) {
    msgType.value = 'error'
    msg.value = e instanceof Error ? e.message : '打开失败'
    pick.value = null
  } finally {
    loading.value = false
  }
}

async function tryAutoOpen() {
  const docId = Number(props.docId || 0)
  const woId = Number(props.woId || 0)
  const wo = String(props.woBarcode || '').trim()
  group.value = normalizeGroup(props.mountGroup)
  if (docId > 0) {
    autoOpened.value = true
    await openPick({ doc_id: docId, mount_group: group.value })
  } else if (woId > 0) {
    autoOpened.value = true
    await openPick({ wo_id: woId, mount_group: group.value })
  } else if (wo) {
    autoOpened.value = true
    await openPick({ wo_barcode: wo, mount_group: group.value })
  } else {
    autoOpened.value = false
  }
}

async function onWoScan(code: string) {
  await openPick({ wo_barcode: code, mount_group: group.value })
}

function onGroupChange() {
  const wo = String(pick.value?.wo?.wo_barcode || pick.value?.wo?.wo_no || '')
  const woId = Number(pick.value?.wo?.wo_id || 0)
  if (woId > 0) void openPick({ wo_id: woId, mount_group: group.value })
  else if (wo) void openPick({ wo_barcode: wo, mount_group: group.value })
}

function openGroup(g: { doc_id: number; mount_group: string }) {
  group.value = normalizeGroup(g.mount_group)
  void openPick({ doc_id: g.doc_id, mount_group: group.value })
}

function onRow(row: PickLine | null) {
  curLine.value = row
  if (row) pickQty.value = defaultQty(row)
}

async function onLotScan(code: string) {
  if (!pick.value?.pick_id) return
  // 前端先拦：本次+已扫 > 主仓结存 → 库存不足（后端仍会再校验）
  const preLine = curLine.value
  if (preLine && preLine.wh_qty != null) {
    const already = Number(preLine.picked_qty || 0)
    let add = Number(pickQty.value) || 0
    // SMT 数量填 0 表示整盘，前端无法知盘数，交给后端；有正数则先校验
    if (add > 1e-9) {
      const will = Math.round((already + add) * 10000) / 10000
      const cap = Number(preLine.wh_qty)
      if (will > cap + 1e-9) {
        msgType.value = 'error'
        msg.value = `${preLine.material_code} 库存不足：结存 ${cap}，已扫 ${already}，本次 ${add}（合计 ${will}）`
        ElMessage.error('库存不足')
        return
      }
    }
  }
  loading.value = true
  try {
    const res = await scanPickLine({
      pick_id: pick.value.pick_id,
      line_id: curLine.value?.line_id || 0,
      lot_barcode: code,
      qty: Number(pickQty.value) || 0,
    })
    if (!res.match_ok) {
      msgType.value = 'error'
      msg.value = res.message || '错料'
      return
    }
    msgType.value = 'success'
    msg.value = res.message || '已扫'
    const lid = Number(res.line_id || curLine.value?.line_id || 0)
    const line = (pick.value.lines || []).find((l) => l.line_id === lid) || curLine.value
    if (line) {
      line.picked_qty = Number(res.picked_qty ?? line.picked_qty)
      curLine.value = line
      pickQty.value = defaultQty(line)
    }
  } catch (e) {
    msgType.value = 'error'
    msg.value = e instanceof Error ? e.message : '拣料失败'
  } finally {
    loading.value = false
  }
}

async function applyUnpickResult(res: {
  message?: string
  lines?: Array<{ line_id: number; material_code: string; need_qty: number; picked_qty: number }>
}) {
  msgType.value = 'success'
  msg.value = res.message || '已退回已扫'
  ElMessage.success(msg.value)
  if (!pick.value) return
  const byId = new Map((res.lines || []).map((l) => [l.line_id, l]))
  for (const line of pick.value.lines || []) {
    const hit = byId.get(line.line_id)
    if (hit) line.picked_qty = Number(hit.picked_qty || 0)
  }
  if (curLine.value) {
    const hit = byId.get(curLine.value.line_id)
    if (hit) curLine.value.picked_qty = Number(hit.picked_qty || 0)
    pickQty.value = defaultQty(curLine.value)
  }
}

async function onUnpickLine(row: PickLine) {
  if (!pick.value?.pick_id || Number(row.picked_qty) <= 0) return
  try {
    await ElMessageBox.confirm(
      `退回 ${row.material_code} 已扫 ${row.picked_qty}？批次剩余会加回，可重新扫。`,
      '退回已扫',
      { type: 'warning', confirmButtonText: '退回', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  loading.value = true
  try {
    const res = await scanPickUnpick(pick.value.pick_id, row.line_id)
    await applyUnpickResult(res)
  } catch (e) {
    msgType.value = 'error'
    msg.value = e instanceof Error ? e.message : '退回失败'
  } finally {
    loading.value = false
  }
}

async function onUnpickAll() {
  if (!pick.value?.pick_id || !pickedAny.value) return
  try {
    await ElMessageBox.confirm(
      '退回本单全部已扫数量？批次剩余会加回，可重新扫。',
      '全部退回已扫',
      { type: 'warning', confirmButtonText: '全部退回', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  loading.value = true
  try {
    const res = await scanPickUnpick(pick.value.pick_id, 0)
    await applyUnpickResult(res)
  } catch (e) {
    msgType.value = 'error'
    msg.value = e instanceof Error ? e.message : '退回失败'
  } finally {
    loading.value = false
  }
}

async function onComplete() {
  if (!pick.value?.pick_id) return
  const overWh = (pick.value.lines || []).filter((l) => isOverWh(l))
  if (overWh.length) {
    const detail = overWh
      .slice(0, 8)
      .map((l) => `${l.material_code} 已扫 ${l.picked_qty} > 结存 ${l.wh_qty ?? 0}`)
      .join('\n')
    msgType.value = 'error'
    msg.value = `有 ${overWh.length} 行已扫超过主仓结存，无法调入线边仓。本单锁料可发但不超结存。请先「退回已扫」再按不超过结存的数量重扫。\n${detail}`
    ElMessage.error('已扫超过主仓结存，无法调入')
    return
  }
  try {
    const overLines = (pick.value.lines || []).filter((l) => overOf(l) > 0)
    const overTip =
      overLines.length > 0
        ? `\n其中 ${overLines.length} 行超计划（SMT 整盘），多出进线边仓；仍不能超过主仓结存。`
        : ''
    const lockTip = pick.value.soft_lock_for_so
      ? '\n本单已锁帐：锁量留给本单发，主仓按结存扣账。'
      : ''
    await ElMessageBox.confirm(
      `按已扫数量调入${pick.value.line_wh_name || '线边仓'}？主仓扣结存、线边增加。未扫的行实发为 0。${lockTip}${overTip}`,
      '确认调拨发料',
      { type: 'warning', confirmButtonText: '确认调入', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  loading.value = true
  try {
    const res = await scanPickComplete(pick.value.pick_id)
    msgType.value = 'success'
    msg.value = res.message || '已调入线边仓'
    ElMessage.success(msg.value)
    pick.value = null
    curLine.value = null
    emit('completed')
  } catch (e) {
    msgType.value = 'error'
    msg.value = e instanceof Error ? e.message : '确认失败'
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  if (props.autoOpen) void tryAutoOpen()
})

watch(
  () => [props.mountGroup, props.woId, props.woBarcode, props.docId, props.autoOpen] as const,
  () => {
    if (props.autoOpen) void tryAutoOpen()
  },
)
</script>

<style scoped>
.hint {
  margin: 0 0 10px;
  color: var(--erp-text-muted);
  font-size: 13px;
}
.sub {
  margin: 16px 0 8px;
  font-size: 14px;
}
.sub-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.sub-row .sub {
  margin: 12px 0;
}
.wo-box {
  margin: 12px 0;
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
}
.pending {
  margin: 10px 0;
  font-weight: 600;
  color: #b88230;
}
.muted {
  color: #94a3b8;
}
.ls-cur {
  font-weight: 700;
  color: #1d4ed8;
}
:deep(.ls-col-cur) {
  background: #eff6ff;
}
.over-wh {
  color: #dc2626;
  font-weight: 700;
}
</style>
