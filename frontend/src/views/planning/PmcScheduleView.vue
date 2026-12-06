<template>
  <div class="erp-content erp-content--flush cmd-page">
    <div class="cmd-card">
      <div class="cmd-toolbar">
        <div class="cmd-title">
          <h2>生产指挥台</h2>
          <span class="cmd-sub">日排 · 下达 · 达成（挂线请到待排池）</span>
        </div>
        <div class="cmd-actions">
          <el-radio-group v-model="stage" size="small" @change="loadBoard">
            <el-radio-button value="smt">SMT</el-radio-button>
            <el-radio-button value="dip">DIP</el-radio-button>
            <el-radio-button value="assy">组装</el-radio-button>
          </el-radio-group>
          <el-date-picker
            v-model="anchorDate"
            type="date"
            size="small"
            value-format="YYYY-MM-DD"
            style="width: 132px"
          />
          <el-input-number v-model="dayCount" :min="3" :max="10" size="small" controls-position="right" />
          <span class="muted">天</span>
          <el-button size="small" @click="shiftDays(-dayCount)">←</el-button>
          <el-button size="small" @click="shiftDays(dayCount)">→</el-button>
          <el-input
            v-model="keyword"
            size="small"
            clearable
            placeholder="筛订单/客户/料号"
            style="width: 180px"
            @keyup.enter="reload"
          />
          <el-select
            v-model="releaseFilter"
            size="small"
            clearable
            placeholder="下达状态"
            style="width: 110px"
            @change="loadBoard"
          >
            <el-option label="全部" value="" />
            <el-option label="未下达" value="unreleased" />
            <el-option label="已下达" value="released" />
          </el-select>
          <el-button size="small" :loading="loading" @click="reload">查询</el-button>
          <el-button size="small" type="primary" plain @click="goPool">待排池</el-button>
          <el-button size="small" type="danger" plain :loading="beatNotifyLoading" @click="onNotifyWarehouse">
            提醒仓库跟拍
          </el-button>
          <el-button size="small" type="success" plain @click="goMaterialNext">下一步：发料</el-button>
          <el-button size="small" type="warning" plain @click="goMcNext">下一步：MC</el-button>
          <span class="auto-sep" />
          <el-switch
            v-model="autoEnabled"
            size="small"
            inline-prompt
            active-text="自动"
            inactive-text="手动"
            :loading="autoSaving"
            @change="onAutoToggle"
          />
          <el-select
            v-model="autoPriority"
            size="small"
            style="width: 128px"
            :disabled="autoSaving"
            @change="onAutoPriorityChange"
          >
            <el-option
              v-for="o in autoPriorityOptions"
              :key="o.value"
              :label="o.label"
              :value="o.value"
            />
          </el-select>
          <el-checkbox
            v-model="autoAllowShortage"
            size="small"
            :disabled="autoSaving"
            @change="onAutoShortageChange"
          >
            欠料也可下
          </el-checkbox>
          <el-button size="small" :loading="autoRunning" @click="onAutoRun">跑一轮</el-button>
          <el-badge :value="autoOpenExc" :hidden="!autoOpenExc" type="danger">
            <el-button size="small" @click="openAutoLog">履历</el-button>
          </el-badge>
        </div>
      </div>

      <div class="cmd-kpi" v-loading="kpiLoading">
        <div class="kpi-item kpi-link" title="打开待排池" @click="goPool">
          <div class="kpi-label">待排池</div>
          <div class="kpi-val">{{ kpi?.pool_count ?? '—' }}</div>
        </div>
        <div class="kpi-item">
          <div class="kpi-label">{{ stageLabel }} 任务</div>
          <div class="kpi-val">{{ boardKpi?.task_count ?? 0 }}</div>
        </div>
        <div class="kpi-item">
          <div class="kpi-label">今日计划</div>
          <div class="kpi-val">{{ boardKpi?.plan_today ?? 0 }}</div>
        </div>
        <div class="kpi-item">
          <div class="kpi-label">今日实绩</div>
          <div class="kpi-val">{{ boardKpi?.actual_today ?? 0 }}</div>
        </div>
        <div class="kpi-item" :class="rateClass(boardKpi?.achieve_rate)">
          <div class="kpi-label">达成率</div>
          <div class="kpi-val">
            {{ boardKpi?.achieve_rate != null ? boardKpi.achieve_rate + '%' : '—' }}
          </div>
        </div>
        <div class="kpi-item">
          <div class="kpi-label">已下达</div>
          <div class="kpi-val">{{ boardKpi?.released_count ?? 0 }}</div>
        </div>
        <div class="kpi-item">
          <div class="kpi-label">已锁料</div>
          <div class="kpi-val">{{ boardKpi?.locked_count ?? 0 }}</div>
        </div>
        <div v-if="overloadedLines.length" class="kpi-item kpi-warn">
          <div class="kpi-label">过载线体</div>
          <div class="kpi-val kpi-small">{{ overloadedLines.join('、') }}</div>
        </div>
      </div>

      <div class="cmd-body">
      <section class="cmd-board">
        <div class="board-head">
          <strong>{{ stageLabel }} 排产看板</strong>
          <span class="muted">{{ tasks.length }} 行 · 拖拽调整同线顺序 · 日期格改数即存 · 挂线请到「待排池」</span>
        </div>
        <div class="board-scroll">
          <el-table
            ref="boardTableRef"
            v-loading="boardLoading"
            :data="tasks"
            border
            stripe
            size="small"
            height="100%"
            row-key="id"
            empty-text="尚无挂线任务，请到「待排池」点「排线」"
            :row-class-name="rowClass"
          >
            <el-table-column label="" width="40" fixed align="center">
              <template #default="{ row }">
                <span
                  class="sch-drag-handle"
                  :class="{ disabled: !row.line_no || orderActingId > 0 }"
                  title="按住拖拽，调整同线体顺序"
                >⋮⋮</span>
              </template>
            </el-table-column>
            <el-table-column type="index" label="序号" width="52" fixed align="center" :index="(i: number) => i + 1" />
            <el-table-column label="线体" width="128" fixed show-overflow-tooltip>
              <template #default="{ row }">{{ lineLabel(row) }}</template>
            </el-table-column>
            <el-table-column label="状态" width="88" fixed align="center">
              <template #default="{ row }">
                <el-tag
                  v-if="isShortageReleased(row)"
                  type="danger"
                  size="small"
                  effect="dark"
                >欠料下达</el-tag>
                <el-tag v-else :type="statusTag(row.status)" size="small" effect="plain">{{ row.status_label }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="订单 / 料号" min-width="168" show-overflow-tooltip>
              <template #default="{ row }">
                <div class="cell-stack">
                  <span>{{ row.customer_code }} · {{ row.external_po_no || row.so_no || '—' }}</span>
                  <span class="muted">{{ row.material_code }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="批量" width="64" align="right">
              <template #default="{ row }">{{ row.order_qty || 0 }}</template>
            </el-table-column>
            <el-table-column label="交期" width="96">
              <template #default="{ row }">
                <span :class="{ 'due-late': isOverdue(row.due_date) }">{{ row.due_date || '—' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="UPH" width="88" align="right">
              <template #default="{ row }">{{ formatUph(row) }}</template>
            </el-table-column>
            <el-table-column label="锁料" width="88" align="center">
              <template #default="{ row }">
                <el-tag :type="lockTag(row)" size="small" effect="plain">{{ lockLabel(row) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="齐套" width="78" align="center">
              <template #default="{ row }">
                <el-tag
                  :type="kitTag(row)"
                  size="small"
                  :effect="isKitShortage(row) ? 'dark' : 'plain'"
                >{{ kitLabel(row) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="今日" width="72" align="right">
              <template #default="{ row }">
                <div class="cell-stack end">
                  <span>{{ row.actual_today || 0 }}</span>
                  <span v-if="row.achieve_rate != null" class="rate-inline" :class="rateClass(row.achieve_rate)">
                    {{ row.achieve_rate }}%
                  </span>
                </div>
              </template>
            </el-table-column>

            <el-table-column
              v-for="d in dayColumns"
              :key="d"
              :label="dayLabel(d)"
              width="78"
              align="center"
              class-name="sch-day-col"
            >
              <template #default="{ row }">
                <el-input-number
                  :model-value="Number(row.day_qty?.[d] || 0) || undefined"
                  :min="0"
                  :precision="0"
                  :controls="false"
                  size="small"
                  class="sch-day-input"
                  placeholder="—"
                  @change="(v: number | undefined) => onDayChange(row, d, v)"
                />
              </template>
            </el-table-column>

            <el-table-column label="合计" width="72" align="right" fixed="right">
              <template #default="{ row }">
                <span :class="{ 'sch-over': (row.day_qty_sum || 0) > (row.order_qty || 0) }">
                  {{ row.day_qty_sum || 0 }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="加工单" width="118" fixed="right" show-overflow-tooltip>
              <template #default="{ row }">{{ row.mo_no || '—' }}</template>
            </el-table-column>
            <el-table-column v-if="canOps" label="操作" width="260" fixed="right">
              <template #default="{ row }">
                <el-button
                  v-if="row.so_id"
                  link
                  type="primary"
                  size="small"
                  @click="openKit(row)"
                >
                  明细
                </el-button>
                <el-button
                  link
                  type="danger"
                  size="small"
                  :loading="orderActingId === row.id"
                  :disabled="!row.line_no"
                  title="同线体加急排到最前先产"
                  @click="onBumpFront(row)"
                >
                  加急置顶
                </el-button>
                <el-button
                  v-if="canEdit && !row.locked && row.so_id && row.so_line_id"
                  link
                  type="warning"
                  size="small"
                  :loading="lockingKey === lockKey(row)"
                  @click="onLock(row)"
                >
                  锁料
                </el-button>
                <el-button
                  v-if="canUnaudit && row.locked && row.so_id && row.so_line_id"
                  link
                  type="warning"
                  size="small"
                  :loading="lockingKey === lockKey(row)"
                  @click="onUnlock(row)"
                >
                  解锁
                </el-button>
                <el-button
                  v-if="canAudit && (row.status === 'scheduled' || row.status === 'hold')"
                  link
                  type="primary"
                  size="small"
                  :loading="releasingId === row.id"
                  @click="onRelease(row)"
                >
                  下达
                </el-button>
                <el-button
                  v-if="canEdit && !row.mo_id && row.status !== 'released'"
                  link
                  type="danger"
                  size="small"
                  @click="onUnassign(row)"
                >
                  撤回
                </el-button>
                <el-button v-if="canEdit" link size="small" @click="openEdit(row)">编辑</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
      </section>
      </div>
    </div>

    <OrderKitDrawer
      v-model="kitOpen"
      :so-id="kitSoId"
      :so-no="kitSoNo"
      :so-line-ids="kitSoLineIds"
      @updated="onKitUpdated"
    />

    <el-drawer v-model="autoLogOpen" title="自动处理履历 / 异常" size="560px" destroy-on-close>
      <div class="auto-log-toolbar">
        <el-radio-group v-model="autoLogFilter" size="small" @change="loadAutoEvents">
          <el-radio-button value="">全部</el-radio-button>
          <el-radio-button value="open_exception">未处理异常</el-radio-button>
          <el-radio-button value="ok">成功</el-radio-button>
          <el-radio-button value="skip">跳过</el-radio-button>
        </el-radio-group>
        <el-button size="small" :loading="autoLogLoading" @click="loadAutoEvents">刷新</el-button>
      </div>
      <el-table v-loading="autoLogLoading" :data="autoEvents" size="small" border height="100%">
        <el-table-column label="时间" width="140" prop="created_at" show-overflow-tooltip />
        <el-table-column label="动作" width="88" prop="action" />
        <el-table-column label="状态" width="72" align="center">
          <template #default="{ row }">
            <el-tag
              size="small"
              effect="plain"
              :type="row.status === 'error' ? 'danger' : row.status === 'skip' ? 'warning' : row.status === 'resolved' ? 'info' : 'success'"
            >
              {{ row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="说明" min-width="180" prop="message" show-overflow-tooltip />
        <el-table-column v-if="canOps" label="操作" width="88" align="center">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'error'"
              link
              type="primary"
              size="small"
              @click="onResolveExc(row)"
            >
              已处理
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <el-dialog v-model="editOpen" title="编辑排程任务" width="560px" destroy-on-close>
      <el-form label-width="96px" size="small">
        <el-form-item label="SMT 线体">
          <el-select
            v-model="editForm.smt_line_no"
            filterable
            allow-create
            clearable
            placeholder="选择或输入 SMT 线体"
            style="width: 100%"
          >
            <el-option
              v-for="l in smtLineOptions"
              :key="l.line_no"
              :label="l.line_name ? `${l.line_no}（${l.line_name}）` : l.line_no"
              :value="l.line_no"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="DIP 线体">
          <el-select
            v-model="editForm.dip_line_no"
            filterable
            allow-create
            clearable
            placeholder="选择或输入 DIP 线体"
            style="width: 100%"
          >
            <el-option
              v-for="l in dipLineOptions"
              :key="l.line_no"
              :label="l.line_name ? `${l.line_no}（${l.line_name}）` : l.line_no"
              :value="l.line_no"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="领料日">
          <el-date-picker v-model="editForm.pick_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="交期">
          <el-date-picker v-model="editForm.due_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item v-if="editStage === 'smt'" label="标产 T/H">
          <el-input-number v-model="editForm.std_uph_t" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item v-if="editStage === 'smt'" label="标产 B/H">
          <el-input-number v-model="editForm.std_uph_b" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item v-else label="标产/H">
          <el-input-number v-model="editForm.std_uph" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item label="齐料">
          <el-select v-model="editForm.material_status" style="width: 160px">
            <el-option label="未知" value="unknown" />
            <el-option label="齐套" value="ready" />
            <el-option label="部分" value="partial" />
            <el-option label="缺料" value="shortage" />
            <el-option label="未绑" value="unbound" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="editForm.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="doEdit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Sortable from 'sortablejs'
import { usePageReload } from '@/composables/usePageReload'
import { usePagePerms } from '@/composables/usePagePerms'
import { ElMessage, ElMessageBox } from 'element-plus'

import OrderKitDrawer from '@/components/orders/OrderKitDrawer.vue'
import {
  fetchPmcAuto,
  fetchPmcAutoEvents,
  fetchPmcBoard,
  fetchPmcKpi,
  fetchPmcMeta,
  notifyPmcBeatWarehouse,
  pmcBumpFront,
  pmcLockLine,
  pmcRelease,
  pmcReorderTasks,
  pmcSetDayQty,
  pmcUnassign,
  pmcUnlockLine,
  pmcUpdateTask,
  resolvePmcAutoException,
  runPmcAutoTick,
  savePmcAuto,
  type PmcAutoEvent,
  type PmcKitLock,
  type PmcKpi,
  type PmcLineOpt,
  type PmcMeta,
  type PmcTask,
} from '@/api/planning'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import { sortPmcBoardTasks } from '@/utils/pmcBoardSort'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('plan-pmc-schedule')

const route = useRoute()
const router = useRouter()

const kitOpen = ref(false)
const kitSoId = ref(0)
const kitSoNo = ref('')
const kitSoLineIds = ref<number[]>([])

function openKit(row: {
  so_id?: number | null
  so_line_id?: number | null
  so_no?: string
  external_po_no?: string
}) {
  const sid = Number(row.so_id || 0)
  if (!sid) {
    ElMessage.warning('未关联销售订单，无法打开齐套明细')
    return
  }
  kitSoId.value = sid
  kitSoNo.value = String(row.external_po_no || row.so_no || '')
  const lineId = Number(row.so_line_id || 0)
  kitSoLineIds.value = lineId > 0 ? [lineId] : []
  kitOpen.value = true
}

async function onKitUpdated() {
  await Promise.all([loadBoard(), loadKpi()])
}

function goPool() {
  void router.push('/planning/pmc-pool')
}
function goMaterialNext() {
  const q = keyword.value.trim()
  void router.push(
    q
      ? { path: '/warehouse/material-progress', query: { q, beat: 'today' } }
      : { path: '/warehouse/material-progress', query: { beat: 'today' } },
  )
}
function goMcNext() {
  const q = keyword.value.trim()
  void router.push(q ? { path: '/planning/mc-workbench', query: { q } } : '/planning/mc-workbench')
}

async function onNotifyWarehouse() {
  beatNotifyLoading.value = true
  try {
    const res = await notifyPmcBeatWarehouse('', true)
    const n = Number(res.pushed || 0)
    const openMo = Number(res.summary?.today_open_mo_count || 0)
    if (res.skipped === 'no_open_work') {
      ElMessage.info('今日优先暂无待发/待调拨，无需提醒')
    } else if (n > 0) {
      ElMessage.success(`已推送仓库待办 ${n} 人（今日优先 ${openMo} 单）`)
    } else if (res.skipped === 'no_recipients') {
      ElMessage.warning('没有可接收的仓库/PMC 账号')
    } else {
      ElMessage.info('同内容未读待办已存在，未重复推送')
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '推送失败')
  } finally {
    beatNotifyLoading.value = false
  }
}

function todayStr() {
  const d = new Date()
  const m = `${d.getMonth() + 1}`.padStart(2, '0')
  const day = `${d.getDate()}`.padStart(2, '0')
  return `${d.getFullYear()}-${m}-${day}`
}

function addDays(ymd: string, n: number) {
  const [y, m, d] = ymd.split('-').map(Number)
  const dt = new Date(y, m - 1, d)
  dt.setDate(dt.getDate() + n)
  const mm = `${dt.getMonth() + 1}`.padStart(2, '0')
  const dd = `${dt.getDate()}`.padStart(2, '0')
  return `${dt.getFullYear()}-${mm}-${dd}`
}

const loading = ref(false)
const kpiLoading = ref(false)
const boardLoading = ref(false)
const saving = ref(false)
const releasingId = ref(0)
const orderActingId = ref(0)
const beatNotifyLoading = ref(false)
const lockingKey = ref('')
const stage = ref<'smt' | 'dip' | 'assy'>('smt')
const keyword = ref('')
/** 空=全部；unreleased=已排/暂停；released=已下达/生产中/完工（含欠料下达） */
const releaseFilter = ref<'' | 'released' | 'unreleased'>('')
const anchorDate = ref(todayStr())
const dayCount = ref(5)
const tasks = ref<PmcTask[]>([])
const kpi = ref<PmcKpi | null>(null)
const meta = ref<PmcMeta | null>(null)
const boardKpi = ref<PmcBoardKpi | null>(null)
const boardTableRef = ref<{ $el?: HTMLElement } | null>(null)
let boardSortable: Sortable | null = null
let boardSortBinding = false

type PmcBoardKpi = NonNullable<PmcKpi['smt']>
const stageLabel = computed(() => {
  if (stage.value === 'dip') return 'DIP'
  if (stage.value === 'assy') return '组装'
  return 'SMT'
})

const editOpen = ref(false)

const autoEnabled = ref(false)
const autoAllowShortage = ref(true)
const autoPriority = ref('due_date')
const autoPriorityOptions = ref<Array<{ value: string; label: string }>>([
  { value: 'due_date', label: '交期优先' },
  { value: 'sort_order', label: '现有顺序' },
  { value: 'kit_ready_first', label: '齐套优先' },
])
const autoSaving = ref(false)
const autoRunning = ref(false)
const autoOpenExc = ref(0)
const autoLogOpen = ref(false)
const autoLogLoading = ref(false)
const autoLogFilter = ref('')
const autoEvents = ref<PmcAutoEvent[]>([])
let autoHydrating = false

const editForm = reactive({
  id: 0,
  stage: 'smt',
  smt_line_no: '',
  dip_line_no: '',
  pick_date: '',
  due_date: '',
  std_uph: undefined as number | undefined,
  std_uph_t: undefined as number | undefined,
  std_uph_b: undefined as number | undefined,
  material_status: 'unknown',
  remark: '',
})
const editStage = computed(() => String(editForm.stage || '').toLowerCase())

function formatUph(row: PmcTask) {
  const t = row.std_uph_t
  const b = row.std_uph_b
  if (row.stage === 'smt' && (t != null || b != null)) {
    const ts = t != null ? `T${t}` : 'T—'
    const bs = b != null ? `B${b}` : 'B—'
    return `${ts}/${bs}`
  }
  return row.std_uph ?? '—'
}

const dayColumns = computed(() => {
  const start = anchorDate.value || todayStr()
  const n = Math.max(3, Math.min(10, Number(dayCount.value) || 5))
  return Array.from({ length: n }, (_, i) => addDays(start, i))
})

const smtLineOptions = computed<PmcLineOpt[]>(() => meta.value?.smt_lines || [])
const dipLineOptions = computed<PmcLineOpt[]>(() => meta.value?.dip_lines || [])
const assyLineOptions = computed<PmcLineOpt[]>(() => meta.value?.assy_lines || [])
const lineOptions = computed<PmcLineOpt[]>(() => {
  if (stage.value === 'dip') return dipLineOptions.value
  if (stage.value === 'assy') return assyLineOptions.value
  return smtLineOptions.value
})

const overloadedLines = computed(() => {
  const load =
    stage.value === 'dip'
      ? kpi.value?.dip_load
      : stage.value === 'assy'
        ? kpi.value?.assy_load
        : kpi.value?.smt_load
  return (load || []).filter((x) => x.overloaded).map((x) => x.line_name || x.line_no)
})

function dayLabel(ymd: string) {
  const parts = ymd.split('-')
  const isToday = ymd === todayStr()
  return `${Number(parts[1])}/${Number(parts[2])}${isToday ? '*' : ''}`
}

function lineLabel(row: PmcTask) {
  const no = (row.line_no || '').trim()
  const name = (row.line_name || '').trim()
  const garbled = !name || name.includes('?') || name.includes('\uFFFD')
  if (!garbled && name && name !== no) return `${no || name} · ${name}`
  // 主数据兜底
  const hit = lineOptions.value.find((l) => l.line_no === no)
  const official = ((hit?.line_name as string) || '').trim()
  if (official) return `${no} · ${official}`
  return no || name || '—'
}

function isOverdue(due: string) {
  if (!due || due.length < 10) return false
  return due.slice(0, 10) < todayStr()
}

function lockKey(row: { so_id?: number | null; so_line_id?: number | null }) {
  return `${row.so_id || 0}:${row.so_line_id || 0}`
}

function lockLabel(row: PmcKitLock) {
  if (row.locked) return row.material_lock_status_label || '已锁'
  return '未锁'
}
function lockTag(row: PmcKitLock) {
  return row.locked ? 'success' : 'info'
}
function isKitShortage(row: PmcKitLock & { kit_shortage?: boolean; shortage_count?: number }) {
  if (row.kit_shortage) return true
  const st = (row.mc_kit_status || '').trim()
  if (st === 'partial' || st === 'shortage' || st === 'short') return true
  return Number(row.shortage_count || 0) > 0
}
function isShortageReleased(row: PmcKitLock & { status?: string; kit_shortage?: boolean; shortage_count?: number }) {
  const st = (row.status || '').trim()
  if (st !== 'released' && st !== 'running' && st !== 'done') return false
  return isKitShortage(row)
}
function kitLabel(row: PmcKitLock & { material_status?: string; status?: string }) {
  if (isShortageReleased(row)) return row.mc_kit_status_label || '欠料'
  if (row.mc_kit_status_label) return row.mc_kit_status_label
  if (row.locked) return '已锁'
  return '未运算'
}
function kitTag(row: PmcKitLock) {
  const st = (row.mc_kit_status || '').trim()
  if (st === 'ready') return 'success'
  if (st === 'partial') return 'warning'
  if (st === 'shortage' || st === 'short') return 'danger'
  if (isKitShortage(row)) return 'danger'
  return 'info'
}

function statusTag(st: string) {
  if (st === 'released' || st === 'running') return 'success'
  if (st === 'hold') return 'warning'
  if (st === 'done') return 'info'
  return ''
}

function rateClass(rate?: number | null) {
  if (rate == null) return ''
  if (rate >= 100) return 'rate-ok'
  if (rate >= 80) return 'rate-warn'
  return 'rate-bad'
}

function rowClass({ row }: { row: PmcTask }) {
  const bits: string[] = []
  if (isOverdue(row.due_date) && row.status !== 'done') bits.push('row-late')
  if (isKitShortage(row)) bits.push('row-shortage')
  return bits.join(' ')
}

function shiftDays(delta: number) {
  anchorDate.value = addDays(anchorDate.value || todayStr(), delta)
}

async function loadMeta() {
  if (!meta.value) meta.value = await fetchPmcMeta()
}

async function loadKpi() {
  kpiLoading.value = true
  try {
    kpi.value = await fetchPmcKpi(todayStr())
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : 'KPI 加载失败')
  } finally {
    kpiLoading.value = false
  }
}

async function loadBoard() {
  boardLoading.value = true
  try {
    const res = await fetchPmcBoard(
      stage.value,
      todayStr(),
      keyword.value.trim(),
      releaseFilter.value || '',
    )
    tasks.value = sortPmcBoardTasks(res.items || [])
    boardKpi.value = res.kpi
    await nextTick()
    bindBoardSortable()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '看板加载失败')
  } finally {
    boardLoading.value = false
  }
}

function plannedFlag(row: PmcTask) {
  return Number(row.day_qty_sum || 0) > 0
}

function destroyBoardSortable() {
  boardSortable?.destroy()
  boardSortable = null
}

function bindBoardSortable() {
  destroyBoardSortable()
  const root = boardTableRef.value?.$el
  const tbody = root?.querySelector?.('.el-table__body-wrapper tbody') as HTMLElement | null
  if (!tbody) return
  boardSortable = Sortable.create(tbody, {
    handle: '.sch-drag-handle:not(.disabled)',
    animation: 150,
    ghostClass: 'sch-row-ghost',
    chosenClass: 'sch-row-chosen',
    dragClass: 'sch-row-drag',
    filter: '.sch-drag-handle.disabled',
    preventOnFilter: true,
    onMove(evt) {
      const fromIdx = [...evt.from.children].indexOf(evt.dragged)
      const toIdx = [...evt.to.children].indexOf(evt.related)
      const a = tasks.value[fromIdx]
      const b = tasks.value[toIdx]
      if (!a?.line_no || !b?.line_no) return false
      if (a.line_no !== b.line_no) return false
      // 有日计划 / 无日计划两组不要互拖，避免刷新后被看板排序打回
      return plannedFlag(a) === plannedFlag(b)
    },
    async onEnd(evt) {
      const oldIndex = evt.oldIndex
      const newIndex = evt.newIndex
      if (oldIndex == null || newIndex == null || oldIndex === newIndex) return
      if (boardSortBinding || orderActingId.value) {
        await loadBoard()
        return
      }
      const list = [...tasks.value]
      const [moved] = list.splice(oldIndex, 1)
      if (!moved?.line_no) {
        await loadBoard()
        return
      }
      list.splice(newIndex, 0, moved)
      const line = String(moved.line_no)
      const planned = plannedFlag(moved)
      // 仅提交该线、同「有无日计划」组在新视觉顺序下的 id
      const ids = list
        .filter((t) => String(t.line_no || '') === line && plannedFlag(t) === planned)
        .map((t) => Number(t.id))
        .filter((id) => id > 0)
      if (ids.length < 2) {
        await loadBoard()
        return
      }
      boardSortBinding = true
      orderActingId.value = moved.id
      tasks.value = list
      try {
        await pmcReorderTasks(ids)
        ElMessage.success('顺序已更新')
        await loadBoard()
      } catch (e) {
        ElMessage.error(e instanceof Error ? e.message : '调整顺序失败')
        await loadBoard()
      } finally {
        orderActingId.value = 0
        boardSortBinding = false
      }
    },
  })
}

async function loadAuto() {
  try {
    autoHydrating = true
    const res = await fetchPmcAuto()
    autoEnabled.value = !!res.settings?.enabled
    autoAllowShortage.value = res.settings?.allow_shortage_release === true
    autoPriority.value = res.settings?.priority || 'due_date'
    if (res.priority_options?.length) autoPriorityOptions.value = res.priority_options
    autoOpenExc.value = Number(res.open_exception_count || 0)
  } catch {
    /* 无权限或未就绪时不挡指挥台 */
  } finally {
    autoHydrating = false
  }
}

async function persistAuto(patch: Record<string, unknown>, okMsg = '已保存自动策略') {
  if (autoHydrating) return
  autoSaving.value = true
  try {
    const res = await savePmcAuto(patch)
    autoEnabled.value = !!res.settings?.enabled
    autoAllowShortage.value = res.settings?.allow_shortage_release === true
    autoPriority.value = res.settings?.priority || 'due_date'
    ElMessage.success(okMsg)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
    await loadAuto()
  } finally {
    autoSaving.value = false
  }
}

async function onAutoToggle(val: string | number | boolean) {
  await persistAuto({ enabled: !!val }, val ? '已开启自动处理' : '已关闭自动处理')
}

async function onAutoPriorityChange(val: string) {
  await persistAuto({ priority: val }, '已更新优先级策略')
}

async function onAutoShortageChange(val: string | number | boolean) {
  await persistAuto({ allow_shortage_release: !!val }, '已更新欠料下达策略')
}

async function onAutoRun() {
  autoRunning.value = true
  try {
    const res = await runPmcAutoTick()
    ElMessage.success(
      `本轮：下达 ${res.released || 0} · 跳过 ${res.skipped_n || 0} · 异常 ${res.errors || 0}`,
    )
    await Promise.all([reload(), loadAuto()])
    if (autoLogOpen.value) await loadAutoEvents()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '自动处理失败')
  } finally {
    autoRunning.value = false
  }
}

async function openAutoLog() {
  autoLogOpen.value = true
  await loadAutoEvents()
}

async function loadAutoEvents() {
  autoLogLoading.value = true
  try {
    const res = await fetchPmcAutoEvents({ status: autoLogFilter.value, limit: 200 })
    autoEvents.value = res.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '履历加载失败')
  } finally {
    autoLogLoading.value = false
  }
}

async function onResolveExc(row: PmcAutoEvent) {
  try {
    await resolvePmcAutoException(row.id, '人工已处理')
    ElMessage.success('已标记处理')
    await Promise.all([loadAutoEvents(), loadAuto()])
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '标记失败')
  }
}

async function reload() {
  loading.value = true
  try {
    await loadMeta()
    await Promise.all([loadKpi(), loadBoard(), loadAuto()])
  } finally {
    loading.value = false
  }
}

function openEdit(row: PmcTask) {
  editForm.id = row.id
  editForm.stage = row.stage || 'smt'
  const smtNo = (row.smt_line_no || (row.stage === 'smt' ? row.line_no : '') || '').trim()
  const dipNo = (row.dip_line_no || (row.stage === 'dip' ? row.line_no : row.peer_line_no) || '').trim()
  editForm.smt_line_no = smtNo
  editForm.dip_line_no = dipNo
  editForm.pick_date = row.pick_date
  editForm.due_date = row.due_date
  editForm.std_uph = row.std_uph ?? undefined
  editForm.std_uph_t = row.std_uph_t ?? undefined
  editForm.std_uph_b = row.std_uph_b ?? undefined
  editForm.material_status = row.material_status || 'unknown'
  editForm.remark = row.remark || ''
  editOpen.value = true
}

async function doEdit() {
  saving.value = true
  try {
    const smtNo = String(editForm.smt_line_no || '').trim()
    const dipNo = String(editForm.dip_line_no || '').trim()
    const smtLine = smtLineOptions.value.find((l) => l.line_no === smtNo)
    const dipLine = dipLineOptions.value.find((l) => l.line_no === dipNo)
    const uphPatch =
      editStage.value === 'smt'
        ? { std_uph_t: editForm.std_uph_t, std_uph_b: editForm.std_uph_b }
        : { std_uph: editForm.std_uph }
    await pmcUpdateTask(editForm.id, {
      smt_line_no: smtNo,
      smt_line_name: (smtLine?.line_name as string) || smtNo,
      dip_line_no: dipNo,
      dip_line_name: (dipLine?.line_name as string) || dipNo,
      pick_date: editForm.pick_date,
      due_date: editForm.due_date,
      ...uphPatch,
      material_status: editForm.material_status,
      remark: editForm.remark,
    })
    editOpen.value = false
    ElMessage.success('已保存')
    await loadBoard()
    await loadKpi()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onLock(row: { so_id?: number | null; so_line_id?: number | null; material_code?: string }) {
  if (!row.so_id || !row.so_line_id) {
    ElMessage.warning('缺少销售订单行')
    return
  }
  const key = lockKey(row)
  lockingKey.value = key
  try {
    const res = await pmcLockLine(row.so_id, row.so_line_id)
    const kit = res.mc_kit_status_label || ''
    if (res.already_locked) {
      ElMessage.info(`已锁料 ${res.lock_no || ''} ${kit}`.trim())
    } else if (res.partial) {
      ElMessage.warning(`已部分锁料 ${res.lock_no || ''}（缺料 ${res.shortage_count || 0} 项）`)
    } else {
      ElMessage.success(`已锁料 ${res.lock_no || ''} ${kit}`.trim())
    }
    await reload()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '锁料失败')
  } finally {
    lockingKey.value = ''
  }
}

async function onUnlock(row: { so_id?: number | null; so_line_id?: number | null }) {
  if (!row.so_id || !row.so_line_id) return
  try {
    await ElMessageBox.confirm('解锁后释放该机型行占库，确认？', '解锁', { type: 'warning' })
  } catch {
    return
  }
  lockingKey.value = lockKey(row)
  try {
    await pmcUnlockLine(row.so_id, row.so_line_id)
    ElMessage.success('已解锁')
    await reload()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '解锁失败')
  } finally {
    lockingKey.value = ''
  }
}

async function onRelease(row: PmcTask) {
  const tip =
    `下达 ${row.external_po_no || row.so_no} / ${row.material_code} 到 ${row.line_no}？\n` +
    `将自动运算锁料：齐套→建备料/发料计划并提醒仓库调拨与生产领料；欠料→只进 MC 工作台，不建备料计划。`
  try {
    await ElMessageBox.confirm(tip, '下达确认', { type: 'warning' })
  } catch {
    return
  }
  releasingId.value = row.id
  try {
    const res = await pmcRelease(row.id)
    const shortageReleased = Boolean(res.kit_partial || res.mc_notice)
    const parts: string[] = []
    if (res.mo_no) {
      parts.push(res.created ? `已下达 ${res.mo_no}` : `已挂接 ${res.mo_no}`)
    } else if (shortageReleased) {
      parts.push('欠料已下达')
    } else {
      parts.push('已下达')
    }
    if (res.plan_no) parts.push(`计划 ${res.plan_no}`)
    if (res.lock?.lock_no) {
      parts.push(res.lock.already_locked ? `锁料 ${res.lock.lock_no}` : `新锁 ${res.lock.lock_no}`)
    }
    const docs = res.issue_docs || []
    if (docs.length) {
      parts.push(`发料 ${docs.map((d) => d.doc_no).filter(Boolean).join('/') || docs.length + '单'}`)
    }
    if (shortageReleased) {
      ElMessage.warning(`${parts.join(' · ')}（已通知 MC，未建备料/发料）`)
    } else {
      ElMessage.success(parts.join(' · '))
    }
    await reload()
    const ctx = {
      q: String(row.external_po_no || row.so_no || res.mo_no || '').trim(),
      so_id: row.so_id,
      mo_no: res.mo_no,
    }
    if (shortageReleased) {
      await offerNextStep(
        router,
        NextStepPresets.afterReleaseShortage(ctx, res.mc_notice?.shortage_summary || ''),
      )
    } else if (docs.length || res.created || res.mo_no) {
      await offerNextStep(router, NextStepPresets.afterReleaseOk(ctx))
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下达失败')
  } finally {
    releasingId.value = 0
  }
}

async function onUnassign(row: PmcTask) {
  try {
    await ElMessageBox.confirm(`撤回线体 ${row.line_no}？任务回到待排池。`, '撤回', { type: 'warning' })
  } catch {
    return
  }
  try {
    await pmcUnassign(row.id)
    ElMessage.success('已撤回')
    await reload()
    await offerNextStep(router, NextStepPresets.afterUnassign())
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '撤回失败')
  }
}

async function onBumpFront(row: PmcTask) {
  if (!row.line_no) {
    ElMessage.warning('未挂线，无法置顶')
    return
  }
  orderActingId.value = row.id
  try {
    await pmcBumpFront(row.id)
    ElMessage.success('已加急置顶到本线最前')
    await loadBoard()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '置顶失败')
  } finally {
    orderActingId.value = 0
  }
}

const daySaving = new Set<string>()
async function onDayChange(row: PmcTask, day: string, qty: number | undefined) {
  const key = `${row.id}:${day}`
  if (daySaving.has(key)) return
  const next = Number(qty || 0)
  const prev = Number(row.day_qty?.[day] || 0)
  if (next === prev) return
  daySaving.add(key)
  try {
    const updated = await pmcSetDayQty(row.id, day, next)
    const idx = tasks.value.findIndex((r) => r.id === row.id)
    if (idx >= 0) {
      tasks.value[idx] = {
        ...tasks.value[idx],
        ...updated,
        actual_today: tasks.value[idx].actual_today,
        achieve_rate: tasks.value[idx].achieve_rate,
        plan_today: Number(updated.day_qty?.[todayStr()] || 0),
      }
      tasks.value = sortPmcBoardTasks(tasks.value)
    }
    await loadKpi()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存日产量失败')
    await loadBoard()
  } finally {
    daySaving.delete(key)
  }
}

watch(stage, () => {
  void loadBoard()
})

function seedKeywordFromRoute() {
  const q = String(route.query.q || route.query.so_no || '').trim()
  if (q) keyword.value = q
}

watch(
  () => [route.query.q, route.query.so_no, route.query.so_id],
  (now) => {
    seedKeywordFromRoute()
    // 仅深链带参进入时重拉；页签切回（无参）不刷，保留界面
    const has = now.some((x) => String(x ?? '').trim())
    if (!has) return
    void reload()
  },
)

usePageReload(() => {
  void reload()
})
onMounted(() => {
  seedKeywordFromRoute()
  void nextTick(() => bindBoardSortable())
})
onBeforeUnmount(() => {
  destroyBoardSortable()
})
</script>

<style scoped>
.auto-sep {
  display: inline-block;
  width: 1px;
  height: 18px;
  margin: 0 4px;
  background: var(--erp-border, #e5e7eb);
}
.auto-log-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}
.cmd-page {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: #f3f5f8;
  overflow: hidden;
}
.cmd-card {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #fff;
  border: none;
  border-radius: 0;
  overflow: hidden;
}
.cmd-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.cmd-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 14px;
  border-bottom: 1px solid var(--erp-border, #e5e7eb);
  background: #fafbfc;
  flex-shrink: 0;
}
.cmd-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}
.cmd-title h2 {
  margin: 0;
  font-size: 17px;
  font-weight: 650;
  white-space: nowrap;
}
.cmd-sub {
  color: var(--erp-text-muted, #64748b);
  font-size: 12px;
  white-space: nowrap;
}
.cmd-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.cmd-kpi {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 6px;
  padding: 6px 14px;
  border-bottom: 1px solid var(--erp-border, #e5e7eb);
  flex-shrink: 0;
}
.kpi-item {
  min-width: 0;
  padding: 4px 8px;
  background: #f5f7fa;
  border-radius: 4px;
}
.kpi-link {
  cursor: pointer;
}
.kpi-link:hover {
  background: #e8eef7;
}
.kpi-label {
  font-size: 11px;
  color: var(--erp-text-muted, #64748b);
}
.kpi-val {
  font-size: 17px;
  font-weight: 650;
  line-height: 1.2;
  margin-top: 1px;
}
.kpi-small {
  font-size: 13px;
  font-weight: 600;
}
.kpi-warn {
  background: #fef0f0;
}
.rate-ok .kpi-val,
.rate-ok {
  color: #67c23a;
}
.rate-warn .kpi-val,
.rate-warn {
  color: #e6a23c;
}
.rate-bad .kpi-val,
.rate-bad {
  color: #f56c6c;
}
.cmd-board {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  min-height: 0;
  padding: 6px 14px 8px;
  overflow: hidden;
}
.board-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 4px;
  flex-shrink: 0;
}
.board-scroll {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.cell-stack {
  display: flex;
  flex-direction: column;
  line-height: 1.25;
  gap: 1px;
}
.cell-stack.end {
  align-items: flex-end;
}
.sch-day-input {
  width: 64px;
}
.sch-day-input :deep(.el-input__inner) {
  text-align: center;
  padding-left: 2px;
  padding-right: 2px;
}
.sch-over {
  color: #c45656;
  font-weight: 600;
}
.due-late {
  color: #c45656;
  font-weight: 600;
}
.rate-inline {
  font-size: 11px;
}
:deep(.row-late) {
  --el-table-tr-bg-color: #fff5f5;
}
:deep(.row-shortage) {
  --el-table-tr-bg-color: #fff7e6;
}
:deep(.row-shortage.row-late) {
  --el-table-tr-bg-color: #ffece8;
}
.sch-drag-handle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  cursor: grab;
  color: #94a3b8;
  letter-spacing: -2px;
  user-select: none;
  border-radius: 4px;
  font-size: 12px;
  line-height: 1;
}
.sch-drag-handle:hover {
  color: #334155;
  background: #eef2f7;
}
.sch-drag-handle:active {
  cursor: grabbing;
}
.sch-drag-handle.disabled {
  cursor: not-allowed;
  opacity: 0.35;
}
:deep(.sch-row-ghost) {
  opacity: 0.55;
  background: #e8f1ff !important;
}
:deep(.sch-row-chosen) {
  background: #f5f9ff !important;
}
:deep(tr.sch-row-drag) {
  opacity: 0.92;
}
.muted {
  color: var(--erp-text-muted, #64748b);
  font-size: 12px;
}
@media (max-width: 1200px) {
  .cmd-kpi {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
</style>
