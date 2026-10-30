<template>
  <div class="coord">
    <header class="coord-bar">
      <div class="coord-bar-left">
        <h2 class="coord-title">生产统筹</h2>
        <span class="coord-sub">SMT → DIP → 涂覆 → 测试 → 组装 → 包装 → 仓库</span>
      </div>
      <div class="coord-bar-right">
        <el-date-picker
          v-model="workDate"
          type="date"
          value-format="YYYY-MM-DD"
          size="small"
          :clearable="false"
          @change="load"
        />
        <el-radio-group v-model="shift" size="small" @change="load">
          <el-radio-button value="day">白班</el-radio-button>
          <el-radio-button value="night">晚班</el-radio-button>
        </el-radio-group>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
        <el-button v-if="canEdit" size="small" plain :loading="seeding" @click="onSeedAll">
          花名册带入
        </el-button>
      </div>
    </header>

    <div v-if="board" class="coord-strip">
      <span>线 {{ board.summary.line_count }}</span>
      <span>实到 {{ board.summary.headcount_present }}/{{ board.summary.headcount_plan }}</span>
      <span :class="{ hot: board.summary.stop_count > 0 }">停线 {{ board.summary.stop_count }}</span>
      <span :class="{ hot: board.summary.warn_count > 0 }">预警 {{ board.summary.warn_count }}</span>
      <span class="sep">|</span>
      <span>人工 {{ money(board.summary.labor_cost) }}</span>
      <span>产值 {{ money(board.summary.output_value) }}</span>
      <span :class="{ hot: Number(board.summary.profit || 0) < 0 }">
        利润 {{ money(board.summary.profit) }}
      </span>
    </div>

    <div v-loading="loading" class="coord-body">
      <!-- 工序链横表 -->
      <div class="proc-wrap">
        <table class="proc-table">
          <thead>
            <tr>
              <th class="th-proc">工序</th>
              <th
                v-for="col in processCards"
                :key="col.process"
                :class="{ on: activeProcess === col.process, hot: col.stopCount > 0 }"
                @click="selectProcess(col.process)"
              >
                {{ col.process_label }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td class="th-proc">线数</td>
              <td
                v-for="col in processCards"
                :key="`${col.process}-n`"
                :class="{ on: activeProcess === col.process }"
                @click="selectProcess(col.process)"
              >
                {{ col.lineCount }}
              </td>
            </tr>
            <tr>
              <td class="th-proc">实到</td>
              <td
                v-for="col in processCards"
                :key="`${col.process}-p`"
                :class="{ on: activeProcess === col.process }"
                @click="selectProcess(col.process)"
              >
                {{ col.present }}/{{ col.plan || '—' }}
              </td>
            </tr>
            <tr>
              <td class="th-proc">人工</td>
              <td
                v-for="col in processCards"
                :key="`${col.process}-l`"
                :class="{ on: activeProcess === col.process }"
                @click="selectProcess(col.process)"
              >
                {{ money(col.laborCost) }}
              </td>
            </tr>
            <tr>
              <td class="th-proc">产值</td>
              <td
                v-for="col in processCards"
                :key="`${col.process}-o`"
                :class="{ on: activeProcess === col.process }"
                @click="selectProcess(col.process)"
              >
                {{ money(col.outputValue) }}
              </td>
            </tr>
            <tr>
              <td class="th-proc">利润</td>
              <td
                v-for="col in processCards"
                :key="`${col.process}-f`"
                :class="{ on: activeProcess === col.process, hot: col.profit < 0 }"
                @click="selectProcess(col.process)"
              >
                {{ money(col.profit) }}
              </td>
            </tr>
            <tr>
              <td class="th-proc">停线</td>
              <td
                v-for="col in processCards"
                :key="`${col.process}-s`"
                :class="{ on: activeProcess === col.process, hot: col.stopCount > 0 }"
                @click="selectProcess(col.process)"
              >
                {{ col.stopCount }}
              </td>
            </tr>
          </tbody>
        </table>
        <div class="proc-hint">
          <el-button
            v-if="activeProcess"
            text
            type="primary"
            size="small"
            @click="activeProcess = ''"
          >
            显示全部线体
          </el-button>
          <span v-else class="muted">点上方工序可筛选线体</span>
        </div>
      </div>

      <!-- 线体表 -->
      <div class="line-wrap">
        <div class="line-head">
          <span class="line-head-title">
            {{ activeCol?.process_label || '全部线体' }}
            <span class="muted">（{{ tableLines.length }}）</span>
          </span>
        </div>
        <el-table
          :data="tableLines"
          size="small"
          border
          :height="lineTableHeight"
          class="line-table"
          empty-text="暂无线体"
          @row-click="openLine"
        >
          <el-table-column label="线体" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="line-name">{{ row.line_name || shortLine(row.line_no) }}</span>
              <span class="muted code">{{ shortLine(row.line_no) }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="!activeProcess" label="工序" width="72" prop="process_label" />
          <el-table-column label="班长" width="88" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.leader?.name || (isStaffed(row) ? '未指定' : '—') }}
            </template>
          </el-table-column>
          <el-table-column label="实到/编制" width="96" align="right">
            <template #default="{ row }">
              {{ row.headcount_present }}/{{ isStaffed(row) ? row.headcount_plan : '—' }}
            </template>
          </el-table-column>
          <el-table-column label="人工" width="88" align="right">
            <template #default="{ row }">{{ money(row.labor_cost) }}</template>
          </el-table-column>
          <el-table-column label="产值" width="100" align="right">
            <template #default="{ row }">{{ money(row.output_value) }}</template>
          </el-table-column>
          <el-table-column label="利润" width="100" align="right">
            <template #default="{ row }">
              <span :class="{ hot: Number(row.profit || 0) < 0 }">{{ money(row.profit) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="在制" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">
              <template v-if="row.orders.length">
                {{ row.orders[0].so_no || row.orders[0].mo_no }}
                <span v-if="row.order_count > 1" class="muted"> +{{ row.order_count - 1 }}</span>
              </template>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="88">
            <template #default="{ row }">
              <span :class="`st-${cellStatus(row)}`">{{ statusLabel(row) }}</span>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <el-drawer v-model="drawerOpen" size="720px" :title="drawerTitle" destroy-on-close>
      <template v-if="current">
        <div class="drawer-econ">
          <span>人工 {{ money(current.labor_cost) }}</span>
          <span>产值 {{ money(current.output_value) }}</span>
          <span :class="{ hot: Number(current.profit || 0) < 0 }">利润 {{ money(current.profit) }}</span>
          <span class="muted">时薪 {{ money(current.hourly_rate) }}/时 · {{ current.shift_hours || 8 }}h</span>
        </div>
        <el-tabs v-model="tab">
          <el-tab-pane label="人员" name="people">
            <div class="drawer-block">
              <div class="row">
                <span class="lbl">班组长</span>
                <el-select
                  v-if="canEdit"
                  v-model="editLeaderId"
                  filterable
                  clearable
                  remote
                  :remote-method="searchEmp"
                  :loading="empLoading"
                  placeholder="选班长"
                  style="flex: 1"
                  @change="onSaveLeader"
                >
                  <el-option
                    v-for="e in empOptions"
                    :key="e.id"
                    :label="`${e.name} (${e.employee_no})`"
                    :value="e.id"
                  />
                </el-select>
                <span v-else>{{ current.leader?.name || '未指定' }}</span>
              </div>
              <div class="row">
                <span class="lbl">编制</span>
                <el-input-number
                  v-if="canEdit"
                  v-model="editPlan"
                  :min="0"
                  size="small"
                  @change="onSavePlan"
                />
                <span v-else>{{ current.headcount_plan }}</span>
                <span class="muted" style="margin-left: 12px">
                  实到 {{ current.headcount_present }} · 请假 {{ current.headcount_leave }}
                </span>
              </div>
              <el-button v-if="canEdit" size="small" plain :loading="seeding" @click="onSeedLine">
                本线花名册带入
              </el-button>
            </div>
            <el-table
              v-if="current.people.length"
              :data="current.people"
              size="small"
              border
              max-height="420"
            >
              <el-table-column prop="name" label="姓名" width="90" />
              <el-table-column prop="employee_no" label="工号" width="100" />
              <el-table-column label="角色" width="72">
                <template #default="{ row }">{{ row.role === 'leader' ? '班长' : '员工' }}</template>
              </el-table-column>
              <el-table-column label="状态" width="72">
                <template #default="{ row }">
                  <span :class="{ leave: row.on_leave }">{{ row.on_leave ? '请假' : '在岗' }}</span>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="未排班。可点「本线花名册带入」或指定班长。" :image-size="64" />
          </el-tab-pane>

          <el-tab-pane label="订单" name="orders">
            <el-table
              v-if="current.orders.length"
              :data="current.orders"
              size="small"
              border
              max-height="520"
            >
              <el-table-column prop="so_no" label="销售单" width="120" show-overflow-tooltip />
              <el-table-column prop="mo_no" label="加工单" width="120" show-overflow-tooltip />
              <el-table-column prop="customer_code" label="客户" width="72" />
              <el-table-column prop="material_code" label="料号" min-width="100" show-overflow-tooltip />
              <el-table-column prop="qty" label="数量" width="64" align="right" />
              <el-table-column label="单价" width="80" align="right">
                <template #default="{ row }">{{ money(row.unit_price) }}</template>
              </el-table-column>
              <el-table-column label="金额" width="88" align="right">
                <template #default="{ row }">{{ money(row.amount) }}</template>
              </el-table-column>
              <el-table-column label="操作" width="64">
                <template #default="{ row }">
                  <el-button
                    v-if="row.so_id"
                    link
                    type="primary"
                    size="small"
                    @click="goOrder(row.so_id)"
                  >
                    进度
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="本线无在制加工单" :image-size="64" />
          </el-tab-pane>

          <el-tab-pane label="异常" name="exc">
            <div class="drawer-block flags-row">
              <span>开修 {{ current.repair_open }}</span>
              <span>AOI FAIL {{ current.aoi_fail }}</span>
              <span>ICT FAIL {{ current.ict_fail }}</span>
            </div>
            <el-table
              v-if="current.repairs.length"
              :data="current.repairs"
              size="small"
              border
              max-height="280"
            >
              <el-table-column prop="barcode" label="板码" min-width="120" show-overflow-tooltip />
              <el-table-column prop="fail_station" label="站" width="64" />
              <el-table-column prop="status" label="状态" width="80" />
              <el-table-column label="操作" width="72">
                <template #default="{ row }">
                  <el-button link type="primary" size="small" @click="goRepair(row.barcode)">
                    查单
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="无开着的维修单" :image-size="48" />

            <div class="stop-panel">
              <div class="stop-title">停线</div>
              <template v-if="current.stop">
                <p class="stop-reason">{{ current.stop.reason }}</p>
                <p class="muted">
                  {{ current.stop.opened_by }} · {{ formatTime(current.stop.opened_at) }}
                </p>
                <el-button
                  v-if="canEdit"
                  type="success"
                  size="small"
                  :loading="stopping"
                  @click="onRelease"
                >
                  复线
                </el-button>
              </template>
              <template v-else>
                <p class="muted">未停线。异常不会自动停线，需人工确认。</p>
                <el-input
                  v-if="canEdit"
                  v-model="stopReason"
                  type="textarea"
                  :rows="2"
                  placeholder="停线原因"
                />
                <el-button
                  v-if="canEdit"
                  type="danger"
                  size="small"
                  style="margin-top: 8px"
                  :loading="stopping"
                  :disabled="!stopReason.trim()"
                  @click="onStop"
                >
                  确认停线
                </el-button>
              </template>
            </div>
          </el-tab-pane>
        </el-tabs>
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  fetchBattlefield,
  openBattlefieldStop,
  releaseBattlefieldStop,
  saveBattlefieldRoster,
  seedBattlefieldRoster,
  type BattlefieldBoard,
  type BattlefieldLine,
} from '@/api/production'
import { fetchHrEmployees, type HrEmployee } from '@/api/hr'
import { usePerms } from '@/composables/usePerms'
import { useAuthStore } from '@/stores/auth'
import { usePageReload } from '@/composables/usePageReload'

const router = useRouter()
const { can } = usePerms()
const auth = useAuthStore()

const canEdit = computed(() => {
  if (can('prd-battlefield', 'edit')) return true
  const role = auth.user?.role || ''
  return ['admin', 'pmc', 'production', 'planner'].includes(role)
})

function todayStr() {
  const d = new Date()
  const m = `${d.getMonth() + 1}`.padStart(2, '0')
  const day = `${d.getDate()}`.padStart(2, '0')
  return `${d.getFullYear()}-${m}-${day}`
}

const workDate = ref(todayStr())
const shift = ref('day')
const loading = ref(false)
const seeding = ref(false)
const stopping = ref(false)
const board = ref<BattlefieldBoard | null>(null)
const activeProcess = ref('')
const drawerOpen = ref(false)
const current = ref<BattlefieldLine | null>(null)
const tab = ref('people')
const stopReason = ref('')
const editLeaderId = ref<number | undefined>()
const editPlan = ref(0)
const empOptions = ref<HrEmployee[]>([])
const empLoading = ref(false)
const lineTableHeight = ref(420)

function syncLineTableHeight() {
  // 顶栏+工序表约占 280，余下给线体表
  lineTableHeight.value = Math.max(280, window.innerHeight - 360)
}

const activeCol = computed(() =>
  (board.value?.columns || []).find((c) => c.process === activeProcess.value),
)

const tableLines = computed(() => {
  const all = board.value?.lines || []
  if (!activeProcess.value) return all
  return all.filter((L) => L.process === activeProcess.value)
})

const processCards = computed(() =>
  (board.value?.columns || []).map((col) => {
    const lines = col.lines || []
    const plan = lines.reduce((s, L) => s + Number(L.headcount_plan || 0), 0)
    const present = lines.reduce((s, L) => s + Number(L.headcount_present || 0), 0)
    const orderCount = lines.reduce((s, L) => s + Number(L.order_count || 0), 0)
    const warnCount = lines.filter((L) => L.status === 'warn').length
    const stopCount = lines.filter((L) => L.status === 'stopped' || L.stop).length
    const staffed = lines.some((L) => isStaffed(L))
    const laborCost = Number(col.labor_cost ?? lines.reduce((s, L) => s + Number(L.labor_cost || 0), 0))
    const outputValue = Number(
      col.output_value ?? lines.reduce((s, L) => s + Number(L.output_value || 0), 0),
    )
    const profit = Number(col.profit ?? outputValue - laborCost)
    return {
      process: col.process,
      process_label: col.process_label,
      lineCount: lines.length,
      plan,
      present,
      orderCount,
      warnCount,
      stopCount,
      staffed,
      laborCost,
      outputValue,
      profit,
    }
  }),
)

const drawerTitle = computed(() => {
  const L = current.value
  if (!L) return '线体'
  return `${L.process_label} · ${L.line_name || L.line_no}`
})

function selectProcess(proc: string) {
  activeProcess.value = activeProcess.value === proc ? '' : proc
}

function isStaffed(line: BattlefieldLine) {
  return (
    !!line.leader ||
    (line.people && line.people.length > 0) ||
    Number(line.headcount_plan || 0) > 0 ||
    Number(line.headcount_present || 0) > 0
  )
}

function cellStatus(line: BattlefieldLine) {
  if (line.stop || line.status === 'stopped') return 'stopped'
  if (line.status === 'warn') return 'warn'
  if (!isStaffed(line)) return 'idle'
  return 'ok'
}

function statusLabel(line: BattlefieldLine) {
  const s = cellStatus(line)
  if (s === 'stopped') return '停线'
  if (s === 'warn') return '预警'
  if (s === 'idle') return '未排班'
  return '正常'
}

function shortLine(code: string) {
  const parts = (code || '').split(/[\/\-]/)
  return parts[parts.length - 1] || code
}

function money(v: number | string | null | undefined) {
  const n = Number(v || 0)
  if (!Number.isFinite(n)) return '0'
  return n.toLocaleString('zh-CN', { maximumFractionDigits: 0 })
}

function formatTime(v: string) {
  if (!v) return '—'
  return v.includes('T') ? v.replace('T', ' ').slice(0, 19) : v.slice(0, 19)
}

async function load() {
  loading.value = true
  try {
    board.value = await fetchBattlefield({ work_date: workDate.value, shift: shift.value })
    if (activeProcess.value && !board.value.columns.some((c) => c.process === activeProcess.value)) {
      activeProcess.value = ''
    }
    if (current.value) {
      const fresh = board.value.lines.find((x) => x.line_no === current.value!.line_no)
      if (fresh) {
        current.value = fresh
        syncEditFromCurrent()
      }
    }
  } catch (e: unknown) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function syncEditFromCurrent() {
  const L = current.value
  if (!L) return
  editLeaderId.value = L.leader?.employee_id
  editPlan.value = L.headcount_plan
  stopReason.value = ''
  if (L.leader) {
    empOptions.value = [
      {
        id: L.leader.employee_id,
        employee_no: L.leader.employee_no,
        name: L.leader.name,
      } as HrEmployee,
    ]
  }
}

function openLine(line: BattlefieldLine) {
  current.value = line
  tab.value = 'people'
  syncEditFromCurrent()
  drawerOpen.value = true
}

async function searchEmp(q: string) {
  empLoading.value = true
  try {
    const res = await fetchHrEmployees({
      keyword: q || '',
      active: 'active',
      page: 1,
      page_size: 40,
    })
    empOptions.value = res.items || []
  } catch {
    empOptions.value = []
  } finally {
    empLoading.value = false
  }
}

async function onSaveLeader() {
  if (!current.value || !canEdit.value) return
  try {
    board.value = await saveBattlefieldRoster({
      work_date: workDate.value,
      shift: shift.value,
      line_no: current.value.line_no,
      leader_employee_id: editLeaderId.value || null,
      headcount_plan: editPlan.value,
      member_ids: current.value.people.map((p) => p.employee_id),
    })
    current.value = board.value.lines.find((x) => x.line_no === current.value!.line_no) || current.value
    syncEditFromCurrent()
    ElMessage.success('班组长已更新')
  } catch (e: unknown) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  }
}

async function onSavePlan() {
  if (!current.value || !canEdit.value) return
  try {
    board.value = await saveBattlefieldRoster({
      work_date: workDate.value,
      shift: shift.value,
      line_no: current.value.line_no,
      headcount_plan: editPlan.value,
      leader_employee_id: editLeaderId.value || null,
      member_ids: current.value.people.map((p) => p.employee_id),
    })
    current.value = board.value.lines.find((x) => x.line_no === current.value!.line_no) || current.value
  } catch (e: unknown) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  }
}

async function onSeedAll() {
  try {
    await ElMessageBox.confirm('按花名册 work_line 带入各线当日名单？已有手工名单保留。', '花名册带入')
  } catch {
    return
  }
  seeding.value = true
  try {
    board.value = await seedBattlefieldRoster({ work_date: workDate.value, shift: shift.value })
    ElMessage.success('已带入')
  } catch (e: unknown) {
    ElMessage.error(e instanceof Error ? e.message : '带入失败')
  } finally {
    seeding.value = false
  }
}

async function onSeedLine() {
  if (!current.value) return
  seeding.value = true
  try {
    board.value = await seedBattlefieldRoster({
      work_date: workDate.value,
      shift: shift.value,
      line_no: current.value.line_no,
    })
    current.value = board.value.lines.find((x) => x.line_no === current.value!.line_no) || current.value
    syncEditFromCurrent()
    ElMessage.success('本线已带入')
  } catch (e: unknown) {
    ElMessage.error(e instanceof Error ? e.message : '带入失败')
  } finally {
    seeding.value = false
  }
}

async function onStop() {
  if (!current.value || !stopReason.value.trim()) return
  stopping.value = true
  try {
    await openBattlefieldStop({
      work_date: workDate.value,
      shift: shift.value,
      line_no: current.value.line_no,
      reason: stopReason.value.trim(),
      so_no: current.value.orders[0]?.so_no || '',
      mo_no: current.value.orders[0]?.mo_no || '',
    })
    await load()
    ElMessage.success('已停线')
  } catch (e: unknown) {
    ElMessage.error(e instanceof Error ? e.message : '停线失败')
  } finally {
    stopping.value = false
  }
}

async function onRelease() {
  if (!current.value?.stop) return
  stopping.value = true
  try {
    await releaseBattlefieldStop(current.value.stop.id)
    await load()
    ElMessage.success('已复线')
  } catch (e: unknown) {
    ElMessage.error(e instanceof Error ? e.message : '复线失败')
  } finally {
    stopping.value = false
  }
}

function goOrder(soId: number) {
  router.push({ path: '/orders', query: { so_id: String(soId) } })
}

function goRepair(barcode: string) {
  router.push({ path: '/orders', query: { q: barcode } })
}

onMounted(() => {
  syncLineTableHeight()
  window.addEventListener('resize', syncLineTableHeight)
  load()
})
onUnmounted(() => window.removeEventListener('resize', syncLineTableHeight))
usePageReload(load)
</script>

<style scoped>
.coord {
  height: 100%;
  min-height: calc(100vh - 96px);
  display: flex;
  flex-direction: column;
  background: var(--erp-bg-page, #eef1f6);
  color: var(--erp-text, #1f2937);
  padding: 12px 16px 16px;
  box-sizing: border-box;
}

.coord-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.coord-bar-left {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
}

.coord-title {
  margin: 0;
  font-size: 18px;
  font-weight: 650;
}

.coord-sub {
  margin: 0;
  font-size: 12px;
  color: var(--erp-text-muted, #6b7280);
}

.coord-bar-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.coord-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 14px;
  padding: 8px 12px;
  margin-bottom: 10px;
  font-size: 13px;
  background: #fff;
  border: 1px solid var(--erp-border, #e3e6eb);
  border-radius: 4px;
  font-variant-numeric: tabular-nums;
}

.coord-strip .sep {
  color: #d1d5db;
}

.muted {
  color: var(--erp-text-muted, #6b7280);
}

.hot,
.leave {
  color: #b42318;
  font-weight: 600;
}

.coord-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.proc-wrap {
  background: #fff;
  border: 1px solid var(--erp-border, #e3e6eb);
  border-radius: 4px;
  overflow: auto;
}

.proc-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}

.proc-table th,
.proc-table td {
  border: 1px solid var(--erp-border, #e3e6eb);
  padding: 8px 10px;
  text-align: center;
  cursor: pointer;
  white-space: nowrap;
}

.proc-table thead th {
  background: #f8fafc;
  font-weight: 650;
}

.proc-table .th-proc {
  text-align: left;
  background: #f8fafc;
  font-weight: 600;
  width: 56px;
  cursor: default;
}

.proc-table td.on,
.proc-table th.on {
  background: #eff6ff;
}

.proc-hint {
  padding: 4px 10px 6px;
  min-height: 28px;
}

.line-wrap {
  flex: 1;
  min-height: 240px;
  display: flex;
  flex-direction: column;
  background: #fff;
  border: 1px solid var(--erp-border, #e3e6eb);
  border-radius: 4px;
  overflow: hidden;
}

.line-head {
  padding: 8px 12px;
  border-bottom: 1px solid var(--erp-border, #e3e6eb);
  background: #f8fafc;
}

.line-head-title {
  font-size: 13px;
  font-weight: 650;
}

.line-table {
  flex: 1;
}

.line-table :deep(.el-table__row) {
  cursor: pointer;
}

.line-name {
  font-weight: 600;
  margin-right: 6px;
}

.code {
  font-family: ui-monospace, Consolas, monospace;
  font-size: 11px;
}

.st-ok {
  color: #047857;
}

.st-warn {
  color: #b45309;
  font-weight: 600;
}

.st-stopped {
  color: #b42318;
  font-weight: 600;
}

.st-idle {
  color: #6b7280;
}

.drawer-econ {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 12px;
  padding: 10px 12px;
  background: #f8fafc;
  border: 1px solid var(--erp-border, #e3e6eb);
  border-radius: 4px;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}

.drawer-block {
  margin-bottom: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.drawer-block .row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.drawer-block .lbl {
  width: 56px;
  color: var(--erp-text-muted, #6b7280);
  font-size: 13px;
}

.flags-row {
  flex-direction: row !important;
  gap: 16px !important;
  font-size: 13px;
}

.stop-panel {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--erp-border, #e3e6eb);
}

.stop-title {
  font-weight: 650;
  margin-bottom: 8px;
}

.stop-reason {
  margin: 0 0 6px;
}
</style>
