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
        <div class="sub-actions">
          <el-button
            type="warning"
            size="small"
            :loading="oneClickLoading"
            :disabled="!pick.pick_id"
            @click="openOneClick"
          >
            一键调拨
          </el-button>
          <el-button size="small" :disabled="!(pick.lines || []).length" @click="exportPickLines">
            导出明细
          </el-button>
        </div>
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
        <el-table-column v-if="canOps" label="操作" width="88" align="center" fixed="right">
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

    <el-dialog
      v-model="oneClickOpen"
      :title="oneClickTitle"
      width="960px"
      destroy-on-close
      append-to-body
    >
      <template v-if="oneClickPreview">
        <el-alert
          v-if="oneClickPreview.issue_complete || oneClickPreview.summary.issue_complete"
          type="warning"
          :closable="false"
          show-icon
          title="本加工单物料已发齐（应领已满），无需再调拨。请关闭本单或反审后处理重复草稿。"
          style="margin-bottom: 10px"
        />
        <el-descriptions :column="3" size="small" border style="margin-bottom: 10px">
          <el-descriptions-item label="发料单">{{ oneClickPreview.doc_no }}</el-descriptions-item>
          <el-descriptions-item label="工艺段">{{ oneClickPreview.mount_group_label || groupLabel }}</el-descriptions-item>
          <el-descriptions-item label="目标线边仓">
            {{ oneClickPreview.line_wh_name || pick?.line_wh_name || '线边仓' }}
          </el-descriptions-item>
          <el-descriptions-item label="销售单">{{ oneClickPreview.source_so_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="客户">{{ oneClickPreview.customer_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="成品">{{ oneClickPreview.pcba_code || '—' }}</el-descriptions-item>
        </el-descriptions>
        <div class="one-click-sum">
          <span>行数 {{ oneClickPreview.summary.line_count }}</span>
          <span>计划合计 {{ oneClickPreview.summary.plan_qty }}</span>
          <span>建议调拨 {{ oneClickTransferTotal }}</span>
          <span v-if="oneClickPreview.summary.remain_blocked_count" class="warn">
            已发齐 {{ oneClickPreview.summary.remain_blocked_count }} 行
          </span>
          <span v-if="oneClickPreview.summary.short_count" class="warn">
            可发不足 {{ oneClickPreview.summary.short_count }} 行
          </span>
          <span v-if="oneClickPreview.allow_over" class="muted">SMT 可改大于计划（仍不得超过还能领与可发）</span>
          <span v-else class="muted">可发=本单锁+未锁；结存含他单占用，默认按可发调</span>
        </div>
        <el-table :data="oneClickLines" border size="small" max-height="420">
          <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" />
          <el-table-column prop="material_code" label="料号" width="130" show-overflow-tooltip />
          <el-table-column prop="material_name" label="名称" min-width="120" show-overflow-tooltip />
          <el-table-column prop="spec" label="规格" min-width="100" show-overflow-tooltip />
          <el-table-column prop="plan_qty" label="计划" width="80" align="right" />
          <el-table-column prop="remain_qty" label="还能领" width="80" align="right">
            <template #default="{ row }">
              <span :class="{ warn: Number(row.remain_qty) <= 0 && Number(row.plan_qty) > 0 }">
                {{ row.remain_qty ?? '—' }}
              </span>
            </template>
          </el-table-column>
          <el-table-column prop="physical_qty" label="主仓结存" width="96" align="right">
            <template #default="{ row }">
              <span class="muted" :title="oneClickStockTip(row)">{{ row.physical_qty ?? row.stock_qty }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="可发" width="88" align="right">
            <template #default="{ row }">
              <span :class="{ warn: Number(row.gap_qty) > 0 }" :title="oneClickStockTip(row)">{{ row.stock_qty }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="gap_qty" label="缺口" width="72" align="right">
            <template #default="{ row }">
              <span v-if="Number(row.gap_qty) > 0" class="warn">{{ row.gap_qty }}</span>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="调拨数" width="120" align="right">
            <template #default="{ row }">
              <el-input-number
                v-model="row.transfer_qty"
                :min="0"
                :max="oneClickTransferMax(row)"
                :disabled="Number(row.remain_qty ?? row.plan_qty) <= 0"
                :step="1"
                :precision="4"
                controls-position="right"
                size="small"
                style="width: 108px"
              />
            </template>
          </el-table-column>
        </el-table>
      </template>
      <template #footer>
        <el-button @click="exportOneClick" :disabled="!oneClickLines.length">导出明细</el-button>
        <el-button @click="oneClickOpen = false">取消</el-button>
        <el-button
          type="primary"
          :loading="oneClickSubmitting"
          :disabled="!oneClickTransferTotal || oneClickIssueComplete"
          @click="confirmOneClick"
        >
          {{ oneClickIssueComplete ? '已发齐' : '确认调拨' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import BarcodeScanInput from '@/components/scan/BarcodeScanInput.vue'
import { scanPickByWo, scanPickComplete, scanPickLine, scanPickUnpick } from '@/api/scan'
import {
  fetchOneClickTransferPreview,
  receiveMaterialDoc,
  type OneClickTransferPreview,
} from '@/api/production'
import { downloadExcel } from '@/utils/exportExcel'
const { canOps } = usePagePerms('scan-wh-pick')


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

const oneClickOpen = ref(false)
const oneClickLoading = ref(false)
const oneClickSubmitting = ref(false)
const oneClickPreview = ref<OneClickTransferPreview | null>(null)
const oneClickLines = ref<OneClickTransferPreview['lines']>([])
const oneClickIssueComplete = computed(
  () =>
    !!(
      oneClickPreview.value?.issue_complete ||
      oneClickPreview.value?.summary?.issue_complete
    ),
)
function oneClickStockTip(row: {
  physical_qty?: number
  stock_qty?: number
  locked_qty?: number
  my_hold_qty?: number
  unlocked_qty?: number
}) {
  const phys = Number(row.physical_qty ?? row.stock_qty ?? 0)
  const issuable = Number(row.stock_qty ?? 0)
  const locked = Number(row.locked_qty ?? 0)
  const hold = Number(row.my_hold_qty ?? 0)
  const unlocked = Number(row.unlocked_qty ?? Math.max(0, phys - locked))
  return `主仓结存 ${phys} · 本单锁 ${hold} · 未锁 ${unlocked} · 他单占用 ${locked} · 可发 ${issuable}（非线边仓）`
}

function oneClickTransferMax(row: {
  plan_qty?: number
  remain_qty?: number | null
  stock_qty?: number | null
}) {
  const remain = Number(row.remain_qty ?? row.plan_qty ?? 0)
  const plan = Number(row.plan_qty || 0)
  const stock = Number(row.stock_qty ?? 0)
  const cap = oneClickPreview.value?.allow_over
    ? Math.max(0, remain)
    : Math.max(0, Math.min(plan, remain))
  return Math.max(0, Math.min(cap, stock))
}
const oneClickTitle = computed(() => {
  const p = oneClickPreview.value
  if (!p) return '一键调拨明细'
  const dest = p.line_wh_name || pick.value?.line_wh_name || '线边仓'
  return `一键调拨 · ${p.doc_no} → ${dest}`
})
const oneClickTransferTotal = computed(() =>
  Math.round(oneClickLines.value.reduce((s, ln) => s + Number(ln.transfer_qty || 0), 0) * 10000) / 10000,
)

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

async function openOneClick() {
  const docId = Number(pick.value?.pick_id || props.docId || 0)
  if (!(docId > 0)) {
    ElMessage.warning('未打开发料单，无法一键调拨')
    return
  }
  oneClickLoading.value = true
  try {
    const data = await fetchOneClickTransferPreview(docId)
    oneClickPreview.value = data
    oneClickLines.value = (data.lines || []).map((ln) => ({
      ...ln,
      transfer_qty: Number(ln.suggest_qty ?? ln.transfer_qty ?? 0),
    }))
    oneClickOpen.value = true
    if (data.issue_complete || data.summary?.issue_complete) {
      ElMessage.warning('本加工单物料已发齐，不能再调拨')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '一键调拨预览失败')
  } finally {
    oneClickLoading.value = false
  }
}

function exportOneClick() {
  const p = oneClickPreview.value
  const lines = oneClickLines.value
  if (!p || !lines.length) {
    ElMessage.warning('没有明细可导出')
    return
  }
  downloadExcel(
    `一键调拨_${p.doc_no}`,
    ['序号', '销售单', '客户', '成品', '工艺段', '线边仓', '料号', '名称', '规格', '单位', '计划数', '还能领', '主仓结存', '可发', '缺口', '调拨数'],
    lines.map((l, i) => [
      i + 1,
      p.source_so_no || '',
      p.customer_name || '',
      p.pcba_code || '',
      p.mount_group_label || '',
      p.line_wh_name || '',
      l.material_code,
      l.material_name,
      l.spec || '',
      l.unit || '',
      l.plan_qty,
      l.remain_qty ?? '',
      l.physical_qty ?? l.stock_qty,
      l.stock_qty,
      l.gap_qty,
      l.transfer_qty,
    ]),
  )
}

async function confirmOneClick() {
  const p = oneClickPreview.value
  if (!p) return
  if (oneClickIssueComplete.value) {
    ElMessage.warning('本加工单物料已发齐，不能再调拨')
    return
  }
  const payload = oneClickLines.value
    .map((ln) => ({
      id: Number(ln.id),
      received_qty: Math.max(0, Number(ln.transfer_qty || 0)),
    }))
    .filter((x) => x.id > 0)
  const total = payload.reduce((s, x) => s + x.received_qty, 0)
  if (total <= 0) {
    ElMessage.warning('调拨数量合计为 0')
    return
  }
  const dest = p.line_wh_name || pick.value?.line_wh_name || '线边仓'
  try {
    await ElMessageBox.confirm(
      `确认按明细调拨发料单 ${p.doc_no}？\n合计调拨 ${oneClickTransferTotal.value} → ${dest}（主仓库存扣减、线边仓增加）。`,
      '确认一键调拨',
      { type: 'warning', confirmButtonText: '确认调拨', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  oneClickSubmitting.value = true
  try {
    const doc = await receiveMaterialDoc(p.doc_id, payload)
    ElMessage.success(doc.line_wh_name ? `已调拨入${doc.line_wh_name}` : '已一键调拨入线边仓')
    oneClickOpen.value = false
    pick.value = null
    curLine.value = null
    emit('completed')
  } catch (e: any) {
    const errMsg = e?.message || '一键调拨失败'
    msgType.value = 'error'
    msg.value = errMsg
    ElMessage.error(errMsg)
  } finally {
    oneClickSubmitting.value = false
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
.scan-pick-panel {
  background: #fff;
  color: #1e293b;
}
.hint {
  margin: 0 0 10px;
  color: #475569;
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
.sub-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.one-click-sum {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 18px;
  margin-bottom: 10px;
  font-size: 13px;
}
.one-click-sum .warn,
.warn {
  color: #dc2626;
  font-weight: 600;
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
  color: #64748b;
}
:deep(.el-table) {
  --el-table-header-bg-color: #f8fafc;
  --el-table-tr-bg-color: #fff;
  --el-table-text-color: #1e293b;
  --el-table-header-text-color: #334155;
}
:deep(.el-table .cell) {
  color: inherit;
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
