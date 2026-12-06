<template>
  <div class="erp-content erp-content--flush td-page">
    <div class="td-card">
      <div class="td-toolbar">
        <div class="td-title">
          <h2>今日生产</h2>
          <span class="td-sub">
            {{ dayLabel }} · 有推送 {{ data?.scanned_lines ?? 0 }} 单
            <template v-if="data?.latest_at">
              · 最近 {{ data.latest_at }}
              <template v-if="data.latest_source">（{{ data.latest_source }}）</template>
              <template v-if="data.latest_purchase_no"> · {{ data.latest_purchase_no }}</template>
            </template>
          </span>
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
          <el-input
            v-model="keyword"
            size="small"
            clearable
            placeholder="单号 / 料号"
            style="width: 180px"
            @keyup.enter="reload"
          />
          <el-button size="small" :loading="loading" @click="reload">刷新</el-button>
        </div>
      </div>

      <div class="td-kpis">
        <div class="kpi">
          <span class="kpi-label">合计过站</span>
          <strong class="kpi-val">{{ totalQty }}</strong>
        </div>
        <div class="kpi kpi-ok">
          <span class="kpi-label">良品</span>
          <strong class="kpi-val">{{ data?.pass_total ?? 0 }}</strong>
        </div>
        <div class="kpi kpi-ng">
          <span class="kpi-label">不良</span>
          <strong class="kpi-val">{{ data?.fail_total ?? 0 }}</strong>
        </div>
        <div class="kpi">
          <span class="kpi-label">订单行</span>
          <strong class="kpi-val">{{ data?.scanned_lines ?? 0 }}</strong>
        </div>
      </div>

      <div class="td-chips">
        <button
          v-for="st in stationChips"
          :key="st.key"
          type="button"
          class="chip"
          :class="{ 'is-zero': st.qty <= 0, 'has-fail': st.fail > 0 }"
          :title="st.full"
        >
          <span class="chip-label">{{ st.short }}</span>
          <span class="chip-qty">{{ st.qty }}</span>
          <span v-if="st.fail > 0" class="chip-fail">不良{{ st.fail }}</span>
        </button>
      </div>

      <div class="td-body" v-loading="loading">
        <el-table
          v-if="items.length"
          :data="items"
          size="small"
          border
          stripe
          height="100%"
          row-key="line_key"
          empty-text="当日暂无推送/过站"
        >
          <el-table-column label="订单号" min-width="140" fixed>
            <template #default="{ row }">
              <span class="pn">{{ row.purchase_no || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="客户" width="100" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.customer_code || row.customer_name || '—' }}
            </template>
          </el-table-column>
          <el-table-column label="料号" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.product_goods_no || '—' }}</template>
          </el-table-column>
          <el-table-column label="计划" width="70" align="right">
            <template #default="{ row }">{{ row.batch_pur_qty || 0 }}</template>
          </el-table-column>
          <el-table-column label="最近" width="158" show-overflow-tooltip>
            <template #default="{ row }">
              <div>{{ row.last_at || '—' }}</div>
              <div v-if="row.last_source" class="muted">{{ row.last_source }}</div>
            </template>
          </el-table-column>
          <el-table-column label="良/不良" width="96" align="right">
            <template #default="{ row }">
              <span class="ok">{{ Number(row.pass_total || 0) }}</span>
              <span class="muted"> / </span>
              <span :class="Number(row.fail_total || 0) > 0 ? 'ng' : 'muted'">
                {{ Number(row.fail_total || 0) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column
            v-for="st in stationDefs"
            :key="st.key"
            :label="st.short"
            width="92"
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
          <el-table-column label="卡点" min-width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.stuck_label || '—' }}</template>
          </el-table-column>
        </el-table>
        <el-empty v-else-if="!loading" description="当日暂无推送/过站数据" :image-size="64" />
      </div>
    </div>

    <el-drawer
      v-model="detailOpen"
      size="720px"
      :title="detailTitle"
      destroy-on-close
      class="td-detail-drawer"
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
      <div v-if="detail?.truncated" class="detail-foot muted">已截断，仅显示前 {{ detailItems.length }} 条</div>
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
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  exportAteReportExcel,
  fetchAteReport,
  type AteReportDetail,
} from '@/api/laser'
import {
  fetchPmcTodayDetail,
  fetchPmcTodaySummary,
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

/** 与订单进度工序产出列对齐（不含发货汇总列） */
const stationDefs: StationDef[] = [
  { key: 'aoi_t', short: 'AOI-T', full: 'SMT AOI T面', field: 'aoi_t_qty' },
  { key: 'aoi_b', short: 'AOI-B', full: 'SMT AOI B面', field: 'aoi_b_qty' },
  { key: 'prep', short: '成型', full: '成型', field: 'prep_qty' },
  { key: 'plugin', short: '插件', full: 'DIP插件', field: 'plugin_qty' },
  { key: 'pre_oven', short: '插件AOI', full: '插件AOI', field: 'pre_oven_aoi_qty' },
  { key: 'post_oven', short: '炉后AOI', full: '炉后AOI', field: 'post_oven_aoi_qty' },
  { key: 'post_solder', short: '后焊', full: '后焊', field: 'post_solder_qty' },
  { key: 'ict', short: 'ICT', full: 'ICT', field: 'ict_test_qty' },
  { key: 'burn', short: '烧录', full: '烧录', field: 'burn_qty' },
  { key: 'ate', short: 'ATE', full: 'ATE测试', field: 'ate_test_qty' },
  { key: 'coating_load', short: '涂覆上板', full: '涂覆上板', field: 'coating_load_qty' },
  { key: 'coating', short: '涂覆', full: '涂覆QC', field: 'coating_qty' },
  { key: 'qa', short: 'QA', full: 'QA', field: 'qa_qty' },
  { key: 'packing', short: '包装', full: '包装', field: 'packing_qty' },
  { key: 'assy', short: '组装', full: '组装', field: 'assy_qty' },
  { key: 'assy_fct', short: '组装ATE', full: '组装ATE测试', field: 'assy_fct_qty' },
  { key: 'assy_aging', short: '组装老化', full: '组装老化', field: 'assy_aging_qty' },
]

function todayStr() {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

const day = ref(todayStr())
const keyword = ref('')
const loading = ref(false)
const data = ref<PmcTodaySummary | null>(null)
const items = computed(() => data.value?.items || [])

const dayLabel = computed(() => {
  const from = data.value?.day_from
  const to = data.value?.day_to || data.value?.day || day.value
  if (from && to && from !== to) return `${from} ~ ${to}`
  return to || day.value
})

const totalQty = computed(() => {
  const t = data.value?.station_totals || {}
  return Object.values(t).reduce((s, n) => s + (Number(n) || 0), 0)
})

const stationChips = computed(() =>
  stationDefs.map((st) => ({
    key: st.key,
    short: st.short,
    full: st.full,
    qty: Number(data.value?.station_totals?.[st.field] || 0) || 0,
    fail: Number(data.value?.station_fail_totals?.[st.field] || 0) || 0,
  })),
)

function stationFail(row: PmcTodayItem, st: StationDef) {
  return Number(row[`${st.field}_fail`] || 0) || 0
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
  return src === 'ATE' || src === '整测' || src === '组装ATE测试' || src === '组装老化' || src === '老化前' || src === '老化后'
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

const CACHE_KEY = 'ems.pmcToday.summary.v1'

function cacheKeyOf() {
  return `${CACHE_KEY}:${day.value}:${keyword.value.trim() || ''}`
}

function readSoftCache(): PmcTodaySummary | null {
  try {
    const raw = sessionStorage.getItem(cacheKeyOf())
    if (!raw) return null
    const parsed = JSON.parse(raw) as { at?: number; data?: PmcTodaySummary }
    if (!parsed?.data || !parsed.at) return null
    // 5 分钟内本地可秒开；后台仍拉新
    if (Date.now() - parsed.at > 5 * 60 * 1000) return null
    return parsed.data
  } catch {
    return null
  }
}

function writeSoftCache(payload: PmcTodaySummary) {
  try {
    sessionStorage.setItem(cacheKeyOf(), JSON.stringify({ at: Date.now(), data: payload }))
  } catch {
    /* quota */
  }
}

async function reload(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const next = await fetchPmcTodaySummary({
      day: day.value,
      days: 1,
      keyword: keyword.value.trim() || undefined,
      limit: 200,
    })
    data.value = next
    writeSoftCache(next)
  } catch (e) {
    if (!data.value) data.value = null
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  const hit = readSoftCache()
  if (hit) {
    data.value = hit
    void reload({ quiet: true })
    return
  }
  void reload()
})
</script>

<style scoped>
.td-page {
  --td-ink: #122033;
  --td-muted: #5b6b7c;
  --td-line: rgba(40, 90, 140, 0.14);
  --td-ok: #1b8f4e;
  --td-ng: #c62828;
  --td-accent: #1f6feb;
  height: 100%;
  box-sizing: border-box;
  padding: 10px 16px 12px;
  background: radial-gradient(520px 160px at 50% 0%, rgba(90, 170, 230, 0.14), transparent 70%),
    linear-gradient(180deg, #eaf3fb, #f7fbff);
}
.td-card {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: #fff;
  border: 1px solid var(--td-line);
  border-radius: 10px;
  overflow: hidden;
}
.td-toolbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px 8px;
  border-bottom: 1px solid var(--td-line);
  flex-wrap: wrap;
}
.td-title h2 {
  margin: 0;
  font-size: 18px;
  color: var(--td-ink);
  font-weight: 700;
}
.td-sub {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  color: var(--td-muted);
}
.td-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.td-kpis {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  padding: 10px 14px 0;
}
.kpi {
  min-width: 88px;
  padding: 8px 12px;
  border: 1px solid var(--td-line);
  border-radius: 8px;
  background: #f8fbff;
}
.kpi-label {
  display: block;
  font-size: 12px;
  color: var(--td-muted);
}
.kpi-val {
  font-size: 20px;
  color: var(--td-ink);
  font-variant-numeric: tabular-nums;
}
.kpi-ok .kpi-val {
  color: var(--td-ok);
}
.kpi-ng .kpi-val {
  color: var(--td-ng);
}
.td-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 10px 14px;
}
.chip {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  border: 1px solid var(--td-line);
  background: #fff;
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 12px;
  color: var(--td-ink);
  cursor: default;
}
.chip.is-zero {
  opacity: 0.45;
}
.chip.has-fail {
  border-color: rgba(198, 40, 40, 0.35);
}
.chip-qty {
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.chip-fail {
  color: var(--td-ng);
  font-size: 11px;
}
.td-body {
  flex: 1;
  min-height: 0;
  padding: 0 14px 14px;
}
.pn {
  font-weight: 600;
  letter-spacing: 0.02em;
}
.muted {
  color: var(--td-muted);
}
.ok {
  color: var(--td-ok);
  font-weight: 600;
}
.ng {
  color: var(--td-ng);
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
</style>
