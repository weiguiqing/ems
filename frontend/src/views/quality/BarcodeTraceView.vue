<template>
  <div class="erp-content">
    <div class="erp-page-card trace-page">
      <div class="hero">
        <div class="hero-copy">
          <h2>板码追溯</h2>
          <p>扫序列号查本板全部过站；并可定生产日、导出同日同工单（可扩同线）同行明细</p>
        </div>
        <div class="hero-scan">
          <el-input
            ref="barcodeInputRef"
            v-model="barcode"
            clearable
            size="large"
            placeholder="扫枪或键盘输入 PCBA 序列号后回车"
            class="scan-input"
            @keyup.enter="onQuery"
          >
            <template #prepend>序列号</template>
          </el-input>
          <el-radio-group v-model="scope" size="default" :disabled="loading" class="scope-group">
            <el-radio-button value="board">仅本板</el-radio-button>
            <el-radio-button value="order">同日同工单</el-radio-button>
            <el-radio-button value="line">同日同线</el-radio-button>
          </el-radio-group>
          <el-button type="primary" size="large" :loading="loading" @click="onQuery">查询</el-button>
          <el-button
            size="large"
            :loading="exporting"
            :disabled="!canExport"
            @click="onExport"
          >
            导出 Excel
          </el-button>
        </div>
      </div>

      <div v-if="!target && !loading" class="idle-panel">
        <div class="idle-title">等待扫码</div>
        <ol class="idle-steps">
          <li>输入或扫描客户反馈的 PCBA 序列号</li>
          <li>先展示该序列号的<strong>全部过站记录</strong>（工位 / 时间 / 结果 / 操作员）</li>
          <li>按<strong>首次有效过站</strong>判定生产日，默认同日同工单同行明细，可选同线</li>
          <li>一键导出同行 Excel，供客诉取证（导出记审计）</li>
        </ol>
      </div>

      <template v-else-if="target">
        <div class="kpi-row">
          <div class="kpi primary">
            <span class="label">生产日</span>
            <span class="value">{{ target.production_day || '—' }}</span>
            <span class="sub">{{ target.day_source_label || '—' }}</span>
          </div>
          <div class="kpi">
            <span class="label">同行数量</span>
            <span class="value">{{ canListPeers ? total : '—' }}</span>
            <span class="sub">{{ result?.scope_label || '—' }}</span>
          </div>
          <div class="kpi">
            <span class="label">线体</span>
            <span class="value line-val">{{ target.work_line || '未排线' }}</span>
            <span class="sub">工单 {{ target.purchase_no || '—' }}</span>
          </div>
          <div class="kpi" :class="canListPeers ? 'ok' : 'warn'">
            <span class="label">本板过站</span>
            <span class="value">{{ processScanCount }}</span>
            <span class="sub">{{ canListPeers ? '过站实绩 · 可导出同行' : '推定日 · 仍可看本板过站' }}</span>
          </div>
        </div>

        <section class="scans-panel">
          <div class="peers-toolbar">
            <div class="peers-title">
              <strong>本板过站记录</strong>
              <span class="muted">{{ target.barcode }} · {{ processScanCount }} 条</span>
            </div>
          </div>
          <el-table
            v-loading="loading"
            :data="processScans"
            size="small"
            border
            class="scans-table"
            empty-text="暂无过站记录"
          >
            <el-table-column type="index" label="#" width="48" />
            <el-table-column label="工位" min-width="110" show-overflow-tooltip>
              <template #default="{ row }">
                {{ row.station_label || row.station || '—' }}
              </template>
            </el-table-column>
            <el-table-column prop="scanned_at" label="过站时间" width="168" />
            <el-table-column label="结果" width="100" show-overflow-tooltip>
              <template #default="{ row }">
                <el-tag
                  v-if="row.result_label && row.result_label !== '—'"
                  size="small"
                  :type="scanResultTagType(row)"
                  effect="plain"
                >
                  {{ row.result_label }}
                </el-tag>
                <span v-else class="muted">—</span>
              </template>
            </el-table-column>
            <el-table-column prop="operator" label="操作员" width="100" show-overflow-tooltip />
            <el-table-column prop="purchase_no" label="工单号" min-width="120" show-overflow-tooltip />
            <el-table-column prop="model_code" label="机型" min-width="110" show-overflow-tooltip />
            <el-table-column label="来源" width="88">
              <template #default="{ row }">
                {{
                  row.source === 'order_scan'
                    ? '包装'
                    : row.source === 'ate'
                      ? 'ATE'
                      : row.source === 'aoi'
                        ? 'AOI'
                        : row.source === 'ict'
                          ? 'ICT'
                          : '过站'
                }}
              </template>
            </el-table-column>
          </el-table>
        </section>

        <div class="main-grid">
          <aside class="board-card">
            <div class="board-head">
              <span class="board-tag">本板</span>
              <el-button link type="primary" @click="copyText(target.barcode)">复制序列号</el-button>
            </div>
            <div class="board-sn">{{ target.barcode }}</div>
            <dl class="board-dl">
              <div>
                <dt>生产日</dt>
                <dd>{{ target.production_day || '—' }}</dd>
              </div>
              <div>
                <dt>时间来源</dt>
                <dd>
                  <el-tag size="small" :type="canListPeers ? 'success' : 'warning'" effect="plain">
                    {{ target.day_source_label || '—' }}
                  </el-tag>
                </dd>
              </div>
              <div>
                <dt>工单号</dt>
                <dd>{{ target.purchase_no || '—' }}</dd>
              </div>
              <div>
                <dt>机型</dt>
                <dd class="wrap">{{ target.model_code || '—' }}</dd>
              </div>
              <div>
                <dt>线体</dt>
                <dd>{{ target.work_line || '—' }}</dd>
              </div>
              <div>
                <dt>首站</dt>
                <dd>
                  {{ target.first_station_label || target.first_station || '—' }}
                </dd>
              </div>
              <div>
                <dt>首站时间</dt>
                <dd>{{ target.first_pass_at || '—' }}</dd>
              </div>
              <div>
                <dt>操作员</dt>
                <dd>{{ target.first_operator || '—' }}</dd>
              </div>
            </dl>
            <p v-if="!canListPeers" class="board-warn">
              无过站实绩，生产日为推定，不能按过站圈定同行明细。可对客说明本板推定生产日，待过站后再导出同行。
            </p>
          </aside>

          <section class="peers-panel">
            <div class="peers-toolbar">
              <div class="peers-title">
                <strong>同行明细</strong>
                <span class="muted">{{ result?.scope_label }} · {{ total }} 块</span>
              </div>
              <el-input
                v-model="filterKw"
                clearable
                placeholder="过滤序列号 / 工单 / 机型"
                style="width: 220px"
                :disabled="!rows.length"
              />
            </div>

            <el-alert
              v-if="peersNote"
              :title="peersNote"
              type="warning"
              show-icon
              :closable="false"
              class="peers-alert"
            />

            <el-table
              v-loading="loading"
              :data="filteredRows"
              size="small"
              border
              height="100%"
              class="peers-table"
              :row-class-name="rowClass"
              empty-text="暂无同行明细"
            >
              <el-table-column type="index" label="序号" width="56" :index="1" />
              <el-table-column prop="barcode" label="序列号" min-width="168" show-overflow-tooltip>
                <template #default="{ row }">
                  <span :class="{ hit: isHit(row.barcode) }">{{ row.barcode }}</span>
                  <el-tag v-if="isHit(row.barcode)" size="small" type="primary" effect="plain" class="hit-tag">
                    查询板
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column prop="purchase_no" label="工单号" min-width="120" show-overflow-tooltip />
              <el-table-column prop="model_code" label="机型" min-width="120" show-overflow-tooltip />
              <el-table-column prop="production_day" label="生产日" width="108" />
              <el-table-column prop="first_pass_at" label="首次过站时间" width="168" />
              <el-table-column label="首站" width="100" show-overflow-tooltip>
                <template #default="{ row }">
                  {{ row.first_station_label || row.first_station || '—' }}
                </template>
              </el-table-column>
              <el-table-column prop="first_operator" label="操作员" width="96" show-overflow-tooltip />
            </el-table>
          </section>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  exportProductionDayTraceBlob,
  fetchProductionDayTrace,
  type BarcodeTraceProcessRow,
  type ProductionDayPeer,
  type ProductionDayTraceResult,
} from '@/api/quality'
import { usePageReload } from '@/composables/usePageReload'
import { ApiError } from '@/api/http'

const barcode = ref('')
const scope = ref<'board' | 'order' | 'line'>('board')
const filterKw = ref('')
const loading = ref(false)
const exporting = ref(false)
const result = ref<ProductionDayTraceResult | null>(null)
const barcodeInputRef = ref<{ focus?: () => void } | null>(null)

const target = computed(() => result.value?.target || null)
const total = computed(() => result.value?.total ?? 0)
const canListPeers = computed(
  () => !!(result.value?.can_list_peers ?? result.value?.target?.can_list_peers),
)
const peersNote = computed(() => (result.value?.peers_note || '').trim())
const canExport = computed(() => canListPeers.value && (result.value?.items?.length || 0) > 0)
const rows = computed<ProductionDayPeer[]>(() => result.value?.items || [])
const processScans = computed<BarcodeTraceProcessRow[]>(() => result.value?.process_scans || [])
const processScanCount = computed(
  () => result.value?.process_scan_count ?? processScans.value.length,
)

function scanResultTagType(row: BarcodeTraceProcessRow): 'success' | 'danger' | 'warning' | 'info' {
  const raw = `${row.final_result || row.result_label || ''}`.trim().toUpperCase()
  if (!raw || raw === '—') return 'info'
  if (['FAIL', 'FAILED', 'NG', 'NOK', 'REJECT', 'BAD'].includes(raw)) return 'danger'
  if (['PASS', 'OK', 'SUCCESS', 'GOOD', 'SHIPPED', 'PENDING', 'INBOUND'].includes(raw)) return 'success'
  if (raw.includes('待') || raw.includes('修')) return 'warning'
  return 'info'
}

const filteredRows = computed(() => {
  const kw = filterKw.value.trim().toUpperCase()
  if (!kw) return rows.value
  return rows.value.filter((r) => {
    const blob = `${r.barcode || ''} ${r.purchase_no || ''} ${r.model_code || ''}`.toUpperCase()
    return blob.includes(kw)
  })
})

function isHit(code: string) {
  const hit = (result.value?.barcode || '').trim().toUpperCase()
  return !!hit && (code || '').trim().toUpperCase() === hit
}

function rowClass({ row }: { row: ProductionDayPeer }) {
  return isHit(row.barcode) ? 'hit-row' : ''
}

async function copyText(text: string) {
  const v = (text || '').trim()
  if (!v) return
  try {
    await navigator.clipboard.writeText(v)
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('复制失败')
  }
}

async function onQuery() {
  const code = barcode.value.trim()
  if (code.length < 4) {
    ElMessage.warning('请输入完整序列号')
    return
  }
  loading.value = true
  filterKw.value = ''
  try {
    result.value = await fetchProductionDayTrace(code, scope.value)
    if (!result.value?.found) {
      ElMessage.warning(result.value?.summary || '未找到')
    } else if (result.value.peers_note && !result.value.can_list_peers) {
      ElMessage.warning('仅有推定生产日，未展开同行')
    }
  } catch (e: unknown) {
    result.value = null
    const msg = e instanceof ApiError ? e.message : e instanceof Error ? e.message : '查询失败'
    ElMessage.error(msg)
  } finally {
    loading.value = false
    await nextTick()
    barcodeInputRef.value?.focus?.()
  }
}

async function onExport() {
  const code = (result.value?.barcode || barcode.value).trim()
  if (!code || !canExport.value) return
  exporting.value = true
  try {
    const { blob, filename } = await exportProductionDayTraceBlob(code, scope.value)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.rel = 'noopener'
    document.body.appendChild(a)
    a.click()
    window.setTimeout(() => {
      a.remove()
      URL.revokeObjectURL(url)
    }, 1500)
    ElMessage.success(`已导出 ${result.value?.total ?? 0} 条`)
  } catch (e: unknown) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    exporting.value = false
  }
}

watch(scope, () => {
  if (barcode.value.trim() && result.value) void onQuery()
})

usePageReload(() => {
  if (barcode.value.trim()) void onQuery()
})

onMounted(() => {
  nextTick(() => barcodeInputRef.value?.focus?.())
})
</script>

<style scoped>
.trace-page {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
}

.hero {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 14px 20px;
  padding: 16px 18px 14px;
  background:
    linear-gradient(135deg, #f0f9ff 0%, #ffffff 48%, #f8fafc 100%);
  border-bottom: 1px solid #e2e8f0;
}

.hero-copy h2 {
  margin: 0 0 4px;
  font-size: 18px;
  font-weight: 650;
  color: #0f172a;
  letter-spacing: 0.02em;
}

.hero-copy p {
  margin: 0;
  font-size: 13px;
  color: #64748b;
  line-height: 1.5;
}

.hero-scan {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.scan-input {
  width: min(420px, 70vw);
}

.scope-group {
  flex-shrink: 0;
}

.idle-panel {
  margin: 28px 18px;
  padding: 28px 32px;
  border: 1px dashed #cbd5e1;
  border-radius: 10px;
  background: #f8fafc;
  max-width: 640px;
}

.idle-title {
  font-size: 15px;
  font-weight: 600;
  color: #334155;
  margin-bottom: 12px;
}

.idle-steps {
  margin: 0;
  padding-left: 18px;
  color: #475569;
  font-size: 13px;
  line-height: 1.85;
}

.kpi-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  padding: 12px 16px 4px;
}

.kpi {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 12px 14px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  text-align: left;
}

.kpi.primary {
  background: linear-gradient(160deg, #e0f2fe, #f0f9ff);
  border-color: #bae6fd;
}

.kpi.ok {
  background: #f0fdf4;
  border-color: #bbf7d0;
}

.kpi.warn {
  background: #fffbeb;
  border-color: #fde68a;
}

.kpi .label {
  font-size: 12px;
  color: #64748b;
}

.kpi .value {
  font-size: 22px;
  font-weight: 700;
  color: #0f172a;
  line-height: 1.2;
  word-break: break-all;
}

.kpi .value.sm {
  font-size: 18px;
}

.kpi .value.line-val {
  font-size: 16px;
}

.kpi .sub {
  font-size: 12px;
  color: #94a3b8;
}

.scans-panel {
  margin: 8px 16px 0;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  overflow: hidden;
}

.scans-table {
  width: 100%;
  margin: 0 0 12px;
  padding: 0 12px;
  box-sizing: border-box;
}

.main-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(260px, 320px) minmax(0, 1fr);
  gap: 12px;
  padding: 8px 16px 16px;
}

.board-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  align-self: start;
}

.board-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.board-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 4px;
  background: #0ea5e9;
  color: #fff;
  font-size: 12px;
  font-weight: 600;
}

.board-sn {
  font-size: 15px;
  font-weight: 650;
  color: #0f172a;
  word-break: break-all;
  line-height: 1.4;
}

.board-dl {
  margin: 0;
  display: grid;
  gap: 8px;
}

.board-dl > div {
  display: grid;
  grid-template-columns: 72px 1fr;
  gap: 8px;
  font-size: 13px;
}

.board-dl dt {
  margin: 0;
  color: #94a3b8;
}

.board-dl dd {
  margin: 0;
  color: #1e293b;
  font-weight: 500;
}

.board-dl dd.wrap {
  word-break: break-all;
}

.board-warn {
  margin: 4px 0 0;
  padding: 10px;
  border-radius: 6px;
  background: #fffbeb;
  border: 1px solid #fde68a;
  color: #92400e;
  font-size: 12px;
  line-height: 1.55;
}

.peers-panel {
  min-height: 0;
  display: flex;
  flex-direction: column;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  overflow: hidden;
  padding-bottom: 12px;
}

.peers-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  border-bottom: 1px solid #e2e8f0;
  background: #f8fafc;
}

.peers-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  font-size: 14px;
  color: #0f172a;
}

.peers-alert {
  margin: 10px 12px 0;
}

.peers-table {
  flex: 1;
  min-height: 280px;
  margin: 10px 0 0;
  width: 100%;
  padding: 0 12px;
  box-sizing: border-box;
}

.muted {
  color: #94a3b8;
  font-size: 12px;
  font-weight: 400;
}

.hit {
  font-weight: 650;
  color: #0369a1;
}

.hit-tag {
  margin-left: 6px;
}

:deep(.hit-row) {
  background: #e0f2fe !important;
}

@media (max-width: 1100px) {
  .kpi-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .main-grid {
    grid-template-columns: 1fr;
  }
}
</style>
