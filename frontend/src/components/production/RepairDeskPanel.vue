<template>
  <div class="repair-desk">
    <header class="repair-hero">
      <div>
        <p class="kicker">{{ segmentTitle }}维修台</p>
        <h1>{{ segmentTitle }}待修板 · 扫码开工 · 留档过站</h1>
        <p class="sub">
          只显示本段（{{ segmentTitle }}）送来的待修板。扫码认板开始修；修好后填写不良现象、位号、怎么修好，再去维修QA关单。
        </p>
      </div>
      <div class="stats">
        <div class="stat">
          <strong>{{ openCount }}</strong>
          <span>待修</span>
        </div>
        <div class="stat">
          <strong>{{ repairingCount }}</strong>
          <span>维修中</span>
        </div>
      </div>
    </header>

    <section class="repair-scan">
      <label class="field grow">
        <span>扫板码认板</span>
        <el-input
          ref="scanRef"
          v-model="scanCode"
          size="large"
          clearable
          placeholder="扫维修板码，回车开始修"
          @keyup.enter="onScanStart"
        />
      </label>
      <el-button type="primary" size="large" :loading="starting" @click="onScanStart">开始维修</el-button>
      <el-button size="large" :loading="loading" @click="reload">刷新列表</el-button>
    </section>

    <div class="repair-grid">
      <section class="panel">
        <div class="panel-head">
          <h3>全部待修 / 维修中</h3>
          <span class="muted">{{ filterHint }}</span>
        </div>
        <el-table
          v-loading="loading"
          :data="tickets"
          border
          size="small"
          max-height="420"
          highlight-current-row
          empty-text="暂无待修板"
          @row-click="pickTicket"
          @row-dblclick="onRowStart"
        >
          <el-table-column prop="status_label" label="状态" width="88" />
          <el-table-column prop="barcode" label="板码" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <el-button link type="primary" @click.stop="onRowStart(row)">{{ row.barcode }}</el-button>
            </template>
          </el-table-column>
          <el-table-column prop="defect_pairs" label="位号+现象" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.defect_pairs" class="defect-pairs">{{ row.defect_pairs }}</span>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="purchase_no" label="订单" min-width="120" show-overflow-tooltip />
          <el-table-column prop="fail_station_label" label="不良站" width="90" show-overflow-tooltip />
          <el-table-column prop="opened_at" label="送修时间" width="150" />
          <el-table-column label="操作" width="88" fixed="right">
            <template #default="{ row }">
              <el-button type="primary" link @click.stop="onRowStart(row)">开始修</el-button>
            </template>
          </el-table-column>
        </el-table>
      </section>

      <section class="panel form-panel" :class="{ locked: !current }">
        <div class="panel-head">
          <h3>{{ current ? '维修留档' : '请先扫码或点选待修板' }}</h3>
          <span v-if="current" class="muted">
            {{ current.id ? `#${current.id}` : 'AOI待修' }} · {{ current.barcode }}
          </span>
        </div>
        <template v-if="current">
          <div class="meta">
            <span>订单 {{ current.purchase_no || '—' }}</span>
            <span>料号 {{ current.model_code || '—' }}</span>
            <span>不良站 {{ current.fail_station_label || current.fail_station || '—' }}</span>
            <span>{{ current.status_label || current.status }}</span>
          </div>
          <div v-if="aoiHintPairs || aoiHintImages.length || aoiImageHint" class="aoi-hint">
            <div v-if="aoiHintPairs" class="aoi-hint-row">
              <strong>AOI 不良</strong>
              <span class="defect-pairs">{{ aoiHintPairs }}</span>
            </div>
            <div v-if="aoiHintPhenom || aoiHintRefdes" class="aoi-hint-row muted-line">
              <span v-if="aoiHintPhenom">现象 {{ aoiHintPhenom }}</span>
              <span v-if="aoiHintRefdes">位号 {{ aoiHintRefdes }}</span>
            </div>
            <div class="aoi-imgs">
              <template v-if="aoiHintImages.length">
                <a
                  v-for="(src, i) in aoiHintImages"
                  :key="i"
                  :href="src"
                  target="_blank"
                  rel="noopener"
                  class="aoi-thumb"
                >
                  <img :src="src" alt="AOI不良图" />
                </a>
              </template>
              <p v-else class="img-empty">{{ aoiImageHint || '暂无机台不良图' }}</p>
            </div>
          </div>
          <el-form label-position="top" @submit.prevent>
            <el-form-item label="不良现象" required>
              <el-input
                v-model="form.defect_symptom"
                type="textarea"
                :rows="2"
                maxlength="512"
                show-word-limit
                placeholder="例如：虚焊、短路、元件损坏…"
              />
            </el-form-item>
            <el-form-item label="维修位号" required>
              <el-input
                v-model="form.repair_refdes"
                maxlength="256"
                show-word-limit
                placeholder="例如：R12,C5,U3"
              />
            </el-form-item>
            <el-form-item label="怎么修好的" required>
              <el-input
                v-model="form.repair_action"
                type="textarea"
                :rows="3"
                maxlength="512"
                show-word-limit
                placeholder="例如：补焊 R12；更换 C5 电容…"
              />
            </el-form-item>
          </el-form>
          <div class="actions">
            <el-button type="primary" size="large" :loading="saving" @click="onComplete">
              修好并留档
            </el-button>
            <el-button size="large" :disabled="!nextQaPath" @click="goQa">去维修QA</el-button>
          </div>
          <p v-if="tip" class="tip">{{ tip }}</p>
        </template>
        <p v-else class="empty-hint">扫板码后在此填写不良现象、维修位号、怎么修好的。</p>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  completeRepairWork,
  fetchRepairTickets,
  startRepairTicket,
  submitProcessScan,
  type RepairTicket,
} from '@/api/processScan'
import { speakScanMessage, preloadScanVoice } from '@/utils/scanVoice'

const props = withDefaults(
  defineProps<{
    purchaseNo?: string
    soId?: number
    initialBarcode?: string
    /** smt / dip / assy */
    segment?: string
  }>(),
  { segment: '' },
)

const router = useRouter()
const loading = ref(false)
const starting = ref(false)
const saving = ref(false)
const tickets = ref<RepairTicket[]>([])
const current = ref<RepairTicket | null>(null)
const scanCode = ref('')
const scanRef = ref<{ focus?: () => void } | null>(null)
const tip = ref('')
const nextQaPath = ref('')
const form = reactive({
  defect_symptom: '',
  repair_refdes: '',
  repair_action: '',
})

const segmentKey = computed(() => {
  const s = (props.segment || '').trim().toLowerCase()
  if (s === '整机' || s === 'assy' || s === 'zz') return 'assy'
  if (s === 'smt') return 'smt'
  if (s === 'dip') return 'dip'
  return ''
})
const segmentTitle = computed(() => {
  if (segmentKey.value === 'smt') return 'SMT'
  if (segmentKey.value === 'dip') return 'DIP'
  if (segmentKey.value === 'assy') return '整机'
  return '返工'
})

const aoiHintPairs = computed(() => String(current.value?.defect_pairs || '').trim())
const aoiHintPhenom = computed(() =>
  String(current.value?.defect_phenomenon || current.value?.defect_symptom || '').trim(),
)
const aoiHintRefdes = computed(() =>
  String(current.value?.defect_refdes || current.value?.repair_refdes || '').trim(),
)
const aoiHintImages = computed(() =>
  (current.value?.defect_images || []).map((u) => String(u || '').trim()).filter(Boolean),
)
const aoiImageHint = computed(() => String(current.value?.defect_image_hint || '').trim())

const openCount = computed(() => tickets.value.filter((t) => t.status === 'open').length)
const repairingCount = computed(() => tickets.value.filter((t) => t.status === 'repairing').length)
const filterHint = computed(() => {
  const seg = segmentTitle.value === '返工' ? '全部未关闭' : `${segmentTitle.value}段`
  return props.purchaseNo ? `${seg} · 订单 ${props.purchaseNo}` : `显示${seg}待修/维修中`
})

function fillForm(t: RepairTicket | null) {
  form.defect_symptom =
    t?.defect_symptom || t?.defect_phenomenon || t?.defect_pairs || ''
  form.repair_refdes = t?.repair_refdes || t?.defect_refdes || ''
  form.repair_action = t?.repair_action || ''
  tip.value = ''
  nextQaPath.value = ''
  if (t?.has_repair_log) {
    tip.value = '已有维修留档，可去维修QA关单'
    const q = encodeURIComponent((t.purchase_no || t.barcode || '').trim())
    nextQaPath.value = `/production/stations?station=W41${q ? `&q=${q}` : ''}`
  }
}

function pickTicket(row: RepairTicket) {
  current.value = row
  scanCode.value = row.barcode || ''
  fillForm(row)
}

function focusScan() {
  void nextTick(() => {
    const inst = scanRef.value as { focus?: () => void; input?: HTMLInputElement } | null
    inst?.focus?.()
    inst?.input?.focus?.()
  })
}

async function reload() {
  loading.value = true
  try {
    const res = await fetchRepairTickets({
      status: 'active',
      purchase_no: (props.purchaseNo || '').trim() || undefined,
      so_id: props.soId && props.soId > 0 ? props.soId : undefined,
      segment: segmentKey.value || undefined,
      limit: 500,
    })
    const want = segmentKey.value
    tickets.value = (res.items || []).filter((t) => {
      if (!want) return true
      const seg = String(t.repair_segment || '').trim().toLowerCase()
      if (seg === want) return true
      if (!seg) return false
      return false
    })
    if (current.value) {
      const hit = tickets.value.find((t) => t.id === current.value!.id)
      current.value = hit || null
      fillForm(current.value)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载待修失败')
  } finally {
    loading.value = false
  }
}

/** 点列表板码 / 双击行：带入并开工 */
async function onRowStart(row: RepairTicket) {
  pickTicket(row)
  await onScanStart()
}

async function onScanStart() {
  if (starting.value) return
  const code =
    scanCode.value.trim() ||
    (current.value?.barcode || '').trim()
  if (!code) {
    ElMessage.warning('请先扫板码，或点列表里的板码/「开始修」')
    focusScan()
    return
  }
  scanCode.value = code
  starting.value = true
  try {
    const res = await startRepairTicket({
      barcode: code,
      segment: segmentKey.value || undefined,
    })
    current.value = res.ticket
    fillForm(res.ticket)
    ElMessage.success(res.message || '已开始维修，请在右侧填写留档')
    try {
      speakScanMessage('通过', 'ok')
    } catch {
      /* 语音失败不影响开工 */
    }
    try {
      await reload()
      const hit = tickets.value.find((t) => t.id === res.ticket.id)
      if (hit) {
        current.value = hit
        fillForm(hit)
      }
    } catch {
      /* 列表刷新失败时右侧表单仍可用 */
    }
  } catch (e) {
    const msg = e instanceof Error ? e.message : '认板失败'
    ElMessage.error(msg)
    try {
      speakScanMessage('不通过', 'err')
    } catch {
      /* ignore */
    }
  } finally {
    starting.value = false
    scanCode.value = ''
    focusScan()
  }
}

async function onComplete() {
  if (!current.value) return
  saving.value = true
  tip.value = ''
  try {
    const res = await completeRepairWork({
      ticket_id: current.value.id,
      barcode: current.value.barcode,
      defect_symptom: form.defect_symptom,
      repair_refdes: form.repair_refdes,
      repair_action: form.repair_action,
    })
    current.value = res.ticket
    fillForm(res.ticket)
    // 同步记一笔 W40 过站（已有留档，后端才放行）
    try {
      await submitProcessScan({
        station: 'W40',
        barcode: res.ticket.barcode,
        purchase_no: res.ticket.purchase_no || props.purchaseNo || '',
        result: 'pass',
      })
    } catch {
      /* 已扫过 W40 时忽略 */
    }
    nextQaPath.value = res.next_path || ''
    tip.value = res.message || '留档成功'
    ElMessage.success(res.message || '维修留档已保存')
    speakScanMessage('通过', 'ok')
    await reload()
  } catch (e) {
    const msg = e instanceof Error ? e.message : '保存失败'
    ElMessage.error(msg)
    speakScanMessage('不通过', 'err')
  } finally {
    saving.value = false
  }
}

function goQa() {
  if (nextQaPath.value) void router.push(nextQaPath.value)
}

watch(
  () => [props.purchaseNo, props.soId, props.segment] as const,
  () => {
    current.value = null
    void reload()
  },
)

watch(
  () => props.initialBarcode,
  async (bc, prev) => {
    const code = (bc || '').trim()
    if (!code || code === (prev || '').trim()) return
    scanCode.value = code
    await onScanStart()
  },
)

onMounted(async () => {
  preloadScanVoice()
  await reload()
  if (props.initialBarcode?.trim()) {
    scanCode.value = props.initialBarcode.trim()
    await onScanStart()
  } else {
    focusScan()
  }
})
</script>

<style scoped>
.repair-desk {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.repair-hero {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: flex-start;
}
.kicker {
  margin: 0;
  font-size: 12px;
  color: var(--erp-text-muted, #64748b);
  letter-spacing: 0.04em;
}
.repair-hero h1 {
  margin: 4px 0;
  font-size: 22px;
  font-weight: 700;
  color: #0f172a;
}
.sub {
  margin: 0;
  color: #64748b;
  font-size: 13px;
}
.stats {
  display: flex;
  gap: 10px;
}
.stat {
  min-width: 72px;
  padding: 10px 14px;
  border-radius: 12px;
  background: #fff7ed;
  border: 1px solid #fdba74;
  text-align: center;
}
.stat strong {
  display: block;
  font-size: 22px;
  color: #c2410c;
}
.stat span {
  font-size: 12px;
  color: #9a3412;
}
.repair-scan {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  flex-wrap: wrap;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 220px;
}
.field.grow {
  flex: 1;
}
.field span {
  font-size: 12px;
  color: #64748b;
}
.repair-grid {
  display: grid;
  grid-template-columns: 1.35fr 0.75fr;
  gap: 14px;
}
.defect-pairs {
  color: #b45309;
  font-weight: 600;
}
.aoi-hint {
  margin: 0 0 12px;
  padding: 10px 12px;
  border-radius: 10px;
  background: #fff7ed;
  border: 1px solid #fed7aa;
}
.aoi-hint-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
  font-size: 13px;
  color: #9a3412;
}
.aoi-hint-row strong {
  color: #c2410c;
}
.muted-line {
  margin-top: 4px;
  color: #78716c;
  font-size: 12px;
}
.aoi-imgs {
  margin-top: 8px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.aoi-thumb {
  display: block;
  width: 72px;
  height: 72px;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid #fdba74;
  background: #fff;
}
.aoi-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.img-empty {
  margin: 0;
  font-size: 12px;
  color: #a8a29e;
}
@media (max-width: 1100px) {
  .repair-grid {
    grid-template-columns: 1fr;
  }
}
.panel {
  padding: 12px;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.9);
}
.panel-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin-bottom: 10px;
}
.panel-head h3 {
  margin: 0;
  font-size: 15px;
}
.muted {
  color: #94a3b8;
  font-size: 12px;
}
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 12px;
  font-size: 12px;
  color: #475569;
}
.actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.tip {
  margin: 10px 0 0;
  color: #166534;
  font-size: 13px;
}
.empty-hint {
  margin: 24px 0;
  color: #94a3b8;
  font-size: 13px;
}
.form-panel.locked {
  opacity: 0.92;
}
</style>
