<template>
  <el-drawer
    :model-value="modelValue"
    :title="title"
    size="76%"
    destroy-on-close
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading || running || locking || unlocking" class="kit-drawer">
      <div class="kit-summary">
        <el-tag size="small" :type="kitTagType(summary.status)" effect="plain">
          {{ summary.statusLabel }}
        </el-tag>
        <el-tag
          v-if="summary.computed"
          size="small"
          type="info"
          effect="plain"
          title="本单本次运算的成品机型数"
        >
          共运算 {{ summary.fgCount }} 款
        </el-tag>
        <el-tag
          v-if="summary.computed"
          size="small"
          :type="summary.readyFgCount > 0 ? 'success' : 'info'"
          effect="plain"
          title="其中物料齐套的成品机型数"
        >
          齐料 {{ summary.readyFgCount }} 款
        </el-tag>
        <el-tag
          size="small"
          :type="summary.locked ? 'warning' : 'info'"
          effect="plain"
        >
          {{ summary.locked ? summary.lockLabel || '已锁料' : '未锁料' }}
        </el-tag>
        <el-tag size="small" :type="summary.shortageCount > 0 ? 'danger' : 'success'" effect="plain">
          缺料 {{ summary.shortageCount }} 项
        </el-tag>
        <el-tag v-if="summary.lockNo" size="small" type="info" effect="plain">
          {{ summary.lockNo }}
        </el-tag>
        <span v-if="summary.runAt" class="muted">运算 {{ summary.runAt }}</span>
      </div>

      <div class="kit-actions">
        <el-button
          v-if="canKitEdit"
          size="small"
          :loading="running"
          :disabled="summary.locked"
          :title="
            summary.locked
              ? '已锁料，请先解锁'
              : computedOnce
                ? '替代料生效或 BOM 变更后可按当前 BOM 重算'
                : '运算齐套'
          "
          @click="onRefreshCompute"
        >
          {{ summary.locked ? '已运算' : computedOnce ? '按BOM重算' : '刷新运算' }}
        </el-button>
        <el-button
          v-if="canKitAudit && !summary.locked"
          size="small"
          type="warning"
          :loading="locking"
          :disabled="!computedOk"
          @click="onLock"
        >
          锁料（占库）
        </el-button>
        <el-button
          v-else-if="canKitUnaudit && summary.locked"
          size="small"
          type="danger"
          plain
          :loading="unlocking"
          @click="onUnlock"
        >
          解锁
        </el-button>
        <el-button
          v-if="canKitExport"
          size="small"
          :disabled="!flatComponents.length"
          @click="exportRows"
        >
          导出
        </el-button>
        <el-radio-group v-model="filter" size="small">
          <el-radio-button value="all">全部</el-radio-button>
          <el-radio-button value="short">仅缺料</el-radio-button>
        </el-radio-group>
      </div>

      <el-alert
        v-if="summary.locked"
        type="warning"
        :closable="false"
        show-icon
        class="kit-tip"
        title="已锁料：只占库、不扣仓库库存。齐套按锁料时占库顺序快照展示；解锁后才可重新运算。真正扣账在调拨发料时。"
      />
      <el-alert
        v-else-if="computedOnce"
        type="info"
        :closable="false"
        show-icon
        class="kit-tip"
        title="已运算。锁料时请设定机型占库顺序。若替代料已审核生效，可点「按BOM重算」按新 BOM 再算一次。"
      />
      <el-alert
        v-else
        type="info"
        :closable="false"
        show-icon
        class="kit-tip"
        title="请先运算。锁料只占库、不扣仓库库存；共用料按你设定的机型顺序分配。"
      />

      <el-empty v-if="!loading && !running && !flatComponents.length" description="暂无齐料明细，请先运算" />
      <el-table v-else :data="shownComponents" size="small" border stripe max-height="520">
        <el-table-column prop="fg_code" label="成品" width="110" show-overflow-tooltip />
        <el-table-column prop="material_code" label="料号" width="130" show-overflow-tooltip />
        <el-table-column prop="material_name" label="品名" min-width="100" show-overflow-tooltip />
        <el-table-column prop="spec" label="规格" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.spec || '—' }}</template>
        </el-table-column>
        <el-table-column prop="required_qty" label="需求" width="72" align="right" />
        <el-table-column prop="available_qty" label="可用" width="72" align="right" />
        <el-table-column label="所在仓" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="muted">{{ row.stock_location_label || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="issued_qty" label="已领" width="64" align="right" />
        <el-table-column prop="shortage_qty" label="缺料" width="72" align="right">
          <template #default="{ row }">
            <span :class="{ danger: Number(row.shortage_qty) > 0 }">{{ row.shortage_qty }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="72" align="center">
          <template #default="{ row }">
            <el-tag
              size="small"
              :type="Number(row.shortage_qty) > 0 ? 'danger' : 'success'"
              effect="plain"
            >
              {{ Number(row.shortage_qty) > 0 ? '缺料' : '够料' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="process" label="工序" width="80" show-overflow-tooltip />
      </el-table>
    </div>
  </el-drawer>

  <el-dialog
    v-model="priorityOpen"
    title="设定机型占库顺序"
    width="560px"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
  >
    <p class="prio-tip">
      排在上面的机型先占共用料；后面的只能拿剩余，不够则缺料。用↑↓调整顺序后确认锁料。
    </p>
    <div v-if="!priorityRows.length" class="prio-empty">无成品行</div>
    <div v-else class="prio-list">
      <div v-for="(row, idx) in priorityRows" :key="row.line_id" class="prio-row">
        <span class="prio-idx">{{ idx + 1 }}</span>
        <div class="prio-main">
          <div class="prio-code">{{ row.material_code || '—' }}</div>
          <div class="prio-name">{{ row.material_name || '' }}</div>
        </div>
        <span class="prio-qty">×{{ row.qty }}</span>
        <div class="prio-btns">
          <el-button size="small" :disabled="idx === 0" @click="movePriority(idx, -1)">↑</el-button>
          <el-button
            size="small"
            :disabled="idx >= priorityRows.length - 1"
            @click="movePriority(idx, 1)"
          >
            ↓
          </el-button>
        </div>
      </div>
    </div>
    <template #footer>
      <el-button @click="priorityOpen = false">取消</el-button>
      <el-button type="warning" :loading="locking" :disabled="!priorityRows.length" @click="confirmLockWithPriority">
        按此顺序锁料
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { usePerms } from '@/composables/usePerms'
import {
  fetchLockedMcKitting,
  lockMcKittingSo,
  runMcKitting,
  unlockMcKittingSo,
  type McKittingComponent,
  type McKittingItem,
  type McKittingResult,
} from '@/api/planning'
import { downloadExcel } from '@/utils/exportExcel'

const { can } = usePerms()
const KIT_PAGES = ['plan-mc-kitting', 'plan-pmc-pool', 'plan-pmc-schedule', 'plan-mc-workbench'] as const
const canKitEdit = computed(() => KIT_PAGES.some((p) => can(p, 'edit')))
const canKitAudit = computed(() => KIT_PAGES.some((p) => can(p, 'audit') || can(p, 'edit')))
const canKitUnaudit = computed(() => KIT_PAGES.some((p) => can(p, 'unaudit') || can(p, 'edit')))
const canKitExport = computed(() => KIT_PAGES.some((p) => can(p, 'export')))

type FlatComp = McKittingComponent & { fg_code: string; so_no?: string }

type PriorityRow = {
  line_id: number
  material_code: string
  material_name: string
  qty: number
}

const props = defineProps<{
  modelValue: boolean
  soId: number
  soNo?: string
  /** 批量运算后传入，避免打开抽屉再算一次 */
  initialResult?: McKittingResult | null
  /** 只运算这些销售订单行（勾选/本行机型）；空=整单 */
  soLineIds?: number[]
}>()

export type KitLineStatusPatch = {
  lineId: number
  mc_kit_status: string
  mc_kit_status_label: string
  material_lock_status: string
  material_lock_status_label: string
  material_lock_no: string
}

export type KitStatusPatch = {
  soId: number
  soNo?: string
  /** 有值时列表只回写这些销售订单行（本行/勾选机型） */
  soLineIds?: number[]
  /** 按行各自齐套状态；优先于整单聚合字段 */
  linePatches?: KitLineStatusPatch[]
  mc_kit_status: string
  mc_kit_status_label: string
  material_lock_status: string
  material_lock_status_label: string
  material_lock_no: string
}

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'updated', patch?: KitStatusPatch): void
}>()

const router = useRouter()
const loading = ref(false)
const running = ref(false)
const locking = ref(false)
const unlocking = ref(false)
const filter = ref<'all' | 'short'>('short')
const result = ref<McKittingResult | null>(null)
/** 本单已运算过：禁止二次运算，解锁后清除 */
const computedOnce = ref(false)
const priorityOpen = ref(false)
const priorityRows = ref<PriorityRow[]>([])

const title = computed(() => {
  const no = props.soNo || summary.value.soNo || (props.soId ? `#${props.soId}` : '')
  return no ? `齐料明细 · ${no}` : '齐料明细'
})

const soItems = computed(() => {
  const sid = props.soId
  const focus = new Set((props.soLineIds || []).map((x) => Number(x) || 0).filter((x) => x > 0))
  return (result.value?.items || []).filter((r) => {
    if (Number(r.so_id) !== sid) return false
    if (focus.size && Number(r.line_id || 0) > 0 && !focus.has(Number(r.line_id))) return false
    return true
  })
})

const summary = computed(() => {
  const items = soItems.value
  const first = items[0]
  const frozen = !!result.value?.frozen
  const shortageCount =
    frozen && result.value?.shortage_count != null
      ? Number(result.value.shortage_count) || 0
      : items.reduce((n, r) => n + (Number(r.shortage_count) || 0), 0)
  const locked = frozen || items.some((r) => r.material_lock_status === 'posted')
  let status = (frozen && result.value?.mc_kit_status) || first?.kitting_status || ''
  let statusLabel =
    (frozen && result.value?.mc_kit_status_label) || first?.kitting_status_label || ''
  if (!frozen && items.length > 1) {
    if (items.every((r) => r.kitting_status === 'ready' || (r.shortage_count || 0) === 0)) {
      status = 'ready'
      statusLabel = '齐套'
    } else if (items.some((r) => (r.shortage_count || 0) > 0 || r.kitting_status === 'shortage')) {
      status = 'partial'
      statusLabel = '部分齐'
    } else if (items.some((r) => r.kitting_status === 'partial')) {
      status = 'partial'
      statusLabel = '部分齐'
    }
  }
  if (result.value?.mode === 'run' && !items.length) {
    status = 'no_bom'
    statusLabel = '无运算行'
  } else if (result.value?.mode === 'run' && items.length) {
    if (!status || status === 'pending' || statusLabel === '未运算') {
      status = shortageCount > 0 ? 'partial' : 'ready'
      statusLabel = shortageCount > 0 ? '部分齐' : '齐套'
    }
  }
  const computed = result.value?.mode === 'run'
  const fgCount = items.length
  const readyFgCount = items.filter((r) => {
    const short = Number(r.shortage_count || 0) > 0
    const st = String(r.kitting_status || '')
    if (short || st === 'shortage' || st === 'partial' || st === 'lack' || st === 'short') return false
    if (st === 'ready') return true
    // 已运算且无缺料项，视作齐料
    return computed && !short && st !== 'pending' && st !== 'no_bom'
  }).length
  return {
    status: computed ? status || 'ready' : 'pending',
    statusLabel: computed ? statusLabel || '齐套' : '未运算',
    locked,
    lockLabel: first?.material_lock_status_label || (locked ? '已锁料' : ''),
    lockNo: first?.material_lock_no || result.value?.lock_no || '',
    shortageCount: computed ? shortageCount : 0,
    soNo: first?.so_no || props.soNo || '',
    runAt: formatTime(result.value?.run_at),
    frozen,
    computed,
    fgCount,
    readyFgCount,
  }
})

const computedOk = computed(
  () =>
    result.value?.mode === 'run' &&
    soItems.value.some((r) => Number(r.line_id || 0) > 0 || (r.components || []).length > 0),
)

function emitKitPatch(opts?: { lockedLineIds?: number[] }) {
  if (!(props.soId > 0) || result.value?.mode !== 'run') return
  const s = summary.value
  const focusProp = (props.soLineIds || []).map((x) => Number(x) || 0).filter((x) => x > 0)
  const lockedOnly = new Set(
    (opts?.lockedLineIds || []).map((x) => Number(x) || 0).filter((x) => x > 0),
  )
  const linePatches: KitLineStatusPatch[] = []
  for (const it of soItems.value) {
    const lineId = Number(it.line_id || 0)
    if (!(lineId > 0)) continue
    const short = Number(it.shortage_count || 0) > 0
    const st = String(it.kitting_status || (short ? 'partial' : 'ready') || 'ready')
    const lab = String(
      it.kitting_status_label || (short ? '部分齐' : st === 'ready' ? '齐套' : '已运算'),
    )
    // 锁料状态以行自身为准；整单 frozen 时也只标本次锁定行 / 焦点行，避免涂到同单其它机型
    const lineLocked =
      String(it.material_lock_status || '') === 'posted' ||
      (lockedOnly.size > 0 && lockedOnly.has(lineId)) ||
      (s.locked && focusProp.length > 0 && focusProp.includes(lineId) && lockedOnly.size === 0)
    linePatches.push({
      lineId,
      mc_kit_status: st,
      mc_kit_status_label: lab,
      material_lock_status: lineLocked ? 'posted' : 'none',
      material_lock_status_label: lineLocked
        ? String(it.material_lock_status_label || s.lockLabel || '已锁料')
        : '未锁',
      material_lock_no: lineLocked ? String(it.material_lock_no || s.lockNo || '') : '',
    })
  }
  const anyLocked = linePatches.some((p) => p.material_lock_status === 'posted')
  emit('updated', {
    soId: props.soId,
    soNo: s.soNo || props.soNo,
    soLineIds: linePatches.length
      ? linePatches.map((p) => p.lineId)
      : focusProp.length
        ? focusProp
        : undefined,
    linePatches: linePatches.length ? linePatches : undefined,
    mc_kit_status: s.status || 'pending',
    mc_kit_status_label: s.statusLabel || '已运算',
    material_lock_status: anyLocked ? 'posted' : 'none',
    material_lock_status_label: anyLocked ? s.lockLabel || '已锁料' : '未锁',
    material_lock_no: anyLocked ? s.lockNo || '' : '',
  })
}

const flatComponents = computed(() => {
  const out: FlatComp[] = []
  for (const line of soItems.value) {
    for (const c of line.components || []) {
      out.push({
        ...c,
        fg_code: line.material_code || '',
        so_no: line.so_no,
      })
    }
  }
  return out
})

const shownComponents = computed(() => {
  if (filter.value === 'short') return flatComponents.value.filter((c) => Number(c.shortage_qty) > 0)
  return flatComponents.value
})

function kitTagType(status?: string) {
  if (status === 'ready') return 'success'
  if (status === 'partial' || status === 'shortage') return 'warning'
  if (status === 'short' || status === 'lack') return 'danger'
  return 'info'
}

function formatTime(raw?: string) {
  if (!raw) return ''
  const s = String(raw).replace('T', ' ').replace('Z', '')
  return s.length >= 19 ? s.slice(0, 19) : s
}

function applyResult(res: McKittingResult | null, opts?: { markComputed?: boolean }) {
  result.value = res
  const mark = opts?.markComputed !== false
  if (mark && res?.mode === 'run') {
    computedOnce.value = true
  }
}

async function onRefreshCompute() {
  if (summary.value.locked || result.value?.frozen) {
    ElMessage.warning('已锁料，齐套以锁料前快照为准；请先解锁再运算')
    return
  }
  if (computedOnce.value) {
    try {
      await ElMessageBox.confirm(
        '将按当前销售单专属 BOM 重新运算（含已生效的替代料）。确认重算？',
        '按BOM重算',
        { type: 'warning', confirmButtonText: '重算', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
    computedOnce.value = false
  }
  await runCompute()
}

async function runCompute() {
  if (!(props.soId > 0)) {
    ElMessage.warning('未关联本系统销售订单')
    return
  }
  if (summary.value.locked || result.value?.frozen) {
    ElMessage.warning('已锁料，齐套以锁料前快照为准；请先解锁再运算')
    return
  }
  if (computedOnce.value) {
    ElMessage.warning('本单已运算；若替代料已变更请点「按BOM重算」')
    return
  }
  running.value = true
  try {
    const lineIds = (props.soLineIds || []).map((x) => Number(x) || 0).filter((x) => x > 0)
    const res = await runMcKitting({
      so_ids: [props.soId],
      ...(lineIds.length ? { so_line_ids: lineIds } : {}),
    })
    applyResult(res)
    const lines = (res.items || []).filter(
      (r) => Number(r.so_id) === props.soId && (Number(r.line_id || 0) > 0 || (r.components || []).length > 0),
    )
    if (!lines.length) {
      ElMessage.warning('本单无运算行，请确认销售单行数量与 BOM')
    } else {
      ElMessage.success('齐套运算完成（含当前 BOM / 已生效替代料）')
    }
    emitKitPatch()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '运算失败')
  } finally {
    running.value = false
  }
}

async function loadLockedOrCompute() {
  if (!(props.soId > 0)) {
    ElMessage.warning('未关联本系统销售订单')
    return
  }
  loading.value = true
  try {
    try {
      const focusLineIds = (props.soLineIds || []).map((x) => Number(x) || 0).filter((x) => x > 0)
      const locked = await fetchLockedMcKitting(
        props.soId,
        focusLineIds.length ? focusLineIds : undefined,
      )
      if (locked && locked.frozen) {
        applyResult(locked, { markComputed: true })
        const soNo =
          (locked.items || []).find((x) => x.so_no)?.so_no || props.soNo || ''
        const lockedLineIds = [
          ...new Set(
            (locked.items || [])
              .map((x) => Number(x.line_id || 0))
              .filter((x) => x > 0),
          ),
        ]
        emit('updated', {
          soId: props.soId,
          soNo,
          soLineIds: lockedLineIds.length ? lockedLineIds : undefined,
          linePatches: lockedLineIds.map((lineId) => {
            const it = (locked.items || []).find((x) => Number(x.line_id) === lineId)
            return {
              lineId,
              mc_kit_status: String(it?.kitting_status || locked.mc_kit_status || 'ready'),
              mc_kit_status_label: String(
                it?.kitting_status_label || locked.mc_kit_status_label || '齐套',
              ),
              material_lock_status: 'posted',
              material_lock_status_label: '已锁料',
              material_lock_no: locked.lock_no || '',
            }
          }),
          mc_kit_status: locked.mc_kit_status || 'ready',
          mc_kit_status_label: locked.mc_kit_status_label || '齐套',
          material_lock_status: 'posted',
          material_lock_status_label: '已锁料',
          material_lock_no: locked.lock_no || '',
        })
        return
      }
    } catch {
      /* 未锁或旧后端无此接口：继续 */
    }
    // 批量运算已传入结果：直接展示，不再二次运算
    const init = props.initialResult
    if (init?.mode === 'run') {
      const items = (init.items || []).filter((r) => Number(r.so_id) === props.soId)
      applyResult({
        ...init,
        items: items.length ? items : init.items || [],
      })
      emitKitPatch()
      return
    }
    await runCompute()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载齐料失败')
  } finally {
    loading.value = false
  }
}

function buildPriorityRows(): PriorityRow[] {
  const seen = new Set<number>()
  const rows: PriorityRow[] = []
  for (const it of soItems.value) {
    const lid = Number(it.line_id || 0)
    if (!(lid > 0) || seen.has(lid)) continue
    seen.add(lid)
    rows.push({
      line_id: lid,
      material_code: String(it.material_code || '').trim(),
      material_name: String(it.material_name || '').trim(),
      qty: Number(it.qty) || 0,
    })
  }
  return rows
}

function movePriority(idx: number, delta: number) {
  const next = idx + delta
  const list = priorityRows.value
  if (next < 0 || next >= list.length) return
  const copy = [...list]
  const [row] = copy.splice(idx, 1)
  copy.splice(next, 0, row)
  priorityRows.value = copy
}

async function onLock() {
  if (!(props.soId > 0)) return
  if (!computedOk.value) {
    ElMessage.warning('请先运算再锁料')
    return
  }
  if (computedOnce.value === false && result.value?.mode !== 'run') {
    ElMessage.warning('请先运算再锁料')
    return
  }
  priorityRows.value = buildPriorityRows()
  if (!priorityRows.value.length) {
    ElMessage.warning('无成品行，无法锁料')
    return
  }
  priorityOpen.value = true
}

async function confirmLockWithPriority() {
  if (!(props.soId > 0)) return
  const order = priorityRows.value.map((r) => r.line_id).filter((id) => id > 0)
  if (!order.length) {
    ElMessage.warning('请设定机型占库顺序')
    return
  }
  const shortN = summary.value.shortageCount
  const soNo = summary.value.soNo || props.soNo || String(props.soId)
  try {
    await ElMessageBox.confirm(
      shortN > 0
        ? `${soNo} 仍有缺料 ${shortN} 项。将只锁这 ${order.length} 个机型并按顺序占库（前先占共用料），缺的继续欠着。确认锁料？`
        : `确认对 ${soNo} 只锁这 ${order.length} 个机型？排前的先占共用料；只占库、不扣仓库账。`,
      '锁料（按机型行）',
      { type: 'warning', confirmButtonText: '锁料', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  locking.value = true
  try {
    const snap = result.value
    const scopeSet = new Set(order)
    const scopedSnap =
      snap && scopeSet.size
        ? {
            ...snap,
            items: (snap.items || []).filter(
              (it: McKittingItem) =>
                !(Number(it.line_id || 0) > 0) || scopeSet.has(Number(it.line_id)),
            ),
          }
        : snap
    const res = await lockMcKittingSo(props.soId, scopedSnap, order)
    priorityOpen.value = false
    const lockedLineIds = (
      res.so_line_ids?.length ? res.so_line_ids : order
    )
      .map((x) => Number(x) || 0)
      .filter((x) => x > 0)
    const autoPlan = res.production_plan
    ElMessage.success(
      res.partial
        ? `${res.so_no} 已按机型部分锁料（${lockedLineIds.length} 机型，仍欠 ${res.short_count || 0} 项）`
        : `${res.so_no} 已按机型锁料 ${lockedLineIds.length} 机型，单号 ${res.lock_no}` +
            (autoPlan?.plan_no
              ? `；已自动生成排产计划草稿 ${autoPlan.plan_no}`
              : ''),
    )
    const lockedSet = new Set(lockedLineIds)
    if (res.kit_result) {
      applyResult(res.kit_result)
    } else if (scopedSnap) {
      applyResult({
        ...scopedSnap,
        frozen: true,
        lock_no: res.lock_no,
        mc_kit_status: res.mc_kit_status || scopedSnap.mc_kit_status,
        mc_kit_status_label: res.mc_kit_status_label || scopedSnap.mc_kit_status_label,
        shortage_count: res.shortage_count ?? scopedSnap.shortage_count,
        items: (scopedSnap.items || []).map((it: McKittingItem) => {
          const lid = Number(it.line_id || 0)
          const hit = !lid || lockedSet.has(lid)
          return {
            ...it,
            material_lock_status: hit ? 'posted' : 'none',
            material_lock_status_label: hit ? res.status_label || '已锁料' : '未锁',
            material_lock_no: hit ? res.lock_no || '' : '',
          }
        }),
      })
    }
    emitKitPatch({ lockedLineIds })
    try {
      const planTip = autoPlan?.plan_no
        ? `已自动生成计划草稿 ${autoPlan.plan_no}（${autoPlan.line_count || 0} 机型），到指挥台挂线下达即可。`
        : res.partial
          ? '本批未齐套，未自动建计划；齐套锁料后会自动生成草稿。'
          : '若本批已齐套将自动生成草稿；可到生产指挥台下达。'
      await ElMessageBox.confirm(
        `锁料完成：仅本机型行占库、未扣仓库账。${planTip}同单其它机型可另行运算锁料。`,
        '下一步',
        { type: 'success', confirmButtonText: '去生产指挥台', cancelButtonText: '留在本页' },
      )
      await router.push({
        path: '/planning/pmc-schedule',
        query: {
          so_id: String(props.soId),
          q: summary.value.soNo || props.soNo || '',
        },
      })
      emit('update:modelValue', false)
    } catch {
      /* 留在本页 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '锁料失败')
  } finally {
    locking.value = false
  }
}

async function onUnlock() {
  if (!(props.soId > 0)) return
  const soNo = summary.value.soNo || props.soNo || String(props.soId)
  // 有指定机型行时只解这些行（不要把同单其它机型带上）
  const propLines = [
    ...new Set((props.soLineIds || []).map((x) => Number(x) || 0).filter((x) => x > 0)),
  ]
  const focusLineIds = propLines.length
    ? propLines
    : [
        ...new Set(
          soItems.value.map((x) => Number(x.line_id || 0)).filter((x) => x > 0),
        ),
      ]
  const scopeHint = focusLineIds.length ? `当前 ${focusLineIds.length} 个机型行` : '整单'
  try {
    await ElMessageBox.confirm(
      `解锁 ${soNo}（${scopeHint}）？只释放这些机型占库；同单其它已锁机型保持锁定。解锁后可重新运算。`,
      '解锁',
      { type: 'warning', confirmButtonText: '解锁', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  unlocking.value = true
  try {
    const res = await unlockMcKittingSo(
      props.soId,
      focusLineIds.length ? focusLineIds : undefined,
    )
    const clearedIds = (res.so_line_ids || focusLineIds).filter((x) => Number(x) > 0)
    ElMessage.success(`${res.so_no} 已解锁指定机型（${clearedIds.length || focusLineIds.length} 行）`)
    computedOnce.value = false
    result.value = null
    emit('updated', {
      soId: props.soId,
      soNo: res.so_no || summary.value.soNo || props.soNo,
      soLineIds: clearedIds.length ? clearedIds : focusLineIds.length ? focusLineIds : undefined,
      linePatches: (clearedIds.length ? clearedIds : focusLineIds).map((lineId) => ({
        lineId,
        mc_kit_status: 'pending',
        mc_kit_status_label: '未运算',
        material_lock_status: 'none',
        material_lock_status_label: '未锁',
        material_lock_no: '',
      })),
      mc_kit_status: 'pending',
      mc_kit_status_label: '未运算',
      material_lock_status: 'none',
      material_lock_status_label: '未锁',
      material_lock_no: '',
    })
    await runCompute()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '解锁失败')
  } finally {
    unlocking.value = false
  }
}

function exportRows() {
  const rows = shownComponents.value
  if (!rows.length) {
    ElMessage.warning('没有可导出的明细')
    return
  }
  const no = summary.value.soNo || props.soNo || String(props.soId)
  downloadExcel(
    `齐料明细_${no}`,
    ['成品', '料号', '品名', '规格', '需求', '可用', '所在仓', '已领', '缺料', '工序'],
    rows.map((r) => [
      r.fg_code || '',
      r.material_code,
      r.material_name || '',
      r.spec || '',
      Number(r.required_qty) || 0,
      Number(r.available_qty) || 0,
      r.stock_location_label || '',
      Number(r.issued_qty) || 0,
      Number(r.shortage_qty) || 0,
      r.process || '',
    ]),
    '齐料明细',
  )
}

watch(
  () => [props.modelValue, props.soId] as const,
  async ([open, sid]) => {
    if (!open) return
    filter.value = 'short'
    result.value = null
    computedOnce.value = false
    priorityOpen.value = false
    priorityRows.value = []
    if (!(sid > 0)) {
      ElMessage.warning('未关联本系统销售订单')
      return
    }
    await loadLockedOrCompute()
  },
)
</script>

<style scoped>
.kit-drawer {
  min-height: 200px;
}
.kit-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}
.kit-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}
.kit-tip {
  margin-bottom: 12px;
}
.muted {
  color: var(--erp-text-muted, #64748b);
  font-size: 12px;
}
.danger {
  color: #dc2626;
  font-weight: 600;
}
.prio-tip {
  margin: 0 0 12px;
  color: var(--erp-text-muted, #64748b);
  font-size: 13px;
  line-height: 1.5;
}
.prio-empty {
  padding: 24px;
  text-align: center;
  color: var(--erp-text-muted, #64748b);
}
.prio-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 50vh;
  overflow: auto;
}
.prio-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  background: var(--el-fill-color-blank, #fff);
}
.prio-idx {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: var(--el-color-warning-light-7, #fdf6ec);
  color: var(--el-color-warning-dark-2, #b88230);
  font-size: 12px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.prio-main {
  flex: 1;
  min-width: 0;
}
.prio-code {
  font-weight: 600;
  font-size: 13px;
}
.prio-name {
  font-size: 12px;
  color: var(--erp-text-muted, #64748b);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.prio-qty {
  font-size: 12px;
  color: var(--erp-text-muted, #64748b);
  flex-shrink: 0;
}
.prio-btns {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
}
</style>
