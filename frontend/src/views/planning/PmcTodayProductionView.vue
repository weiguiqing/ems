<template>
  <div class="erp-content erp-content--flush td-page">
    <div class="td-shell">
      <header class="td-head">
        <div class="td-head-main">
          <div>
            <h2>今日生产</h2>
            <p class="td-sub">
              {{ dayLabel }} · 线体对比看板
              <template v-if="smtData?.latest_at">
                · SMT 最近 {{ shortTime(smtData.latest_at) }}
                <template v-if="smtData.latest_purchase_no">
                  · {{ smtData.latest_purchase_no }}
                </template>
              </template>
            </p>
          </div>
          <div class="td-actions">
            <el-date-picker
              v-model="day"
              type="date"
              size="small"
              value-format="YYYY-MM-DD"
              placeholder="日期"
              style="width: 140px"
              :clearable="false"
              @change="reload"
            />
            <el-select
              v-model="workLineFilter"
              size="small"
              clearable
              filterable
              placeholder="全部线体"
              style="width: 168px"
              @change="onLineFilterChange"
            >
              <el-option v-for="ln in lineOptions" :key="ln" :label="ln" :value="ln" />
            </el-select>
            <el-input
              v-model="keyword"
              size="small"
              clearable
              placeholder="单号 / 料号 / 账号 / 线体"
              style="width: 210px"
              @keyup.enter="reload"
            />
            <el-button size="small" type="primary" :loading="loading" @click="reload">
              刷新
            </el-button>
          </div>
        </div>

        <div class="td-kpis">
          <div class="kpi">
            <span class="kpi-l">线体过站</span>
            <strong class="kpi-v">{{ lineData?.scan_total ?? 0 }}</strong>
          </div>
          <div class="kpi kpi-ok">
            <span class="kpi-l">良品</span>
            <strong class="kpi-v">{{ lineData?.pass_total ?? 0 }}</strong>
          </div>
          <div class="kpi kpi-ng">
            <span class="kpi-l">不良</span>
            <strong class="kpi-v">{{ lineData?.fail_total ?? 0 }}</strong>
          </div>
          <div class="kpi">
            <span class="kpi-l">线体 / 账号</span>
            <strong class="kpi-v">
              {{ lineData?.line_count ?? 0 }}
              <span class="kpi-sep">/</span>
              {{ lineData?.account_count ?? 0 }}
            </strong>
          </div>
          <div class="kpi">
            <span class="kpi-l">SMT AOI</span>
            <strong class="kpi-v">{{ smtTotalQty }}</strong>
          </div>
          <div class="kpi kpi-ng">
            <span class="kpi-l">SMT 不良</span>
            <strong class="kpi-v">{{ smtFailTotal }}</strong>
          </div>
        </div>
      </header>

      <div class="td-body" v-loading="loading">
        <!-- 上：全厂线体对比表 -->
        <section class="panel">
          <div class="panel-head">
            <div>
              <h3>线体对比</h3>
              <span class="muted">一行一线 · 点击查看该线账号明细</span>
            </div>
            <div class="proc-bar" v-if="lineChips.length">
              <span
                v-for="st in lineChips"
                :key="st.key"
                class="proc-pill"
                :class="{ dim: st.qty <= 0 }"
              >
                {{ st.label }} <b>{{ st.qty }}</b>
              </span>
            </div>
          </div>

          <el-table
            v-if="lineGroups.length"
            :data="lineGroups"
            size="small"
            border
            stripe
            highlight-current-row
            row-key="work_line"
            :current-row-key="selectedLine"
            max-height="320"
            class="line-cmp-table"
            empty-text="当日暂无线体过站"
            @current-change="onLineRowChange"
            @row-click="onLineRowClick"
          >
            <el-table-column label="线体" min-width="150" fixed show-overflow-tooltip>
              <template #default="{ row }">
                <span class="line-name" :class="{ orphan: row.work_line === '未分配线体' }">
                  {{ row.work_line }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="人数" width="64" align="right">
              <template #default="{ row }">{{ row.account_count }}</template>
            </el-table-column>
            <el-table-column label="合计" width="78" align="right" sortable :sort-method="sortLineByTotal">
              <template #default="{ row }">
                <strong class="num">{{ row.total }}</strong>
              </template>
            </el-table-column>
            <el-table-column label="良品" width="72" align="right">
              <template #default="{ row }">
                <span class="ok">{{ row.pass_total }}</span>
              </template>
            </el-table-column>
            <el-table-column label="不良" width="72" align="right">
              <template #default="{ row }">
                <span :class="row.fail_total > 0 ? 'ng' : 'muted'">{{ row.fail_total }}</span>
              </template>
            </el-table-column>
            <el-table-column label="良率" width="72" align="right">
              <template #default="{ row }">
                <span class="num">{{ passRate(row) }}</span>
              </template>
            </el-table-column>
            <el-table-column
              v-for="st in lineStationDefs"
              :key="st.key"
              :label="st.label"
              width="86"
              align="right"
            >
              <template #default="{ row }">
                <span
                  class="num"
                  :class="{ muted: !Number(row.stations?.[st.key] || 0) }"
                >
                  {{ Number(row.stations?.[st.key] || 0) }}
                </span>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-else description="当日暂无线体过站数据" :image-size="56" />
        </section>

        <!-- 下：选中线体的账号明细 -->
        <section class="panel panel-acct">
          <div class="panel-head">
            <div>
              <h3>账号明细</h3>
              <span class="muted" v-if="activeGroup">
                {{ activeGroup.work_line }} · {{ activeGroup.account_count }} 人 · 合计
                {{ activeGroup.total }}
              </span>
              <span class="muted" v-else>请先在上方点选线体</span>
            </div>
          </div>

          <el-table
            v-if="activeGroup"
            :data="activeGroup.accounts"
            size="small"
            border
            stripe
            row-key="operator"
            max-height="340"
            empty-text="该线体无账号数据"
          >
            <el-table-column label="账号" width="100" show-overflow-tooltip>
              <template #default="{ row }">
                {{ row.username || row.employee_no || '—' }}
              </template>
            </el-table-column>
            <el-table-column label="姓名" width="100" show-overflow-tooltip>
              <template #default="{ row }">
                {{ row.display_name || row.operator || '—' }}
              </template>
            </el-table-column>
            <el-table-column
              label="合计"
              width="78"
              align="right"
              sortable
              :sort-method="sortByTotal"
            >
              <template #default="{ row }">
                <strong class="num">{{ row.total || 0 }}</strong>
              </template>
            </el-table-column>
            <el-table-column label="良 / 不良" width="110" align="right">
              <template #default="{ row }">
                <span class="ok">{{ row.pass_total || 0 }}</span>
                <span class="muted"> / </span>
                <span :class="Number(row.fail_total || 0) > 0 ? 'ng' : 'muted'">
                  {{ row.fail_total || 0 }}
                </span>
              </template>
            </el-table-column>
            <el-table-column
              v-for="st in lineStationDefs"
              :key="st.key"
              :label="st.label"
              width="86"
              align="right"
            >
              <template #default="{ row }">
                <template v-if="Number(row.stations?.[st.key] || 0) > 0">
                  <span class="num">{{ Number(row.stations?.[st.key] || 0) }}</span>
                  <div
                    v-if="Number(row.station_fail?.[st.key] || 0) > 0"
                    class="cell-fail ng"
                  >
                    不良{{ Number(row.station_fail?.[st.key] || 0) }}
                  </div>
                </template>
                <span v-else class="muted">0</span>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-else description="请在上方线体对比表中点选一行" :image-size="48" />
        </section>

        <!-- SMT 次要 -->
        <section class="panel panel-smt">
          <button type="button" class="smt-toggle" @click="smtOpen = !smtOpen">
            <div class="smt-left">
              <strong>SMT</strong>
              <span class="muted">设备推送 · 按订单</span>
              <span class="smt-sum">
                AOI {{ smtTotalQty }}
                <template v-if="smtFailTotal > 0">
                  · <span class="ng">不良 {{ smtFailTotal }}</span>
                </template>
                · {{ smtItems.length }} 单
              </span>
            </div>
            <span class="smt-act">{{ smtOpen ? '收起' : '展开' }}</span>
          </button>

          <div v-show="smtOpen" class="smt-body">
            <div class="proc-bar smt-pills">
              <span
                v-for="st in smtChips"
                :key="st.key"
                class="proc-pill"
                :class="{ dim: st.qty <= 0, bad: st.fail > 0 }"
                :title="st.full"
              >
                {{ st.short }} <b>{{ st.qty }}</b>
                <em v-if="st.fail > 0">不良{{ st.fail }}</em>
              </span>
            </div>
            <el-table
              v-if="smtItems.length"
              :data="smtItems"
              size="small"
              border
              stripe
              max-height="260"
              row-key="line_key"
              empty-text="当日暂无 SMT 推送"
            >
              <el-table-column label="订单号" min-width="150" fixed show-overflow-tooltip>
                <template #default="{ row }">
                  <span class="pn">{{ row.purchase_no || '—' }}</span>
                </template>
              </el-table-column>
              <el-table-column label="客户" width="96" show-overflow-tooltip>
                <template #default="{ row }">
                  {{ row.customer_code || row.customer_name || '—' }}
                </template>
              </el-table-column>
              <el-table-column label="料号" min-width="120" show-overflow-tooltip>
                <template #default="{ row }">{{ row.product_goods_no || '—' }}</template>
              </el-table-column>
              <el-table-column label="计划" width="68" align="right">
                <template #default="{ row }">{{ row.batch_pur_qty || 0 }}</template>
              </el-table-column>
              <el-table-column label="最近" width="120" show-overflow-tooltip>
                <template #default="{ row }">
                  <div>{{ shortTime(row.last_at) || '—' }}</div>
                  <div v-if="row.last_source" class="muted tiny">{{ row.last_source }}</div>
                </template>
              </el-table-column>
              <el-table-column
                v-for="st in smtStationDefs"
                :key="st.key"
                :label="st.short"
                width="88"
                align="right"
              >
                <template #default="{ row }">
                  <template v-if="Number(row[st.field] || 0) > 0">
                    <el-button link type="primary" @click="openDetail(row, st)">
                      {{ Number(row[st.field] || 0) }}
                    </el-button>
                    <div v-if="stationFail(row, st) > 0" class="cell-fail">
                      <el-button link type="danger" @click="openDetail(row, st, 'FAIL')">
                        不良{{ stationFail(row, st) }}
                      </el-button>
                    </div>
                  </template>
                  <span v-else class="muted">0</span>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else description="当日暂无 SMT 推送" :image-size="48" />
          </div>
        </section>
      </div>
    </div>

    <el-drawer
      v-model="detailOpen"
      size="720px"
      :title="detailTitle"
      destroy-on-close
    >
      <div class="detail-toolbar">
        <el-radio-group v-model="detailResult" size="small">
          <el-radio-button label="">全部 {{ detailAllCount }}</el-radio-button>
          <el-radio-button label="PASS">良品 {{ detailPassCount }}</el-radio-button>
          <el-radio-button label="FAIL">不良 {{ detailFailCount }}</el-radio-button>
        </el-radio-group>
        <el-button size="small" :loading="detailLoading" @click="reloadDetail">刷新</el-button>
      </div>
      <div v-loading="detailLoading" class="detail-body">
        <el-table
          v-if="detailItems.length"
          :data="detailItems"
          size="small"
          border
          stripe
          height="100%"
          empty-text="无明细"
        >
          <el-table-column label="条码" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <el-button
                v-if="canOpenAteReport(row)"
                link
                type="primary"
                @click="openAteReport(row)"
              >
                {{ row.barcode || '—' }}
              </el-button>
              <span v-else>{{ row.barcode || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="结果" width="78" align="center">
            <template #default="{ row }">
              <span :class="resultClass(row.result)">{{ row.result || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="时间" width="160" show-overflow-tooltip>
            <template #default="{ row }">{{ row.tested_at || '—' }}</template>
          </el-table-column>
          <el-table-column label="来源" width="90" show-overflow-tooltip>
            <template #default="{ row }">{{ row.source || '—' }}</template>
          </el-table-column>
          <el-table-column label="料号" min-width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.model_code || '—' }}</template>
          </el-table-column>
          <el-table-column label="机台/人" width="100" show-overflow-tooltip>
            <template #default="{ row }">{{ row.machine || '—' }}</template>
          </el-table-column>
          <el-table-column label="备注" min-width="100" show-overflow-tooltip>
            <template #default="{ row }">{{ row.extra || '—' }}</template>
          </el-table-column>
        </el-table>
        <el-empty v-else-if="!detailLoading" description="该工序当日无明细" :image-size="56" />
      </div>
      <div v-if="detail?.truncated" class="detail-foot muted">
        已截断，仅显示前 {{ detailItems.length }} 条
      </div>
    </el-drawer>

    <el-dialog v-model="ateReportOpen" title="ATE测试报告" width="860px" append-to-body destroy-on-close>
      <div v-loading="ateReportLoading">
        <template v-if="ateReport">
          <el-descriptions :column="2" border size="small" style="margin-bottom: 12px">
            <el-descriptions-item label="序列号">{{ ateReport.barcode }}</el-descriptions-item>
            <el-descriptions-item label="测试结果">
              <el-tag
                size="small"
                :type="ateReport.result === 'PASS' ? 'success' : ateReport.result === 'FAIL' ? 'danger' : 'info'"
              >
                {{ ateReport.result }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item
              v-if="ateReport.work_order_no || ateReport.purchase_no || ateReport.mo_no"
              label="工单号"
            >
              {{ ateReport.work_order_no || ateReport.mo_no || ateReport.purchase_no }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.fixture_no" label="治具号">
              {{ ateReport.fixture_no }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.part_no" label="料号">
              {{ ateReport.part_no }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.program_name" label="测试程序">
              {{ ateReport.program_name }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.started_at" label="开始时间">
              {{ ateReport.started_at }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.ended_at || ateReport.tested_at" label="结束时间">
              {{ ateReport.ended_at || ateReport.tested_at }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.operator" label="测试人员">
              {{ ateReport.operator }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.duration" label="测试耗时">
              {{ ateReport.duration }}
            </el-descriptions-item>
            <el-descriptions-item
              v-if="ateReport.source_folder || ateReport.source_file"
              label="来源文件夹"
              :span="2"
            >
              {{ ateReport.source_folder || '—' }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.source_file" label="源文件路径" :span="2">
              {{ ateReport.source_file }}
            </el-descriptions-item>
          </el-descriptions>
          <el-table :data="ateReport.items || []" size="small" border stripe max-height="420">
            <el-table-column prop="seq" label="序号" width="56" />
            <el-table-column prop="content" label="内容" min-width="160" show-overflow-tooltip />
            <el-table-column prop="lo" label="下限值" width="100" show-overflow-tooltip />
            <el-table-column prop="meas" label="测量值" width="100" show-overflow-tooltip />
            <el-table-column prop="hi" label="上限值" width="100" show-overflow-tooltip />
            <el-table-column prop="result" label="结果" width="80">
              <template #default="{ row }">
                <el-tag
                  size="small"
                  :type="row.result === 'PASS' ? 'success' : row.result === 'FAIL' ? 'danger' : 'info'"
                >
                  {{ row.result || '—' }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </template>
      </div>
      <template #footer>
        <el-button
          type="primary"
          :loading="ateReportExporting"
          :disabled="!ateReport?.id"
          @click="onExportAteReport"
        >
          导出本份报告
        </el-button>
        <el-button @click="ateReportOpen = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  exportAteReportExcel,
  fetchAteReport,
  type AteReportDetail,
} from '@/api/laser'
import {
  fetchPmcTodayByLine,
  fetchPmcTodayDetail,
  fetchPmcTodaySummary,
  type PmcTodayByLineAccount,
  type PmcTodayByLineGroup,
  type PmcTodayByLineStationDef,
  type PmcTodayByLineSummary,
  type PmcTodayDetail,
  type PmcTodayDetailItem,
  type PmcTodayItem,
  type PmcTodaySummary,
} from '@/api/pmcToday'

type StationDef = {
  key: string
  short: string
  full: string
  field: string
}

const smtStationDefs: StationDef[] = [
  { key: 'aoi_t', short: 'AOI-T', full: 'SMT AOI T面', field: 'aoi_t_qty' },
  { key: 'aoi_b', short: 'AOI-B', full: 'SMT AOI B面', field: 'aoi_b_qty' },
]

function todayStr() {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

const day = ref(todayStr())
const keyword = ref('')
const workLineFilter = ref('')
const loading = ref(false)
const smtData = ref<PmcTodaySummary | null>(null)
const lineData = ref<PmcTodayByLineSummary | null>(null)
const selectedLine = ref('')
const smtOpen = ref(false)

const dayLabel = computed(() => {
  const from = lineData.value?.day_from || smtData.value?.day_from
  const to = lineData.value?.day_to || smtData.value?.day_to || smtData.value?.day || day.value
  if (from && to && from !== to) return `${from} ~ ${to}`
  return to || day.value
})

const smtItems = computed(() => {
  const rows = smtData.value?.items || []
  const kw = keyword.value.trim().toLowerCase()
  return rows.filter((row) => {
    const t = Number(row.aoi_t_qty || 0)
    const b = Number(row.aoi_b_qty || 0)
    if (t <= 0 && b <= 0) return false
    if (!kw) return true
    const blob = [
      row.purchase_no,
      row.customer_code,
      row.customer_name,
      row.product_goods_no,
      row.product_goods_name,
    ]
      .map((x) => String(x || '').toLowerCase())
      .join(' ')
    return blob.includes(kw)
  })
})

const smtTotalQty = computed(() =>
  smtItems.value.reduce(
    (s, row) => s + Number(row.aoi_t_qty || 0) + Number(row.aoi_b_qty || 0),
    0,
  ),
)

const smtFailTotal = computed(() => {
  const f = smtData.value?.station_fail_totals || {}
  return Number(f.aoi_t_qty || 0) + Number(f.aoi_b_qty || 0)
})

const smtChips = computed(() =>
  smtStationDefs.map((st) => ({
    key: st.key,
    short: st.short,
    full: st.full,
    qty: Number(smtData.value?.station_totals?.[st.field] || 0) || 0,
    fail: Number(smtData.value?.station_fail_totals?.[st.field] || 0) || 0,
  })),
)

const lineGroups = computed(() => lineData.value?.lines || [])
const lineStationDefs = computed<PmcTodayByLineStationDef[]>(
  () => lineData.value?.station_defs || [],
)
const lineChips = computed(() =>
  lineStationDefs.value.map((st) => ({
    key: st.key,
    label: st.label,
    qty: Number(lineData.value?.station_totals?.[st.key] || 0) || 0,
  })),
)
const lineOptions = computed(() => lineData.value?.work_lines || [])

const activeGroup = computed(() => {
  const name = selectedLine.value
  if (!name) return null
  return lineGroups.value.find((g) => g.work_line === name) || null
})

function stationFail(row: PmcTodayItem, st: StationDef) {
  return Number(row[`${st.field}_fail`] || 0) || 0
}

function shortTime(v?: string | null) {
  const s = String(v || '').trim()
  if (!s) return ''
  if (s.startsWith(day.value)) return s.slice(11, 19) || s
  return s.length > 19 ? s.slice(0, 19) : s
}

function passRate(row: PmcTodayByLineGroup) {
  const total = Number(row.total || 0)
  if (total <= 0) return '—'
  const pass = Number(row.pass_total || 0)
  return `${Math.round((pass / total) * 1000) / 10}%`
}

function sortLineByTotal(a: PmcTodayByLineGroup, b: PmcTodayByLineGroup) {
  return Number(a.total || 0) - Number(b.total || 0)
}

function sortByTotal(a: PmcTodayByLineAccount, b: PmcTodayByLineAccount) {
  return Number(a.total || 0) - Number(b.total || 0)
}

function onLineRowClick(row: PmcTodayByLineGroup) {
  if (row?.work_line) selectedLine.value = row.work_line
}

function onLineRowChange(row: PmcTodayByLineGroup | undefined) {
  if (row?.work_line) selectedLine.value = row.work_line
}

function syncSelectedLine(groups: PmcTodayByLineGroup[]) {
  if (!groups.length) {
    selectedLine.value = ''
    return
  }
  if (workLineFilter.value && groups.some((g) => g.work_line === workLineFilter.value)) {
    selectedLine.value = workLineFilter.value
    return
  }
  if (selectedLine.value && groups.some((g) => g.work_line === selectedLine.value)) return
  const ranked = [...groups].sort((a, b) => {
    const au = a.work_line === '未分配线体' ? 1 : 0
    const bu = b.work_line === '未分配线体' ? 1 : 0
    if (au !== bu) return au - bu
    return Number(b.total || 0) - Number(a.total || 0)
  })
  selectedLine.value = ranked[0]?.work_line || ''
}

watch(lineGroups, (groups) => syncSelectedLine(groups), { immediate: true })

async function onLineFilterChange() {
  await reloadLines()
}

const detailOpen = ref(false)
const detailLoading = ref(false)
const detail = ref<PmcTodayDetail | null>(null)
const detailResult = ref('')
const detailCtx = ref<{ purchase_no: string; station: string; model_code: string; short: string } | null>(
  null,
)

function normalizeResult(result?: string) {
  const r = String(result || '').trim().toUpperCase()
  if (['PASS', 'OK', '合格', '通过', 'PASSED'].includes(r)) return 'PASS'
  if (['FAIL', 'FALL', 'NG', 'STOP', '不合格', '失败', '不通过', 'FAILED'].includes(r)) return 'FAIL'
  return r
}

const detailAllCount = computed(() => (detail.value?.items || []).length)
const detailPassCount = computed(
  () => (detail.value?.items || []).filter((x) => normalizeResult(x.result) === 'PASS').length,
)
const detailFailCount = computed(
  () => (detail.value?.items || []).filter((x) => normalizeResult(x.result) === 'FAIL').length,
)
const detailItems = computed(() => {
  const rows = detail.value?.items || []
  const want = detailResult.value
  if (!want) return rows
  return rows.filter((x) => normalizeResult(x.result) === want)
})
const detailTitle = computed(() => {
  const ctx = detailCtx.value
  if (!ctx) return '工序明细'
  const model = ctx.model_code ? ` · ${ctx.model_code}` : ''
  return `${ctx.purchase_no}${model} · ${ctx.short}（${day.value}）`
})

function resultClass(result?: string) {
  const r = normalizeResult(result)
  if (r === 'PASS') return 'ok'
  if (r === 'FAIL') return 'ng'
  return 'muted'
}

const ateReportOpen = ref(false)
const ateReportLoading = ref(false)
const ateReportExporting = ref(false)
const ateReport = ref<AteReportDetail | null>(null)

function canOpenAteReport(row: PmcTodayDetailItem) {
  if (!(Number(row.id) > 0)) return false
  const st = String(detailCtx.value?.station || '').trim().toLowerCase()
  if (st === 'ate' || st === 'assy_fct' || st === 'assy_aging') return true
  const src = String(row.source || '').trim()
  return (
    src === 'ATE' ||
    src === '整测' ||
    src === '组装ATE测试' ||
    src === '组装老化' ||
    src === '老化前' ||
    src === '老化后'
  )
}

async function openAteReport(row: PmcTodayDetailItem) {
  const id = Number(row.id || 0)
  if (!id) {
    ElMessage.warning('无报告明细可打开')
    return
  }
  ateReportOpen.value = true
  ateReportLoading.value = true
  ateReport.value = null
  try {
    ateReport.value = await fetchAteReport(id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载报告失败')
    ateReportOpen.value = false
  } finally {
    ateReportLoading.value = false
  }
}

async function onExportAteReport() {
  const id = Number(ateReport.value?.id || 0)
  if (!id) {
    ElMessage.warning('没有可导出的报告')
    return
  }
  ateReportExporting.value = true
  try {
    const { blob, filename } = await exportAteReportExcel(id)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success('已导出本份报告')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    ateReportExporting.value = false
  }
}

async function openDetail(row: PmcTodayItem, st: StationDef, result = '') {
  const pn = String(row.purchase_no || '').trim()
  if (!pn) return
  detailCtx.value = {
    purchase_no: pn,
    station: st.key,
    model_code: String(row.product_goods_no || '').trim(),
    short: st.short,
  }
  detailResult.value = result
  detailOpen.value = true
  await reloadDetail()
}

async function reloadDetail() {
  const ctx = detailCtx.value
  if (!ctx) return
  detailLoading.value = true
  try {
    detail.value = await fetchPmcTodayDetail({
      purchase_no: ctx.purchase_no,
      station: ctx.station,
      model_code: ctx.model_code || undefined,
      day: day.value,
      days: 1,
      limit: 500,
    })
  } catch (e) {
    detail.value = null
    ElMessage.error(e instanceof Error ? e.message : '明细加载失败')
  } finally {
    detailLoading.value = false
  }
}

async function reloadLines() {
  try {
    lineData.value = await fetchPmcTodayByLine({
      day: day.value,
      days: 1,
      keyword: keyword.value.trim() || undefined,
      work_line: workLineFilter.value.trim() || undefined,
    })
    syncSelectedLine(lineData.value.lines || [])
  } catch (e) {
    lineData.value = null
    ElMessage.error(e instanceof Error ? e.message : '线体数据加载失败')
  }
}

async function reload() {
  loading.value = true
  try {
    const [summary, byLine] = await Promise.all([
      fetchPmcTodaySummary({
        day: day.value,
        days: 1,
        keyword: keyword.value.trim() || undefined,
        limit: 200,
      }),
      fetchPmcTodayByLine({
        day: day.value,
        days: 1,
        keyword: keyword.value.trim() || undefined,
        work_line: workLineFilter.value.trim() || undefined,
      }),
    ])
    smtData.value = summary
    lineData.value = byLine
    syncSelectedLine(byLine.lines || [])
  } catch (e) {
    if (!smtData.value) smtData.value = null
    if (!lineData.value) lineData.value = null
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void reload()
})
</script>

<style scoped>
.td-page {
  --ink: #152536;
  --muted: #6a7a8c;
  --line: rgba(21, 55, 90, 0.12);
  --ok: #1a8f55;
  --ng: #c62828;
  --accent: #1e5fbf;
  --soft: #f3f7fb;
  height: 100%;
  box-sizing: border-box;
  padding: 10px 14px 12px;
  background: #eef3f7;
}
.td-shell {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 10px;
  overflow: hidden;
}
.td-head {
  padding: 12px 14px 10px;
  border-bottom: 1px solid var(--line);
  background: #f8fafc;
}
.td-head-main {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  align-items: flex-start;
}
.td-head h2 {
  margin: 0;
  font-size: 18px;
  color: var(--ink);
  font-weight: 700;
}
.td-sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--muted);
}
.td-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.td-kpis {
  margin-top: 10px;
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 8px;
}
.kpi {
  padding: 8px 10px;
  border-radius: 8px;
  background: #fff;
  border: 1px solid var(--line);
}
.kpi-l {
  display: block;
  font-size: 12px;
  color: var(--muted);
}
.kpi-v {
  display: block;
  margin-top: 2px;
  font-size: 20px;
  font-weight: 750;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.kpi-sep {
  margin: 0 2px;
  color: var(--muted);
  font-weight: 500;
}
.kpi-ok .kpi-v {
  color: var(--ok);
}
.kpi-ng .kpi-v {
  color: var(--ng);
}
.td-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 12px 14px 14px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.panel {
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 10px 12px 12px;
  background: #fff;
}
.panel-head {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  align-items: flex-end;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.panel-head h3 {
  margin: 0;
  font-size: 14px;
  color: var(--ink);
}
.proc-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  justify-content: flex-end;
}
.proc-pill {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--soft);
  font-size: 12px;
  color: var(--ink);
}
.proc-pill b {
  font-variant-numeric: tabular-nums;
}
.proc-pill.dim {
  opacity: 0.4;
}
.proc-pill.bad {
  background: #fdeeee;
}
.proc-pill em {
  font-style: normal;
  color: var(--ng);
  font-size: 11px;
}
.line-cmp-table :deep(.el-table__row) {
  cursor: pointer;
}
.line-name {
  font-weight: 650;
  color: var(--ink);
}
.line-name.orphan {
  color: var(--muted);
  font-weight: 500;
}
.panel-smt {
  padding-top: 8px;
  padding-bottom: 8px;
}
.smt-toggle {
  width: 100%;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  border: 0;
  background: transparent;
  padding: 4px 0;
  cursor: pointer;
  text-align: left;
}
.smt-left {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  align-items: baseline;
}
.smt-sum {
  font-size: 12px;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.smt-act {
  font-size: 12px;
  color: var(--accent);
}
.smt-body {
  margin-top: 8px;
}
.smt-pills {
  justify-content: flex-start;
  margin-bottom: 8px;
}
.pn {
  font-weight: 600;
}
.num {
  font-variant-numeric: tabular-nums;
}
.tiny {
  font-size: 11px;
}
.muted {
  color: var(--muted);
}
.ok {
  color: var(--ok);
  font-weight: 600;
}
.ng {
  color: var(--ng);
  font-weight: 600;
}
.cell-fail {
  line-height: 1.2;
}
.detail-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
.detail-body {
  height: calc(100vh - 180px);
  min-height: 280px;
}
.detail-foot {
  margin-top: 8px;
  font-size: 12px;
}
@media (max-width: 1100px) {
  .td-kpis {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 720px) {
  .td-kpis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
