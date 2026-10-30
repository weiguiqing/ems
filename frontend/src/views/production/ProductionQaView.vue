<template>
  <KgwListPage
    v-model:keyword="q"
    :loading="loading"
    :total="filtered.length"
    search-placeholder="QA单号/加工单/订单/料号/品名"
    @refresh="load"
    @search="noop"
  >
    <template #extra-actions>
      <span class="hint">待判定 {{ summary.pending }} · 已判定 {{ summary.judged }} · 合格可入 {{ summary.passReady }}</span>
    </template>

    <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />

    <div class="qa-summary">
      <button
        type="button"
        class="qa-stat"
        :class="{ active: statusTab === '' }"
        @click="statusTab = ''"
      >
        <span class="qa-stat-label">全部</span>
        <span class="qa-stat-value">{{ summary.total }}</span>
      </button>
      <button
        type="button"
        class="qa-stat warn"
        :class="{ active: statusTab === 'draft' }"
        @click="statusTab = 'draft'"
      >
        <span class="qa-stat-label">待判定</span>
        <span class="qa-stat-value">{{ summary.pending }}</span>
      </button>
      <button
        type="button"
        class="qa-stat ok"
        :class="{ active: statusTab === 'pass' }"
        @click="statusTab = 'pass'"
      >
        <span class="qa-stat-label">合格</span>
        <span class="qa-stat-value">{{ summary.pass }}</span>
      </button>
      <button
        type="button"
        class="qa-stat bad"
        :class="{ active: statusTab === 'fail' }"
        @click="statusTab = 'fail'"
      >
        <span class="qa-stat-label">不合格</span>
        <span class="qa-stat-value">{{ summary.fail }}</span>
      </button>
      <button
        type="button"
        class="qa-stat mid"
        :class="{ active: statusTab === 'partial' }"
        @click="statusTab = 'partial'"
      >
        <span class="qa-stat-label">部分合格</span>
        <span class="qa-stat-value">{{ summary.partial }}</span>
      </button>
    </div>

    <el-table
      v-loading="loading"
      :data="filtered"
      border
      stripe
      size="small"
      height="100%"
      highlight-current-row
      :row-class-name="rowClassName"
      @row-dblclick="(row: QaDoc) => openDoc(row)"
    >
      <el-table-column type="index" label="#" width="48" />
      <el-table-column prop="qa_no" label="QA单号" width="150" />
      <el-table-column prop="mo_no" label="加工单" width="140" />
      <el-table-column prop="source_so_no" label="销售订单" width="140" show-overflow-tooltip />
      <el-table-column prop="material_code" label="成品编码" width="140" show-overflow-tooltip />
      <el-table-column prop="material_name" label="品名" min-width="140" show-overflow-tooltip />
      <el-table-column prop="qty" label="送检" width="80" align="right" />
      <el-table-column prop="pass_qty" label="合格" width="80" align="right" />
      <el-table-column prop="fail_qty" label="不合格" width="88" align="right" />
      <el-table-column label="状态" width="88" align="center">
        <template #default="{ row }">
          <el-tag :type="statusTag(row)" size="small" effect="plain">
            {{ row.status_label || STATUS_LABEL[row.status] || row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="结果" width="96" align="center">
        <template #default="{ row }">
          <el-tag v-if="row.status === 'judged'" :type="resultTag(row)" size="small">
            {{ row.result_label || RESULT_LABEL[row.result] || row.result }}
          </el-tag>
          <span v-else class="muted">—</span>
        </template>
      </el-table-column>
      <el-table-column prop="judged_by" label="判定人" width="100" show-overflow-tooltip />
      <el-table-column label="操作" width="260" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openDoc(row)">打开</el-button>
          <el-button v-if="row.status === 'draft'" link type="warning" size="small" @click="openJudge(row)">
            判定
          </el-button>
          <el-button
            v-if="row.status === 'judged' && Number(row.pass_qty) > 0"
            link
            type="success"
            size="small"
            @click="onFg(row)"
          >
            生成入库
          </el-button>
          <el-button v-if="row.mo_id" link size="small" @click="openFusion(row)">链路</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-drawer
      v-model="drawerOpen"
      :title="drawerTitle"
      size="560px"
      destroy-on-close
      :close-on-click-modal="false"
    >
      <template v-if="cur">
        <el-descriptions :column="2" size="small" border class="qa-desc">
          <el-descriptions-item label="QA单号">{{ cur.qa_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="statusTag(cur)" size="small">
              {{ cur.status_label || STATUS_LABEL[cur.status] || cur.status }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="加工单">{{ cur.mo_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="销售订单">{{ cur.source_so_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="成品编码" :span="2">{{ cur.material_code || '—' }}</el-descriptions-item>
          <el-descriptions-item label="品名" :span="2">{{ cur.material_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="工单数量">{{ num(cur.mo_qty) }}</el-descriptions-item>
          <el-descriptions-item label="已领套数">{{ num(cur.mo_issued_sets) }}</el-descriptions-item>
          <el-descriptions-item label="已入库">{{ num(cur.mo_fg_qty) }}</el-descriptions-item>
          <el-descriptions-item label="本批送检">
            <strong class="qa-qty">{{ num(cur.qty) }}</strong>
          </el-descriptions-item>
        </el-descriptions>

        <template v-if="cur.status === 'draft'">
          <div class="qa-judge-block">
            <div class="qa-judge-title">本批判定</div>
            <p class="muted qa-judge-hint">
              合格 + 不合格 ≤ 送检 {{ num(cur.qty) }}。未填部分视为本批未判定（不计入合格入库）。
            </p>
            <div class="qa-quick">
              <el-button size="small" type="success" plain @click="fillAllPass">全部合格</el-button>
              <el-button size="small" type="danger" plain @click="fillAllFail">全部不合格</el-button>
              <el-button size="small" plain @click="fillBalancePass">余量作合格</el-button>
              <el-button size="small" plain @click="fillBalanceFail">余量作不合格</el-button>
            </div>
            <el-form label-width="88px" class="qa-form" @submit.prevent>
              <el-form-item label="合格数">
                <el-input-number
                  v-model="passQty"
                  :min="0"
                  :max="Math.max(0, Number(cur.qty) || 0)"
                  :precision="4"
                  :controls="true"
                  style="width: 180px"
                />
              </el-form-item>
              <el-form-item label="不合格数">
                <el-input-number
                  v-model="failQty"
                  :min="0"
                  :max="Math.max(0, Number(cur.qty) || 0)"
                  :precision="4"
                  :controls="true"
                  style="width: 180px"
                />
              </el-form-item>
              <el-form-item label="判定备注">
                <el-input
                  v-model="judgeRemark"
                  type="textarea"
                  :rows="2"
                  maxlength="200"
                  show-word-limit
                  placeholder="不良现象、抽检说明等（可选）"
                />
              </el-form-item>
            </el-form>
            <div class="qa-preview">
              <div>
                <span class="muted">判定合计</span>
                <strong :class="{ bad: judgeOver }">{{ judgeSum }}</strong>
                <span class="muted"> / 送检 {{ num(cur.qty) }}</span>
              </div>
              <div>
                <span class="muted">合格率</span>
                <strong>{{ passRateText }}</strong>
              </div>
              <div>
                <span class="muted">未判定余量</span>
                <strong>{{ judgeRemain }}</strong>
              </div>
              <div v-if="judgeOver" class="qa-over">已超过送检量，请调低合格或不合格数</div>
            </div>
          </div>
          <div class="qa-actions">
            <el-button @click="drawerOpen = false">取消</el-button>
            <el-button type="primary" :loading="saving" :disabled="!canJudge" @click="onJudge">
              提交判定
            </el-button>
          </div>
        </template>

        <template v-else>
          <div class="qa-result-block">
            <div class="qa-result-row">
              <span class="muted">判定结果</span>
              <el-tag :type="resultTag(cur)" size="default">
                {{ cur.result_label || RESULT_LABEL[cur.result] || cur.result }}
              </el-tag>
            </div>
            <div class="qa-result-grid">
              <div>
                <div class="muted">合格</div>
                <div class="qa-big ok">{{ num(cur.pass_qty) }}</div>
              </div>
              <div>
                <div class="muted">不合格</div>
                <div class="qa-big bad">{{ num(cur.fail_qty) }}</div>
              </div>
              <div>
                <div class="muted">合格率</div>
                <div class="qa-big">{{ judgedPassRate(cur) }}</div>
              </div>
            </div>
            <el-descriptions :column="1" size="small" border style="margin-top: 12px">
              <el-descriptions-item label="判定人">{{ cur.judged_by || '—' }}</el-descriptions-item>
              <el-descriptions-item label="判定时间">{{ formatAt(cur.judged_at) }}</el-descriptions-item>
              <el-descriptions-item label="备注">{{ cur.remark || '—' }}</el-descriptions-item>
              <el-descriptions-item label="创建人">{{ cur.created_by || '—' }}</el-descriptions-item>
            </el-descriptions>
          </div>
          <div class="qa-actions">
            <el-button v-if="cur.mo_id" @click="openFusion(cur)">全链路</el-button>
            <el-button
              v-if="Number(cur.pass_qty) > 0"
              type="success"
              :loading="fgSaving"
              @click="onFg(cur)"
            >
              生成成品入库
            </el-button>
          </div>
        </template>
      </template>
    </el-drawer>

    <MoFusionDrawer v-model="fusionOpen" :mo-id="fusionMoId" :title="fusionTitle" />
  </KgwListPage>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import MoFusionDrawer from '@/components/production/MoFusionDrawer.vue'
import { createFgFromQa, createQaFromMo, fetchQas, judgeQa, type QaDoc } from '@/api/production'

const router = useRouter()
const route = useRoute()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})

const STATUS_LABEL: Record<string, string> = {
  draft: '待判定',
  judged: '已判定',
  void: '作废',
}
const RESULT_LABEL: Record<string, string> = {
  pending: '待判定',
  pass: '合格',
  fail: '不合格',
  partial: '部分合格',
}

const loading = ref(false)
const saving = ref(false)
const fgSaving = ref(false)
const q = ref(String(route.query.q || ''))
const statusTab = ref('')
const rows = ref<QaDoc[]>([])
const drawerOpen = ref(false)
const cur = ref<QaDoc | null>(null)
const passQty = ref(0)
const failQty = ref(0)
const judgeRemark = ref('')
const fusionOpen = ref(false)
const fusionMoId = ref(0)
const fusionTitle = ref('全链路')

const drawerTitle = computed(() => {
  if (!cur.value) return 'QA 判定'
  const no = cur.value.qa_no || ''
  return cur.value.status === 'draft' ? `QA 判定 · ${no}` : `QA 详情 · ${no}`
})

const summary = computed(() => {
  const list = scopedRows.value
  return {
    total: list.length,
    pending: list.filter((r) => r.status === 'draft').length,
    judged: list.filter((r) => r.status === 'judged').length,
    pass: list.filter((r) => r.status === 'judged' && r.result === 'pass').length,
    fail: list.filter((r) => r.status === 'judged' && r.result === 'fail').length,
    partial: list.filter((r) => r.status === 'judged' && r.result === 'partial').length,
    passReady: list.filter((r) => r.status === 'judged' && Number(r.pass_qty) > 0).length,
  }
})

const scopedRows = computed(() => {
  const sid = routeSoId.value
  let list = rows.value
  if (sid) {
    const hit = list.filter((r) => Number(r.source_so_id || 0) === sid)
    if (hit.length) list = hit
  }
  return list
})

const filtered = computed(() => {
  let list = scopedRows.value
  const tab = statusTab.value
  if (tab === 'draft') list = list.filter((r) => r.status === 'draft')
  else if (tab === 'pass' || tab === 'fail' || tab === 'partial') {
    list = list.filter((r) => r.status === 'judged' && r.result === tab)
  }
  const k = q.value.trim().toLowerCase()
  if (!k) return list
  return list.filter((r) =>
    [r.qa_no, r.mo_no, r.source_so_no, r.material_code, r.material_name, r.status, r.result]
      .some((x) => String(x || '').toLowerCase().includes(k)),
  )
})

const judgeSum = computed(() => round4(Number(passQty.value) + Number(failQty.value)))
const judgeRemain = computed(() => {
  const qty = Number(cur.value?.qty || 0)
  return round4(Math.max(0, qty - judgeSum.value))
})
const judgeOver = computed(() => {
  const qty = Number(cur.value?.qty || 0)
  return judgeSum.value > qty + 1e-6
})
const passRateText = computed(() => {
  const sum = judgeSum.value
  if (sum <= 1e-9) return '—'
  return `${((Number(passQty.value) / sum) * 100).toFixed(1)}%`
})
const canJudge = computed(() => {
  if (!cur.value || cur.value.status !== 'draft') return false
  if (saving.value) return false
  if (judgeOver.value) return false
  return Number(passQty.value) > 0 || Number(failQty.value) > 0
})

function noop() {}
function num(v: unknown) {
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}
function round4(n: number) {
  return Math.round(n * 10000) / 10000
}
function statusTag(row: QaDoc) {
  if (row.status === 'draft') return 'warning'
  if (row.status === 'judged') return 'success'
  if (row.status === 'void') return 'info'
  return ''
}
function resultTag(row: QaDoc) {
  if (row.result === 'pass') return 'success'
  if (row.result === 'fail') return 'danger'
  if (row.result === 'partial') return 'warning'
  return 'info'
}
function judgedPassRate(row: QaDoc) {
  const p = Number(row.pass_qty) || 0
  const f = Number(row.fail_qty) || 0
  const s = p + f
  if (s <= 1e-9) return '—'
  return `${((p / s) * 100).toFixed(1)}%`
}
function formatAt(v?: string | null) {
  if (!v) return '—'
  return String(v).replace('T', ' ').slice(0, 19)
}

function rowClassName({ row }: { row: QaDoc }) {
  const id = Number(route.query.id || 0)
  if (id && row.id === id) return 'is-focus-doc'
  const k = String(route.query.q || '').trim().toLowerCase()
  if (k && (row.qa_no || '').toLowerCase().includes(k)) return 'is-focus-doc'
  return ''
}

function openFusion(row: QaDoc) {
  if (!row.mo_id) return
  fusionMoId.value = Number(row.mo_id)
  fusionTitle.value = `全链路 · ${row.mo_no || row.mo_id}`
  fusionOpen.value = true
}

function openDoc(row: QaDoc) {
  cur.value = row
  if (row.status === 'draft') {
    passQty.value = Number(row.qty) || 0
    failQty.value = 0
    judgeRemark.value = row.remark || ''
  }
  drawerOpen.value = true
}

function openJudge(row: QaDoc) {
  openDoc(row)
}

function fillAllPass() {
  const qty = Number(cur.value?.qty || 0)
  passQty.value = qty
  failQty.value = 0
}
function fillAllFail() {
  const qty = Number(cur.value?.qty || 0)
  passQty.value = 0
  failQty.value = qty
}
function fillBalancePass() {
  const qty = Number(cur.value?.qty || 0)
  passQty.value = round4(Math.max(0, qty - Number(failQty.value || 0)))
}
function fillBalanceFail() {
  const qty = Number(cur.value?.qty || 0)
  failQty.value = round4(Math.max(0, qty - Number(passQty.value || 0)))
}

async function load() {
  loading.value = true
  try {
    rows.value = (await fetchQas()).items || []
    await focusFromQuery()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function focusFromQuery() {
  const id = Number(route.query.id || 0)
  const moId = Number(route.query.mo_id || 0)
  if (!id && !moId) return
  const hit = id ? rows.value.find((r) => r.id === id) : undefined
  if (hit) {
    openDoc(hit)
    return
  }
  const asMo = moId || id
  if (!(asMo > 0)) return
  const byMo = rows.value.find((r) => Number(r.mo_id || 0) === asMo && r.status === 'draft')
  if (byMo) {
    openDoc(byMo)
    return
  }
  const judged = rows.value.find((r) => Number(r.mo_id || 0) === asMo)
  if (judged && !moId) {
    openDoc(judged)
    return
  }
  try {
    const qa = await createQaFromMo(asMo)
    ElMessage.success(`已建 QA ${qa.qa_no}`)
    rows.value = (await fetchQas()).items || []
    const fresh = rows.value.find((r) => r.id === qa.id)
    if (fresh) openDoc(fresh)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '建送检失败')
  }
}

async function onJudge() {
  if (!cur.value || !canJudge.value) return
  saving.value = true
  const judged = cur.value
  try {
    const updated = await judgeQa(judged.id, passQty.value, failQty.value, judgeRemark.value)
    ElMessage.success(
      `已判定：合格 ${updated.pass_qty} · 不合格 ${updated.fail_qty}（${updated.result_label || updated.result}）`,
    )
    await load()
    const fresh = rows.value.find((r) => r.id === judged.id) || updated
    cur.value = fresh
    if (Number(fresh.pass_qty) > 0) {
      try {
        await ElMessageBox.confirm('品质判定完成。下一步：生成成品入库单。', '下一步', {
          type: 'success',
          confirmButtonText: '去入库',
          cancelButtonText: '稍后',
        })
        await onFg(fresh)
      } catch {
        /* 稍后，抽屉仍打开看结果 */
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    saving.value = false
  }
}

async function onFg(row: QaDoc) {
  fgSaving.value = true
  try {
    const fg = await createFgFromQa(row.id, false)
    ElMessage.success(`已建入库 ${fg.receipt_no}`)
    const soId = fg.source_so_id || row.source_so_id || routeSoId.value
    const qq = encodeURIComponent(fg.receipt_no || row.mo_no || '')
    const parts = [
      `id=${fg.id}`,
      qq ? `q=${qq}` : '',
      soId ? `so_id=${soId}` : '',
      'create=1',
    ].filter(Boolean)
    try {
      await ElMessageBox.confirm('入库单已生成。下一步：打开并过账。', '下一步', {
        type: 'success',
        confirmButtonText: '打开入库单',
        cancelButtonText: '稍后',
      })
    } catch {
      /* 稍后仍跳转定位 */
    }
    drawerOpen.value = false
    await router.push(`/production/fg-receipt?${parts.join('&')}`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    fgSaving.value = false
  }
}

watch(
  () => [route.query.id, route.query.q, route.query.so_id, route.query.mo_id, route.query.create],
  ([, qq]) => {
    if (qq != null) q.value = String(qq || '')
    void load()
  },
)

usePageReload(load)
</script>

<style scoped>
.hint {
  color: var(--erp-text-muted);
  font-size: 12px;
  margin-right: 8px;
}
.muted {
  color: var(--erp-text-muted);
  font-size: 12px;
}
.qa-summary {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.qa-stat {
  min-width: 88px;
  padding: 8px 12px;
  border: 1px solid var(--el-border-color);
  background: var(--el-bg-color);
  border-radius: 6px;
  cursor: pointer;
  text-align: left;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.qa-stat:hover {
  border-color: var(--el-color-primary-light-5);
}
.qa-stat.active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}
.qa-stat-label {
  font-size: 12px;
  color: var(--erp-text-muted);
}
.qa-stat-value {
  font-size: 18px;
  font-weight: 600;
  line-height: 1.2;
}
.qa-stat.warn .qa-stat-value {
  color: var(--el-color-warning);
}
.qa-stat.ok .qa-stat-value {
  color: var(--el-color-success);
}
.qa-stat.bad .qa-stat-value {
  color: var(--el-color-danger);
}
.qa-stat.mid .qa-stat-value {
  color: var(--el-color-warning-dark-2, #b88230);
}
.qa-desc {
  margin-bottom: 16px;
}
.qa-qty {
  font-size: 16px;
}
.qa-judge-block {
  margin-top: 4px;
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  background: var(--el-fill-color-blank);
}
.qa-judge-title {
  font-weight: 600;
  margin-bottom: 4px;
}
.qa-judge-hint {
  margin: 0 0 10px;
  font-size: 12px;
}
.qa-quick {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}
.qa-form :deep(.el-form-item) {
  margin-bottom: 12px;
}
.qa-preview {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 16px;
  padding: 10px 12px;
  background: var(--el-fill-color-light);
  border-radius: 6px;
  font-size: 13px;
}
.qa-preview .bad {
  color: var(--el-color-danger);
}
.qa-over {
  grid-column: 1 / -1;
  color: var(--el-color-danger);
  font-size: 12px;
}
.qa-result-block {
  margin-top: 4px;
}
.qa-result-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}
.qa-result-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
}
.qa-big {
  font-size: 22px;
  font-weight: 650;
  margin-top: 2px;
}
.qa-big.ok {
  color: var(--el-color-success);
}
.qa-big.bad {
  color: var(--el-color-danger);
}
.qa-actions {
  margin-top: 20px;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
:deep(tr.is-focus-doc > td.el-table__cell) {
  background: #eff6ff !important;
}
</style>
