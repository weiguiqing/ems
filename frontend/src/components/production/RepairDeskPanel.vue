<template>
  <div class="repair-desk">
    <header class="repair-toolbar">
      <div class="toolbar-top">
        <div class="toolbar-title">
          <strong>{{ segmentTitle }}维修台</strong>
          <span class="muted">{{ filterHint }}</span>
          <span v-if="segmentKey === 'smt'" class="muted smt-hint"
            >SMT 认有判定人的 FAIL：待修/维修中分开查；无判定人的机台 FAIL 不入</span
          >
        </div>
        <div class="toolbar-scan">
          <span class="repairer-chip on" :title="'当前登录账号自动记为维修员'">
            {{ repairerLabel || '未登录' }}
            <el-button
              v-if="repairerOverridden"
              link
              type="primary"
              size="small"
              @click="clearRepairer"
            >
              改回登录
            </el-button>
          </span>
          <el-input
            ref="badgeRef"
            v-model="badgeCode"
            size="default"
            clearable
            placeholder="代扫他人工号"
            style="width: 132px"
            @keyup.enter="onBadgeScan"
          />
          <el-input
            ref="scanRef"
            v-model="scanCode"
            size="default"
            clearable
            placeholder="扫板码开工"
            class="scan-grow"
            @keyup.enter="onScanStart"
          />
          <el-button type="primary" :loading="starting" @click="onScanStart">开工</el-button>
          <el-button :loading="loading" @click="reload">刷新</el-button>
          <span class="stat-inline"
            ><b>{{ openCount }}</b>待修 · <b>{{ repairingCount }}</b>维修中 · <b>{{ waitQaCount }}</b>待QA</span
          >
        </div>
      </div>
      <div class="toolbar-filters">
        <el-select v-model="listStatus" size="default" style="width: 120px" @change="onFilterSearch">
          <el-option label="待修" value="open" />
          <el-option label="维修中" value="repairing" />
          <el-option label="待QA" value="wait_qa" />
          <el-option label="待复测" value="wait_retest" />
          <el-option label="已闭环" value="closed_ok" />
        </el-select>
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          size="default"
          value-format="YYYY-MM-DD"
          start-placeholder="不良采集起"
          end-placeholder="不良采集止"
          clearable
          unlink-panels
          class="repair-date"
          @change="onFilterSearch"
        />
        <el-input
          v-model="listKeyword"
          size="default"
          clearable
          placeholder="板码/订单/料号/现象"
          class="repair-keyword"
          @keyup.enter="onFilterSearch"
        />
        <el-button type="primary" :loading="loading" @click="onFilterSearch">查询</el-button>
        <el-button @click="onFilterReset">重置</el-button>
        <el-button :disabled="!tickets.length" @click="onExport">导出</el-button>
      </div>
    </header>

    <div class="repair-grid">
      <section class="panel list-panel">
        <el-table
          v-loading="loading"
          :data="tickets"
          border
          size="small"
          height="100%"
          highlight-current-row
          :empty-text="
            listStatus === 'open'
              ? '暂无待修（无判定人 FAIL / 已开单进入维修中）'
              : listStatus === 'repairing'
                ? '暂无维修中单据'
                : '无匹配明细'
          "
          @row-click="pickTicket"
          @row-dblclick="onRowStart"
        >
          <el-table-column type="index" label="序号" width="52" :index="1" />
          <el-table-column label="状态" width="118">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="statusTagType(row)"
                effect="plain"
              >
                {{ row.lifecycle_label || row.status_label || row.status || '—' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="补料" width="78">
            <template #default="{ row }">
              <el-tag
                v-if="row.supp_badge"
                size="small"
                :type="suppListTagType(row.supp_tone)"
                effect="plain"
              >
                {{ row.supp_badge }}
              </el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column prop="barcode" label="板码" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">
              <el-button link type="primary" @click.stop="onRowStart(row)">{{ row.barcode }}</el-button>
            </template>
          </el-table-column>
          <el-table-column prop="defect_pairs" label="位号+现象" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.defect_pairs || row.defect_symptom" class="defect-pairs">{{
                row.defect_pairs || row.defect_symptom
              }}</span>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="purchase_no" label="订单" min-width="110" show-overflow-tooltip />
          <el-table-column prop="fail_station_label" label="不良站" width="80" show-overflow-tooltip />
          <el-table-column label="不良时间" width="148" show-overflow-tooltip>
            <template #default="{ row }">
              <span class="defect-at">{{ formatDefectAt(row) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="判定人" width="100" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.judge_by || row.operator_name || row.operator_no || '—' }}
            </template>
          </el-table-column>
          <el-table-column prop="started_by" label="维修员" width="88" show-overflow-tooltip />
          <el-table-column label="" width="64" fixed="right">
            <template #default="{ row }">
              <el-button type="primary" link @click.stop="onRowStart(row)">修</el-button>
            </template>
          </el-table-column>
        </el-table>
      </section>

      <section class="panel work-panel" :class="{ locked: !current }">
        <template v-if="current">
          <header class="work-head">
            <div>
              <h3>{{ current.barcode }}</h3>
              <p class="meta-line">
                {{ current.id ? `#${current.id}` : '复判FAIL待修' }}
                · {{ current.purchase_no || '无订单' }}
                · {{ current.model_code || '无料号' }}
                · {{ current.fail_station_label || current.fail_station || '—' }}
                · {{ current.status_label || current.status }}
                · 不良 {{ formatDefectAt(current) || '—' }}
                · 判定 {{ current.judge_by || current.operator_name || current.operator_no || '—' }}
              </p>
            </div>
            <span class="repairer-chip sm on">
              {{ repairerLabel || current.started_by || loginRepairerLabel || '未登录' }}
            </span>
          </header>

          <div class="work-body">
            <section v-if="aoiChips.length || aoiHintImages.length" class="zone zone-aoi">
              <div class="zone-head">
                <strong>AOI 不良</strong>
                <span class="muted">{{ aoiChips.length }} 项</span>
              </div>
              <div class="chip-wrap">
                <button
                  v-for="(c, i) in aoiChips"
                  :key="i"
                  type="button"
                  class="aoi-chip"
                  :title="c"
                  @click="onChipClick(c)"
                >
                  {{ c }}
                </button>
              </div>
              <div v-if="aoiHintImages.length" class="aoi-imgs">
                <a
                  v-for="(src, i) in aoiHintImages"
                  :key="i"
                  :href="src"
                  target="_blank"
                  rel="noopener"
                  class="aoi-thumb"
                >
                  <img :src="src" alt="AOI" />
                </a>
              </div>
            </section>

            <section class="zone zone-log">
              <div class="zone-head"><strong>维修留档</strong></div>
              <div class="log-grid">
                <label class="log-field">
                  <span>不良现象 *</span>
                  <el-select
                    v-model="defectSymptomVals"
                    multiple
                    filterable
                    allow-create
                    default-first-option
                    collapse-tags
                    collapse-tags-tooltip
                    :max-collapse-tags="3"
                    clearable
                    placeholder="打字筛选，可选可输"
                    style="width: 100%"
                  >
                    <el-option v-for="opt in defectOptions" :key="opt" :label="opt" :value="opt" />
                  </el-select>
                </label>
                <label class="log-field">
                  <span>维修位号 *</span>
                  <el-input v-model="form.repair_refdes" maxlength="256" placeholder="U105,U103…" />
                </label>
                <label class="log-field full">
                  <span>怎么修好的 *</span>
                  <el-select
                    v-model="repairActionVals"
                    multiple
                    filterable
                    allow-create
                    default-first-option
                    collapse-tags
                    collapse-tags-tooltip
                    :max-collapse-tags="4"
                    clearable
                    placeholder="补焊 / 更换… 打字即可筛选"
                    style="width: 100%"
                  >
                    <el-option v-for="opt in repairActionOptions" :key="opt" :label="opt" :value="opt" />
                  </el-select>
                </label>
              </div>
            </section>

            <section class="zone zone-parts">
              <div class="zone-head">
                <strong>换料</strong>
                <span class="muted">可选 · {{ parts.length }} 行</span>
                <div class="zone-actions">
                  <el-button size="small" type="primary" :loading="partsLooking" @click="onFillFromAoi">
                    一键带料
                  </el-button>
                  <el-button
                    size="small"
                    @click="parts.push({ material_code: '', material_name: '', spec: '', refdes: '', qty: 1 })"
                  >
                    加行
                  </el-button>
                  <el-button size="small" plain :loading="partsSaving" :disabled="!current?.id" @click="onSaveParts">
                    保存
                  </el-button>
                  <el-button
                    size="small"
                    type="warning"
                    plain
                    :loading="suppSaving"
                    :disabled="!current?.id"
                    @click="onCreateSupplement"
                  >
                    开补料
                  </el-button>
                </div>
              </div>
              <el-table :data="parts" size="small" border class="parts-table" empty-text="不换料可留空；点一键带料">
                <el-table-column label="位号" width="88">
                  <template #default="{ row, $index }">
                    <el-input
                      v-model="row.refdes"
                      size="small"
                      @keyup.enter="onRefdesLookup($index)"
                      @blur="onRefdesLookup($index)"
                    />
                  </template>
                </el-table-column>
                <el-table-column label="料号" min-width="120">
                  <template #default="{ row }">
                    <el-input
                      v-model="row.material_code"
                      size="small"
                      :class="{ miss: row.refdes && !row.material_code }"
                    />
                  </template>
                </el-table-column>
                <el-table-column label="名称/规格" min-width="140" show-overflow-tooltip>
                  <template #default="{ row }">
                    <span class="part-cell">
                      {{ row.material_name || '—' }}
                      <small v-if="row.spec">{{ row.spec }}</small>
                      <small v-if="row.substituted_from" class="sub-hint">←{{ row.substituted_from }}</small>
                    </span>
                  </template>
                </el-table-column>
                <el-table-column label="数量" width="100">
                  <template #default="{ row }">
                    <el-input-number v-model="row.qty" size="small" :min="0.001" :step="1" controls-position="right" />
                  </template>
                </el-table-column>
                <el-table-column label="" width="44" align="center">
                  <template #default="{ $index }">
                    <el-button link type="danger" size="small" @click="parts.splice($index, 1)">删</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </section>

            <section v-if="current?.id" class="zone zone-supp">
              <div class="zone-head">
                <strong>本票申补</strong>
                <span class="muted">只看料有没有到线边仓 · 审核走顶栏待办</span>
                <div class="zone-actions">
                  <el-button size="small" :loading="suppLoading" @click="loadSupplements">刷新</el-button>
                </div>
              </div>
              <div v-if="!suppDocs.length && !suppLoading" class="supp-empty">
                有换料时点「开补料」提交坏料申补；主管/PMC 在顶栏待办里审，本台只看进度。
              </div>
              <div
                v-for="d in suppDocs"
                :key="d.id"
                class="supp-card"
                :class="[
                  `tone-${d.repair_progress_tone || 'info'}`,
                  {
                    arrived: d.repair_progress_tone === 'arrived',
                    picked: d.repair_progress_tone === 'picked',
                  },
                ]"
              >
                <div class="supp-main">
                  <strong>{{ d.doc_no }}</strong>
                  <el-tag size="small" :type="suppToneTagType(d.repair_progress_tone || d.status)">
                    {{ d.repair_progress_label || d.status_label || d.status }}
                  </el-tag>
                  <span v-if="d.repair_progress_tone === 'arrived'" class="arrived-hint">可取料</span>
                  <span v-else-if="d.repair_progress_tone === 'picked'" class="picked-hint">继续修</span>
                  <span class="muted">{{ d.shop_segment_label || '' }}</span>
                  <span class="muted">{{ (d.lines || []).length }} 行料</span>
                </div>
              </div>
            </section>
          </div>

          <footer class="work-foot">
            <p v-if="tip" class="tip">{{ tip }}</p>
            <div class="actions">
              <el-button type="primary" :loading="saving" @click="onComplete">修好并留档</el-button>
            </div>
          </footer>
        </template>
        <p v-else class="empty-hint">左侧选板或扫板码开工；维修员默认=当前登录账号。</p>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  completeRepairWork,
  createRepairSupplement,
  fetchRepairParts,
  fetchRepairTickets,
  lookupRefdesMaterials,
  resolveRepairerBadge,
  saveRepairParts,
  startRepairTicket,
  submitProcessScan,
  type RepairPart,
  type RepairTicket,
} from '@/api/processScan'
import { fetchShopSupplements, type ShopSupplementDoc } from '@/api/shopSupplement'
import { emitEmsDataChanged, useEmsDataSync } from '@/composables/useEmsDataSync'
import { useAuthStore } from '@/stores/auth'
import { isEditingField, isQuietReload, mergeListByKey } from '@/utils/mergeListByKey'
import { speakScanMessage, preloadScanVoice } from '@/utils/scanVoice'
import { downloadExcel } from '@/utils/exportExcel'
import {
  joinVocabValues,
  mergeDefectOptions,
  mergeRepairActionOptions,
  rememberDefectCustom,
  rememberRepairActionCustom,
  splitVocabValues,
} from '@/constants/repairVocab'

const props = withDefaults(
  defineProps<{
    purchaseNo?: string
    soId?: number
    initialBarcode?: string
    /** smt / dip / test / assy */
    segment?: string
  }>(),
  { segment: '' },
)

const auth = useAuthStore()
const loading = ref(false)
const starting = ref(false)
const saving = ref(false)
const partsSaving = ref(false)
const partsLooking = ref(false)
const suppSaving = ref(false)
const suppLoading = ref(false)
const suppDocs = ref<ShopSupplementDoc[]>([])
const badgeResolving = ref(false)
const tickets = ref<RepairTicket[]>([])
const current = ref<RepairTicket | null>(null)
const scanCode = ref('')
const badgeCode = ref('')
/** 默认=当前登录；仅「代扫他人工号」时临时覆盖 */
const repairerLabel = ref('')
const repairerOverridden = ref(false)
const scanRef = ref<{ focus?: () => void; input?: HTMLInputElement } | null>(null)
const badgeRef = ref<{ focus?: () => void; input?: HTMLInputElement } | null>(null)
const tip = ref('')
/** 列表筛选：待修 / 维修中分开；默认待修 */
const listStatus = ref('open')
function todayYmd() {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}
/** 默认当天不良采集日 */
const dateRange = ref<[string, string] | null>([todayYmd(), todayYmd()])
const listKeyword = ref('')
const listLimitHit = ref(false)
const lastFetchLimit = ref(500)
const parts = ref<RepairPart[]>([])
const form = reactive({
  defect_symptom: '',
  repair_refdes: '',
  repair_action: '',
})
const defectSymptomVals = ref<string[]>([])
const repairActionVals = ref<string[]>([])

const loginRepairerLabel = computed(() => {
  const u = auth.user
  if (!u) return ''
  const name = (u.display_name || '').trim()
  const no = (u.username || '').trim()
  if (no && name && no !== name) return `${no} ${name}`.trim()
  return name || no
})

function syncRepairerFromLogin() {
  if (repairerOverridden.value) return
  const who = loginRepairerLabel.value
  if (who) repairerLabel.value = who
}

watch(
  defectSymptomVals,
  (vals) => {
    form.defect_symptom = joinVocabValues(vals)
  },
  { deep: true },
)
watch(
  repairActionVals,
  (vals) => {
    form.repair_action = joinVocabValues(vals)
  },
  { deep: true },
)

function mapPart(x: RepairPart): RepairPart {
  return {
    material_code: x.material_code || '',
    material_name: x.material_name || '',
    spec: x.spec || '',
    refdes: x.refdes || '',
    qty: Number(x.qty || 1) || 1,
    unit: x.unit || 'PCS',
    remark: x.remark || '',
    substituted_from: x.substituted_from || '',
  }
}

function requireRepairer(): string {
  syncRepairerFromLogin()
  const who = (repairerLabel.value || loginRepairerLabel.value || '').trim()
  if (!who) {
    ElMessage.warning('未识别登录账号，请重新登录后再留档')
    throw new Error('未识别登录账号')
  }
  return who
}

const segmentKey = computed(() => {
  const s = (props.segment || '').trim().toLowerCase()
  if (s === '整机' || s === 'assy' || s === 'zz') return 'assy'
  if (
    s === '单板测试' ||
    s === '测试' ||
    s === '单板功能' ||
    s === '单板功能维修' ||
    s === 'board_func' ||
    s === 'test'
  )
    return 'test'
  if (s === 'smt') return 'smt'
  if (s === 'dip') return 'dip'
  return ''
})
const segmentTitle = computed(() => {
  if (segmentKey.value === 'smt') return 'SMT'
  if (segmentKey.value === 'dip') return 'DIP'
  if (segmentKey.value === 'test') return '单板功能'
  if (segmentKey.value === 'assy') return '整机'
  return '返工'
})

const aoiHintPairs = computed(() => String(current.value?.defect_pairs || '').trim())
const aoiHintRefdes = computed(() =>
  String(current.value?.defect_refdes || current.value?.repair_refdes || '').trim(),
)
const aoiHintImages = computed(() =>
  (current.value?.defect_images || []).map((u) => String(u || '').trim()).filter(Boolean),
)
const aoiChips = computed(() => {
  const raw = aoiHintPairs.value || aoiHintRefdes.value
  if (!raw) return [] as string[]
  return raw
    .split(/[;；\n]+/)
    .map((s) => s.trim())
    .filter(Boolean)
})

const defectOptions = computed(() =>
  mergeDefectOptions(segmentKey.value, [
    ...defectSymptomVals.value,
    ...splitVocabValues(aoiHintPairs.value),
  ]),
)
const repairActionOptions = computed(() =>
  mergeRepairActionOptions(repairActionVals.value),
)

function onChipClick(chip: string) {
  const parts = chip
    .split(/[\s,，:：]+/)
    .map((x) => x.trim())
    .filter(Boolean)
  const refTok = (parts[0] || '').toUpperCase()
  if (refTok && /^[A-Z]+\d/.test(refTok)) {
    const cur = (form.repair_refdes || '')
      .split(/[,，\s]+/)
      .map((x) => x.trim().toUpperCase())
      .filter(Boolean)
    if (!cur.includes(refTok)) {
      form.repair_refdes = cur.length ? `${cur.join(',')},${refTok}` : refTok
    }
  }
  // 芯片后半段当不良现象（如 U53 连锡）
  const symptom = parts.slice(1).join(' ').trim() || (parts.length === 1 && !/^[A-Z]+\d/.test(refTok) ? parts[0] : '')
  if (symptom && !defectSymptomVals.value.includes(symptom)) {
    defectSymptomVals.value = [...defectSymptomVals.value, symptom]
  }
}

const openCount = computed(() =>
  tickets.value.filter((t) => t.status === 'open' || t.lifecycle === 'open').length,
)
const repairingCount = computed(() =>
  tickets.value.filter(
    (t) =>
      (t.status === 'repairing' || t.lifecycle === 'repairing') &&
      !t.has_repair_log &&
      t.lifecycle !== 'wait_qa',
  ).length,
)
const waitQaCount = computed(() =>
  tickets.value.filter(
    (t) => t.lifecycle === 'wait_qa' || (t.status === 'repairing' && !!t.has_repair_log),
  ).length,
)
const statusFilterLabel = computed(() => {
  const m: Record<string, string> = {
    open: '待修',
    repairing: '维修中',
    active: '待修/维修中',
    wait_qa: '待QA',
    wait_retest: '待复测',
    closed_ok: '已闭环',
  }
  return m[listStatus.value] || '全部'
})
const filterHint = computed(() => {
  const seg = segmentTitle.value === '返工' ? '全部' : `${segmentTitle.value}段`
  const bits = [`${seg}${statusFilterLabel.value}`]
  if (props.purchaseNo) bits.push(`订单 ${props.purchaseNo}`)
  if (dateRange.value?.[0]) bits.push(`${dateRange.value[0]}~${dateRange.value[1] || dateRange.value[0]}`)
  if (listKeyword.value.trim()) bits.push(`含「${listKeyword.value.trim()}」`)
  if (listLimitHit.value) {
    bits.push(`仅显示前 ${lastFetchLimit.value} 条（已达上限，请缩小日期）`)
  } else {
    bits.push(`共 ${tickets.value.length} 条`)
  }
  return bits.join(' · ')
})

function statusTagType(row: RepairTicket) {
  const life = String(row.lifecycle || '').trim()
  const label = String(row.lifecycle_label || row.status_label || '').trim()
  if (life === 'wait_qa' || label.includes('待QA')) return 'warning'
  if (life === 'open' || row.status === 'open' || label.includes('待修')) return 'danger'
  if (life === 'repairing' || label.includes('维修中')) return 'warning'
  return 'info'
}

function fillForm(t: RepairTicket | null) {
  const symptomRaw =
    t?.defect_symptom || t?.defect_phenomenon || t?.defect_pairs || ''
  form.defect_symptom = symptomRaw
  form.repair_refdes = t?.repair_refdes || t?.defect_refdes || ''
  form.repair_action = t?.repair_action || ''
  defectSymptomVals.value = splitVocabValues(symptomRaw)
  repairActionVals.value = splitVocabValues(t?.repair_action || '')
  tip.value = ''
  syncRepairerFromLogin()
  void loadParts(t?.id || 0)
  void loadSupplements(t?.id || 0)
  if (t?.has_repair_log) tip.value = '已有维修留档'
}

function suppToneTagType(toneOrStatus?: string) {
  const t = (toneOrStatus || '').trim()
  if (t === 'picked' || t === 'arrived' || t === 'confirmed') return 'success'
  if (t === 'shipping' || t === 'received') return 'warning'
  if (t === 'wait_wh' || t === 'audited') return ''
  if (t === 'pending' || t === 'draft' || t === 'l1_ok') return 'info'
  if (t === 'void') return 'danger'
  return 'info'
}

function suppListTagType(tone?: string) {
  const t = (tone || '').trim()
  if (t === 'picked' || t === 'arrived') return 'success'
  if (t === 'shipping' || t === 'wait_wh' || t === 'pending') return 'warning'
  return 'info'
}

async function loadSupplements(ticketId?: number) {
  const tid = Number(ticketId ?? current.value?.id ?? 0)
  if (!tid) {
    suppDocs.value = []
    return
  }
  suppLoading.value = true
  try {
    const res = await fetchShopSupplements({ ticket_id: tid, limit: 20 })
    suppDocs.value = res.items || []
  } catch {
    suppDocs.value = []
  } finally {
    suppLoading.value = false
  }
}

async function onBadgeScan() {
  const no = badgeCode.value.trim()
  if (!no || badgeResolving.value) return
  badgeResolving.value = true
  try {
    const res = await resolveRepairerBadge(no)
    repairerLabel.value = res.label || `${res.employee_no} ${res.name || ''}`.trim()
    repairerOverridden.value = true
    badgeCode.value = ''
    ElMessage.success(`已临时改为：${repairerLabel.value}`)
    focusScan()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '工号无效')
    badgeCode.value = ''
    void nextTick(() => {
      badgeRef.value?.focus?.()
      badgeRef.value?.input?.focus?.()
    })
  } finally {
    badgeResolving.value = false
  }
}

function clearRepairer() {
  repairerOverridden.value = false
  badgeCode.value = ''
  syncRepairerFromLogin()
  focusScan()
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

async function reload(opts?: { quiet?: boolean }) {
  const quiet = isQuietReload(opts, tickets.value.length > 0)
  if (!quiet) loading.value = true
  try {
    const st = (listStatus.value || '').trim()
    // 单板功能放宽；SMT/其它段按状态拉取正式单
    const limit =
      st === 'open' || st === 'repairing' || st === 'active'
        ? segmentKey.value === 'test'
          ? 2000
          : 500
        : !st
          ? 500
          : 300
    lastFetchLimit.value = limit
    const res = await fetchRepairTickets({
      status: st || undefined,
      purchase_no: (props.purchaseNo || '').trim() || undefined,
      so_id: props.soId && props.soId > 0 ? props.soId : undefined,
      segment: segmentKey.value || undefined,
      keyword: listKeyword.value.trim() || undefined,
      date_from: dateRange.value?.[0] || undefined,
      date_to: dateRange.value?.[1] || undefined,
      with_lifecycle: true,
      limit,
    })
    const want = segmentKey.value
    const fromDay = (dateRange.value?.[0] || '').trim()
    const toDay = (dateRange.value?.[1] || fromDay).trim()
    const next = (res.items || []).filter((t) => {
      if (want) {
        const seg = String(t.repair_segment || '').trim().toLowerCase()
        if (seg !== want) return false
      }
      // 前端再按不良时间兜底，防止服务端按开单日筛选与展示日不一致
      if (fromDay) {
        const day = String(t.defect_at || t.opened_at || '').trim().slice(0, 10)
        if (day && (day < fromDay || day > toDay)) return false
      }
      return true
    })
    listLimitHit.value = next.length >= limit
    tickets.value = quiet
      ? mergeListByKey(tickets.value, next, (t) => `${t.source || 't'}-${t.id || 0}-${t.barcode || ''}`)
      : next
    if (current.value) {
      const curId = current.value.id
      const curBc = (current.value.barcode || '').trim()
      const hit =
        tickets.value.find((t) => curId && t.id === curId) ||
        tickets.value.find((t) => curBc && (t.barcode || '').trim() === curBc) ||
        null
      // quiet：不重填表单，避免录入中被冲掉
      if (!quiet) {
        current.value = hit
        fillForm(current.value)
      } else if (hit) {
        current.value = hit
      }
    }
  } catch (e) {
    if (!quiet) ElMessage.error(e instanceof Error ? e.message : '加载待修失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function onFilterSearch() {
  // 换日期/状态必须整表替换，禁止静默合并，避免旧 AOI 虚单残留造成「日期对不上」
  tickets.value = []
  current.value = null
  listLimitHit.value = false
  void reload({ quiet: false })
}

function onFilterReset() {
  listStatus.value = 'open'
  dateRange.value = [todayYmd(), todayYmd()]
  listKeyword.value = ''
  tickets.value = []
  current.value = null
  void reload({ quiet: false })
}

/** 不良当时时间：机台采集优先，兼容旧字段 opened_at */
function formatDefectAt(row: RepairTicket | null | undefined) {
  const raw = String(row?.defect_at || row?.opened_at || '').trim()
  if (!raw) return '—'
  // 展示到分钟即可，完整串放 tooltip（列上 show-overflow-tooltip）
  return raw.length >= 16 ? raw.slice(0, 16) : raw
}

function onExport() {
  if (!tickets.value.length) {
    ElMessage.warning('没有可导出的数据')
    return
  }
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')
  const seg = segmentTitle.value || '维修'
  downloadExcel(
    `${seg}维修_${stamp}`,
    ['序号', '状态', '补料', '板码', '位号+现象', '订单', '料号', '不良站', '判定人', '怎么修好', '维修员', '不良时间', '关单时间'],
    tickets.value.map((r, i) => [
      i + 1,
      r.lifecycle_label || r.status_label || r.status || '',
      r.supp_badge || '',
      r.barcode || '',
      r.defect_pairs || r.defect_symptom || '',
      r.purchase_no || '',
      r.model_code || '',
      r.fail_station_label || r.fail_station || '',
      r.judge_by || r.operator_name || r.operator_no || '',
      r.repair_action || '',
      r.started_by || '',
      r.defect_at || r.opened_at || '',
      r.closed_at || '',
    ]),
  )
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
      await reload({ quiet: true })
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
  let who = ''
  try {
    who = requireRepairer()
  } catch {
    return
  }
  saving.value = true
  tip.value = ''
  try {
    if (parts.value.some((p) => (p.material_code || '').trim() && Number(p.qty || 0) > 0) && current.value.id) {
      await saveRepairParts(current.value.id, parts.value)
    }
    rememberDefectCustom(defectSymptomVals.value)
    rememberRepairActionCustom(repairActionVals.value)
    const res = await completeRepairWork({
      ticket_id: current.value.id,
      barcode: current.value.barcode,
      defect_symptom: form.defect_symptom,
      repair_refdes: form.repair_refdes,
      repair_action: form.repair_action,
      repairer: who,
    })
    current.value = res.ticket
    fillForm(res.ticket)
    // 同步记一笔返工维修过站（已有留档，后端才放行）
    try {
      await submitProcessScan({
        station: 'repair',
        barcode: res.ticket.barcode,
        purchase_no: res.ticket.purchase_no || props.purchaseNo || '',
        result: 'pass',
      })
    } catch {
      /* 已扫过返工维修站时忽略 */
    }
    tip.value = res.message || '留档成功'
    ElMessage.success(res.message || '维修留档已保存')
    speakScanMessage('通过', 'ok')
    // 默认「待修/维修中」视图下已留档单离开列表；筛待QA/全部仍可见
    current.value = null
    await reload()
  } catch (e) {
    const msg = e instanceof Error ? e.message : '保存失败'
    ElMessage.error(msg)
    speakScanMessage('不通过', 'err')
  } finally {
    saving.value = false
  }
}


async function loadParts(ticketId: number) {
  if (!ticketId) {
    parts.value = []
    return
  }
  try {
    const res = await fetchRepairParts(ticketId)
    parts.value = (res.items || []).map(mapPart)
  } catch {
    parts.value = []
  }
}

async function onRefdesLookup(index: number) {
  const row = parts.value[index]
  if (!row || !current.value) return
  const ref = (row.refdes || '').trim()
  if (!ref) return
  if ((row.material_code || '').trim()) return
  try {
    const res = await lookupRefdesMaterials({
      model_code: current.value.model_code || '',
      purchase_no: current.value.purchase_no || props.purchaseNo || '',
      refdes_list: [ref],
    })
    const hit = (res.items || [])[0]
    if (!hit) return
    row.refdes = hit.refdes || ref
    row.material_code = hit.material_code || ''
    row.material_name = hit.material_name || ''
    row.spec = hit.spec || ''
    row.unit = hit.unit || 'PCS'
    row.qty = Number(hit.qty || 1) || 1
    row.substituted_from = hit.substituted_from || ''
    if (!row.material_code) {
      ElMessage.warning(`${ref} 未匹配到料号，请手填`)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '位号查料失败')
  }
}

async function onFillFromAoi() {
  if (!current.value) return
  const text = [aoiHintRefdes.value, aoiHintPairs.value, form.repair_refdes]
    .map((x) => String(x || '').trim())
    .filter(Boolean)
    .join('; ')
  if (!text) {
    ElMessage.warning('当前板无不良位号可带出')
    return
  }
  partsLooking.value = true
  try {
    const res = await lookupRefdesMaterials({
      model_code: current.value.model_code || '',
      purchase_no: current.value.purchase_no || props.purchaseNo || '',
      refdes_text: text,
    })
    const items = res.items || []
    if (!items.length) {
      ElMessage.warning('未能解析出位号')
      return
    }
    parts.value = items.map((hit) =>
      mapPart({
        material_code: hit.material_code || '',
        material_name: hit.material_name || '',
        spec: hit.spec || '',
        refdes: hit.refdes || '',
        qty: Number(hit.qty || 1) || 1,
        unit: hit.unit || 'PCS',
        substituted_from: hit.substituted_from || '',
      }),
    )
    const miss = items.filter((x) => !x.material_code).length
    if (miss) {
      ElMessage.warning(`已带出 ${items.length} 行，其中 ${miss} 行未匹配料号请手填`)
    } else {
      ElMessage.success(`已按不良位号带出 ${items.length} 行换料`)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '一键带料失败')
  } finally {
    partsLooking.value = false
  }
}

async function onSaveParts() {
  if (!current.value?.id) {
    ElMessage.warning('请先扫板开正式维修单后再保存换料')
    return
  }
  partsSaving.value = true
  try {
    const res = await saveRepairParts(current.value.id, parts.value)
    parts.value = (res.items || []).map(mapPart)
    ElMessage.success('换料已保存')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存换料失败')
  } finally {
    partsSaving.value = false
  }
}

async function onCreateSupplement() {
  if (!current.value?.id) return
  let who = ''
  try {
    who = requireRepairer()
  } catch {
    return
  }
  suppSaving.value = true
  try {
    await onSaveParts()
    const res = await createRepairSupplement(
      current.value.id,
      segmentKey.value === 'dip' ? 'DIP' : 'SMT',
      who,
    )
    ElMessage.success(res.message || '已提交申补，已推送主管/PMC 待办')
    emitEmsDataChanged({ source: 'shop-supp' })
    await loadSupplements(current.value.id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '开补料失败')
  } finally {
    suppSaving.value = false
  }
}

watch(
  () => [props.purchaseNo, props.soId, props.segment] as const,
  () => {
    current.value = null
    suppDocs.value = []
    void reload({ quiet: true })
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

function repairDeskBusy() {
  return (
    isEditingField() ||
    !!(form.defect_symptom || form.repair_refdes || form.repair_action || partsLooking.value || saving.value)
  )
}

useEmsDataSync((detail) => {
  const force = !!detail.force || detail.source === 'tab-refresh'
  if (!force) return
  if (repairDeskBusy()) return
  void reload()
})

watch(loginRepairerLabel, () => syncRepairerFromLogin(), { immediate: true })

onMounted(async () => {
  preloadScanVoice()
  syncRepairerFromLogin()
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
  gap: 10px;
  height: 100%;
  max-height: var(--ems-content-h);
  min-height: 0;
}
.repair-toolbar {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 8px 12px;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
}
.toolbar-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.toolbar-title {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.toolbar-title strong {
  font-size: 16px;
  color: #0f172a;
}
.toolbar-scan {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  flex: 1;
  justify-content: flex-end;
}
.toolbar-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.repair-date {
  width: 220px !important;
  flex: 0 0 220px;
  max-width: 220px;
}
.toolbar-filters :deep(.repair-date.el-date-editor) {
  width: 220px !important;
  max-width: 220px;
}
.repair-keyword {
  width: 300px;
  flex: 0 0 300px;
}
.scan-grow {
  flex: 1 1 320px;
  min-width: 280px;
  max-width: 380px;
}
.stat-inline {
  font-size: 12px;
  color: #64748b;
  white-space: nowrap;
}
.stat-inline b {
  color: #c2410c;
  margin: 0 2px;
}
.repairer-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 160px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px dashed #cbd5e1;
  background: #f8fafc;
  color: #64748b;
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.repairer-chip.on {
  border-style: solid;
  border-color: #86efac;
  background: #f0fdf4;
  color: #166534;
}
.repairer-chip.sm {
  max-width: 140px;
}
.repair-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(360px, 0.9fr);
  gap: 10px;
}
.panel {
  min-height: 0;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  background: #fff;
  overflow: hidden;
}
.list-panel {
  padding: 0;
  display: flex;
  flex-direction: column;
}
.list-panel :deep(.el-table) {
  flex: 1;
}
.work-panel {
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.work-panel.locked {
  opacity: 0.95;
}
.work-head {
  flex: 0 0 auto;
  display: flex;
  justify-content: space-between;
  gap: 10px;
  align-items: flex-start;
  padding: 10px 12px;
  border-bottom: 1px solid #f1f5f9;
}
.work-head h3 {
  margin: 0;
  font-size: 15px;
  color: #0f172a;
  word-break: break-all;
}
.meta-line {
  margin: 4px 0 0;
  font-size: 12px;
  color: #64748b;
  line-height: 1.4;
}
.work-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding: 8px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.zone {
  border: 1px solid #f1f5f9;
  border-radius: 8px;
  padding: 8px;
  background: #fafafa;
}
.zone-aoi {
  background: #fff7ed;
  border-color: #fed7aa;
}
.zone-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}
.zone-head strong {
  font-size: 13px;
  color: #0f172a;
}
.zone-actions {
  margin-left: auto;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.chip-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  max-height: 72px;
  overflow: auto;
}
.aoi-chip {
  border: 1px solid #fdba74;
  background: #fff;
  color: #9a3412;
  border-radius: 6px;
  padding: 2px 8px;
  font-size: 12px;
  cursor: pointer;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.aoi-chip:hover {
  background: #ffedd5;
}
.aoi-imgs {
  margin-top: 6px;
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.aoi-thumb {
  width: 44px;
  height: 44px;
  border-radius: 6px;
  overflow: hidden;
  border: 1px solid #fdba74;
}
.aoi-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.log-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.log-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: #64748b;
}
.log-field.full {
  grid-column: 1 / -1;
}
.zone-parts {
  flex: 1 1 auto;
  min-height: 140px;
  display: flex;
  flex-direction: column;
  background: #fff;
}
.zone-supp {
  flex: 0 0 auto;
  background: #fffbeb;
  border-top: 1px solid #fde68a;
  padding-bottom: 8px;
}
.supp-empty {
  padding: 8px 4px;
  color: #92400e;
  font-size: 12px;
}
.supp-card {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  margin-bottom: 6px;
  border: 1px solid #fcd34d;
  border-radius: 8px;
  background: #fff;
}
.supp-card.tone-pending,
.supp-card.tone-wait_wh {
  border-color: #cbd5e1;
  background: #f8fafc;
}
.supp-card.tone-shipping {
  border-color: #fbbf24;
  background: #fffbeb;
}
.supp-card.arrived,
.supp-card.picked {
  border-color: #34d399;
  background: #ecfdf5;
}
.arrived-hint,
.picked-hint {
  color: #047857;
  font-weight: 600;
  font-size: 12px;
}
.supp-main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}
.parts-table {
  flex: 1;
  width: 100%;
}
.parts-table :deep(.el-table__body-wrapper) {
  max-height: 220px;
  overflow: auto !important;
}
.part-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 12px;
  color: #334155;
  line-height: 1.3;
}
.part-cell small {
  color: #94a3b8;
}
.sub-hint {
  color: #b45309 !important;
}
.parts-table :deep(.miss .el-input__wrapper) {
  box-shadow: 0 0 0 1px #f97316 inset;
}
.work-foot {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 12px;
  border-top: 1px solid #e2e8f0;
  background: #fff;
}
.actions {
  display: flex;
  gap: 8px;
  margin-left: auto;
}
.tip {
  margin: 0;
  color: #166534;
  font-size: 12px;
}
.empty-hint {
  margin: auto;
  padding: 24px;
  color: #94a3b8;
  font-size: 13px;
  text-align: center;
}
.defect-pairs {
  color: #b45309;
  font-weight: 600;
}
.muted {
  color: #94a3b8;
  font-size: 12px;
}
.smt-hint {
  display: block;
  margin-top: 2px;
}
@media (max-width: 1100px) {
  .repair-desk {
    height: auto;
    min-height: 0;
  }
  .repair-grid {
    grid-template-columns: 1fr;
  }
  .list-panel {
    min-height: 280px;
  }
  .work-panel {
    min-height: 480px;
  }
}
</style>
