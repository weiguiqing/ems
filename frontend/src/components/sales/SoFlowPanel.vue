<template>
  <div v-loading="loading" class="so-flow" :class="{ 'is-biz-inline': bizInline }">
    <div class="flow-head">
      <div class="hint">
        <template v-if="bizInline">
          本单确认：录单提交 → 财务确认 → 工程核对BOM → 核对生产工艺。样式同订单进度火车头，内容是确认链。
        </template>
        <template v-else>
          主链（不走MRP，对齐 456）：商务录单提交 → 财务审核 → 工程核对BOM → 工程核对生产工艺 → 齐套锁帐 → 生产指挥台下达 → 调拨发料 → 工序过站 → 成品入库 → 出库 → 发货 → 对账。
        </template>
      </div>
      <div class="flow-actions">
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <div v-if="chain?.has_synced_mo && !bizInline" class="sync-tip">本单已有加工单，可直接调拨发料 / 工序过站。</div>

    <!-- 业务明细：横向确认火车头（视觉对齐订单进度过站条） -->
    <template v-if="bizInline && chain">
      <p class="hub-hint">
        本单确认：已过 / 当前待确认 / 未到。点节点看说明，当前步在下方点确认（不跳财务/工程页）。
      </p>
      <div v-if="bizCars.length" class="flow-strip">
        <div v-for="(car, i) in bizCars" :key="car.key" class="flow-unit">
          <div
            v-if="i > 0"
            class="flow-link"
            :class="[car.waitBefore ? `is-${car.waitBefore.state}` : '', { 'has-wait': !!car.waitBefore }]"
          >
            <span
              v-if="car.waitBefore"
              class="flow-wait"
              :class="`is-${car.waitBefore.state}`"
              role="button"
              tabindex="0"
              @click.stop="selectBizKey(car.key)"
              @keydown.enter.prevent="selectBizKey(car.key)"
            >
              {{ car.waitBefore.label }}
              <em v-if="car.waitBefore.state === 'current'">当前</em>
            </span>
            <span class="flow-rail" aria-hidden="true">
              <i class="flow-rail-line" />
              <i class="flow-rail-head" />
            </span>
          </div>
          <button
            type="button"
            class="flow-node"
            :class="[`is-${car.state}`, { 'is-focus': focusBizKey === car.key }]"
            :title="car.title"
            @click="selectBizKey(car.key)"
          >
            <span class="flow-code">{{ car.code }}</span>
            <span class="flow-label">{{ car.label }}</span>
            <span v-if="car.state === 'current'" class="flow-tag">当前</span>
          </button>
        </div>
      </div>
      <el-empty v-else-if="!loading" description="暂无确认节点" :image-size="48" />

      <div v-if="focusStep" class="biz-focus">
        <div class="biz-focus-head">
          <span class="biz-focus-title">{{ focusStep.title }}</span>
          <el-tag size="small" :type="tagType(focusStep.status)">{{ statusLabel(focusStep.status) }}</el-tag>
          <div
            v-if="stepActions(focusStep.key).length"
            class="flow-step-btns"
          >
            <template v-for="(a, idx) in stepActions(focusStep.key)" :key="a.code + idx">
              <el-button
                v-if="isNavigateAction(a.code)"
                type="warning"
                size="small"
                @click="onNavigate(a)"
              >
                {{ actionLabel(a) }}
              </el-button>
              <el-button
                v-else
                type="primary"
                size="small"
                :loading="pushing === a.code"
                @click="onPush(a)"
              >
                {{ actionLabel(a) }}
              </el-button>
            </template>
          </div>
        </div>
        <div v-if="focusStep.hint" class="flow-step-hint">{{ focusStep.hint }}</div>

        <div v-if="focusStep.key === 'sales_order'" class="step-detail">
          <div class="detail-row detail-row-block">
            <span class="detail-label">备注</span>
            <div class="remark-edit">
              <el-input
                v-model="soRemarkDraft"
                type="textarea"
                :rows="2"
                maxlength="512"
                show-word-limit
                placeholder="可编辑订单备注"
              />
              <el-button
                type="primary"
                size="small"
                :loading="remarkSaving"
                :disabled="soRemarkDraft.trim() === soRemarkSaved.trim()"
                @click="saveSoRemark"
              >
                保存备注
              </el-button>
            </div>
          </div>
          <div class="detail-row">
            <span class="detail-label">提交人</span>
            <span>{{ soConfirmBy || '—' }}</span>
          </div>
          <div class="detail-row">
            <span class="detail-label">提交时间</span>
            <span>{{ formatAt(soConfirmAt) || '—' }}</span>
          </div>
        </div>

        <div v-if="focusStep.key === 'eng_process'" class="step-detail eng-inline">
          <div v-if="focusStep.status === 'pending' && !engEditable" class="detail-tip">
            请先完成财务审核与 BOM 核对，再勾选生产工艺。
          </div>
          <template v-else>
            <div v-if="engConfirmed" class="detail-row">
              <span class="detail-label">确认人</span>
              <span>{{ engConfirmBy || '—' }}</span>
            </div>
            <div v-if="engConfirmed" class="detail-row">
              <span class="detail-label">确认时间</span>
              <span>{{ formatAt(engConfirmAt) || '—' }}</span>
            </div>
            <div class="detail-tip">
              本处只展示工程「机型工艺流程图」；改工序请到工程模块。不写扫码卡控。
            </div>
            <div class="eng-inline-editor">
              <div v-if="!activeEditLine && engLines.length" class="eng-pick-row">
                <span class="detail-label">选择料号</span>
                <el-select
                  :model-value="pickedLineId || undefined"
                  placeholder="请选择要查看工序的料号"
                  filterable
                  style="width: 220px"
                  @update:model-value="onPickLineId"
                >
                  <el-option
                    v-for="ln in engLines"
                    :key="ln.id"
                    :label="ln.material_code || String(ln.id)"
                    :value="Number(ln.id)"
                  />
                </el-select>
              </div>
              <template v-if="activeEditLine">
                <div class="eng-line-meta">
                  <strong>{{ activeEditLine.material_code || '—' }}</strong>
                  <span class="muted">机型工艺 · 只读</span>
                </div>
                <div v-loading="modelFlowLoading" class="model-flow-panel">
                  <template v-if="modelFlowConfigured">
                    <div class="model-flow-route" :title="modelFlow?.route_display || ''">
                      {{ modelFlow?.route_display || '—' }}
                    </div>
                    <div class="model-flow-chips">
                      <template v-for="(it, i) in modelFlowStepItems" :key="`biz-mf:${it.code}`">
                        <span v-if="i" class="model-flow-arrow">→</span>
                        <el-tag size="small" effect="plain">{{ it.label }}</el-tag>
                      </template>
                    </div>
                  </template>
                  <div v-else class="detail-tip">
                    未配置机型工艺流程图
                    <el-button link type="primary" @click="goEditModelFlow">去工程配置</el-button>
                  </div>
                </div>
              </template>
            </div>
            <div v-if="engEditable && !engConfirmed" class="step-ops">
              <el-button
                type="primary"
                size="small"
                :loading="pushing === 'confirm_eng_process'"
                @click="onConfirmEng"
              >
                核对生产工艺
              </el-button>
              <span class="muted">确认节点完成；扫码仍按订单已存工序，与上方展示分离</span>
            </div>
          </template>
        </div>
      </div>
    </template>

    <div v-else-if="chain" class="flow-steps">
      <div v-for="(st, i) in displaySteps" :key="st.key" class="flow-step" :class="`is-${st.status}`">
        <div class="flow-step-index">{{ i + 1 }}</div>
        <div class="flow-step-body">
          <div class="flow-step-title">
            <span class="flow-step-name">{{ st.title }}</span>
            <el-tag size="small" :type="tagType(st.status)">{{ statusLabel(st.status) }}</el-tag>
            <div
              v-if="(st.key === 'mrp' && st.detail?.kitting) || stepActions(st.key).length"
              class="flow-step-btns"
            >
              <el-button
                v-if="st.key === 'mrp' && st.detail?.kitting"
                size="small"
                type="warning"
                @click="openKitDetail"
              >
                齐料明细
              </el-button>
              <template v-for="(a, idx) in stepActions(st.key)" :key="a.code + idx">
                <el-button
                  v-if="isNavigateAction(a.code)"
                  type="warning"
                  size="small"
                  @click="onNavigate(a)"
                >
                  {{ actionLabel(a) }}
                </el-button>
                <el-button
                  v-else
                  type="primary"
                  size="small"
                  :loading="pushing === a.code"
                  @click="onPush(a)"
                >
                  {{ actionLabel(a) }}
                </el-button>
              </template>
            </div>
          </div>
          <div v-if="st.hint" class="flow-step-hint">{{ st.hint }}</div>

          <div v-if="st.key === 'sales_order'" class="step-detail">
            <div class="detail-row detail-row-block">
              <span class="detail-label">备注</span>
              <div class="remark-edit">
                <el-input
                  v-model="soRemarkDraft"
                  type="textarea"
                  :rows="2"
                  maxlength="512"
                  show-word-limit
                  placeholder="可编辑订单备注"
                />
                <el-button
                  type="primary"
                  size="small"
                  :loading="remarkSaving"
                  :disabled="soRemarkDraft.trim() === soRemarkSaved.trim()"
                  @click="saveSoRemark"
                >
                  保存备注
                </el-button>
              </div>
            </div>
            <div class="detail-row">
              <span class="detail-label">提交人</span>
              <span>{{ soConfirmBy || '—' }}</span>
            </div>
            <div class="detail-row">
              <span class="detail-label">提交时间</span>
              <span>{{ formatAt(soConfirmAt) || '—' }}</span>
            </div>
          </div>

          <div v-if="st.key === 'eng_process'" class="step-detail eng-inline">
            <div v-if="st.status === 'pending' && !engEditable" class="detail-tip">
              请先完成财务审核与 BOM 核对，再勾选生产工艺。
            </div>
            <template v-else>
              <div v-if="engConfirmed" class="detail-row">
                <span class="detail-label">确认人</span>
                <span>{{ engConfirmBy || '—' }}</span>
              </div>
              <div v-if="engConfirmed" class="detail-row">
                <span class="detail-label">确认时间</span>
                <span>{{ formatAt(engConfirmAt) || '—' }}</span>
              </div>
              <div class="detail-tip">
                本处只展示工程「机型工艺流程图」；改工序请到工程模块。不写扫码卡控。
              </div>
              <div class="eng-inline-editor">
                <div v-if="!activeEditLine && engLines.length" class="eng-pick-row">
                  <span class="detail-label">选择料号</span>
                  <el-select
                    :model-value="pickedLineId || undefined"
                    placeholder="请选择要查看工序的料号"
                    filterable
                    style="width: 220px"
                    @update:model-value="onPickLineId"
                  >
                    <el-option
                      v-for="ln in engLines"
                      :key="ln.id"
                      :label="ln.material_code || String(ln.id)"
                      :value="Number(ln.id)"
                    />
                  </el-select>
                </div>
                <template v-if="activeEditLine">
                  <div class="eng-line-meta">
                    <strong>{{ activeEditLine.material_code || '—' }}</strong>
                    <span class="muted">机型工艺 · 只读</span>
                  </div>
                  <div v-loading="modelFlowLoading" class="model-flow-panel">
                    <template v-if="modelFlowConfigured">
                      <div class="model-flow-route" :title="modelFlow?.route_display || ''">
                        {{ modelFlow?.route_display || '—' }}
                      </div>
                      <div class="model-flow-chips">
                        <template v-for="(it, i) in modelFlowStepItems" :key="`flow-mf:${it.code}`">
                          <span v-if="i" class="model-flow-arrow">→</span>
                          <el-tag size="small" effect="plain">{{ it.label }}</el-tag>
                        </template>
                      </div>
                    </template>
                    <div v-else class="detail-tip">
                      未配置机型工艺流程图
                      <el-button link type="primary" @click="goEditModelFlow">去工程配置</el-button>
                    </div>
                  </div>
                </template>
              </div>
              <div v-if="engEditable && !engConfirmed" class="step-ops">
                <el-button
                  type="primary"
                  size="small"
                  :loading="pushing === 'confirm_eng_process'"
                  @click="onConfirmEng"
                >
                  核对生产工艺
                </el-button>
                <span class="muted">确认节点完成；扫码仍按订单已存工序，与上方展示分离</span>
              </div>
            </template>
          </div>

          <div v-if="st.docs?.length" class="flow-docs">
            <el-tag
              v-for="d in st.docs"
              :key="d.kind + d.id"
              size="small"
              class="flow-doc"
              @click="goDoc(d)"
            >
              {{ d.no }} · {{ d.status }}
            </el-tag>
          </div>
          <div
            v-if="st.status === 'active' && !isInPanelStep(st.key) && !stepActions(st.key).length"
            class="step-ops"
          >
            <el-button v-if="stepNav(st.key)" type="warning" size="small" link @click="goStep(st.key)">
              去处理
            </el-button>
          </div>
          <div
            v-else-if="!st.docs?.length && !isInPanelStep(st.key)"
            class="flow-step-hint"
          >
            暂无单据
          </div>
        </div>
      </div>
    </div>
    <el-empty v-else description="加载流程中…" :image-size="48" />

    <el-dialog
      v-model="kitOpen"
      :title="kitTitle"
      width="920px"
      destroy-on-close
      class="kit-dialog"
    >
      <div v-loading="kitLoading">
        <div class="kit-dialog-head">
          <el-tag size="small" :type="kitDetail?.ready ? 'success' : 'danger'">
            {{ kitDetail?.status_label || '—' }}
          </el-tag>
          <span>{{ kitDetail?.message || '' }}</span>
          <el-radio-group v-model="kitFilter" size="small">
            <el-radio-button value="all">全部</el-radio-button>
            <el-radio-button value="short">只看缺料</el-radio-button>
          </el-radio-group>
          <el-button size="small" type="primary" :disabled="!kitRows.length" @click="exportKit">
            导出
          </el-button>
        </div>
        <el-table :data="kitRows" border stripe height="420" size="small">
          <el-table-column prop="material_code" label="料号" min-width="120" />
          <el-table-column prop="material_name" label="品名" min-width="120" show-overflow-tooltip />
          <el-table-column prop="spec" label="规格" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.spec || '—' }}</template>
          </el-table-column>
          <el-table-column label="需" width="90" align="right">
            <template #default="{ row }">{{ fmtQty(row.required_qty) }}</template>
          </el-table-column>
          <el-table-column label="有" width="90" align="right">
            <template #default="{ row }">{{ fmtQty(row.available_qty) }}</template>
          </el-table-column>
          <el-table-column label="所在仓" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.stock_location_label || '—' }}</template>
          </el-table-column>
          <el-table-column label="缺" width="90" align="right">
            <template #default="{ row }">{{ fmtQty(row.shortage_qty) }}</template>
          </el-table-column>
          <el-table-column prop="unit" label="单位" width="64" />
          <el-table-column prop="supply_label" label="来源" width="80" />
          <el-table-column prop="line_status_label" label="状态" width="72" />
        </el-table>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  fetchFlowChain,
  fetchSoKitting,
  flowSeedQ,
  pushFlowStep,
  salesOrdersBindPath,
  updateSalesOrderRemark,
  type EngLineProcessSummary,
  type FlowAction,
  type FlowChain,
  type FlowKitting,
} from '@/api/sales'
import {
  fetchProcessFlowCatalog,
  lookupProcessFlow,
  type ProcessFlow,
  type ProcessFlowMajor,
} from '@/api/processFlows'
import { emitEmsDataChanged } from '@/composables/useEmsDataSync'
import { downloadExcel } from '@/utils/exportExcel'

const props = withDefaults(
  defineProps<{
    soId: number
    /** 业务订单明细内嵌：财务/工程确认就地执行，不跳财务/工程页 */
    bizInline?: boolean
    /** 订单进度点中的销售明细行：右侧聚焦这一料号机型图 */
    focusLineId?: number
    /** 行 id 对不上时用料号兜底匹配唯一一行 */
    focusMaterialCode?: string
    /** 点料号进入时切到工程工序节点（不弹窗） */
    focusEngProcess?: boolean
  }>(),
  { bizInline: false, focusLineId: 0, focusMaterialCode: '', focusEngProcess: false },
)
const emit = defineEmits<{
  (e: 'updated'): void
  (e: 'need-bom'): void
  (e: 'need-eng-confirm'): void
}>()
const router = useRouter()

const loading = ref(false)
const pushing = ref('')
const chain = ref<FlowChain | null>(null)
const draftSteps = reactive<Record<string, boolean>>({})
const kitOpen = ref(false)
const kitLoading = ref(false)
const kitDetail = ref<FlowKitting | null>(null)
const kitFilter = ref<'all' | 'short'>('all')

const kitTitle = computed(() => {
  const no = kitDetail.value?.so_no || chain.value?.so_no || ''
  return no ? `齐料明细 · ${no}` : '齐料明细'
})
const kitRows = computed(() => {
  const all = kitDetail.value?.lines?.length
    ? kitDetail.value.lines
    : kitDetail.value?.shortages || []
  if (kitFilter.value === 'short') return all.filter((r) => Number(r.shortage_qty) > 0)
  return all
})

const displaySteps = computed(() => (chain.value?.steps || []).filter((s) => s.key !== 'presales'))

/** 业务确认链节点（样式对齐订单进度过站条，内容是确认而非工位） */
const BIZ_STEP_KEYS = ['sales_order', 'finance_approve', 'bind_bom', 'eng_process'] as const
const BIZ_NODE_META: Record<string, { code: string; label: string; wait: string }> = {
  sales_order: { code: '录单', label: '商务提交', wait: '' },
  finance_approve: { code: '财务', label: '财务确认', wait: '待财务' },
  bind_bom: { code: 'BOM', label: '工程核对BOM', wait: '待BOM' },
  eng_process: { code: '工艺', label: '核对生产工艺', wait: '待工艺' },
}

type BizCar = {
  key: string
  code: string
  label: string
  title: string
  state: 'done' | 'current' | 'wait'
  waitBefore?: { label: string; state: 'done' | 'current' | 'wait' }
}

function stepToCarState(status: string): 'done' | 'current' | 'wait' {
  if (status === 'done' || status === 'skipped') return 'done'
  if (status === 'active') return 'current'
  return 'wait'
}

const bizSteps = computed(() =>
  displaySteps.value.filter((s) => (BIZ_STEP_KEYS as readonly string[]).includes(s.key)),
)

const bizCars = computed((): BizCar[] => {
  const steps = bizSteps.value
  if (!steps.length) return []
  const cars: BizCar[] = []
  for (let i = 0; i < steps.length; i++) {
    const st = steps[i]
    const meta = BIZ_NODE_META[st.key] || { code: st.key, label: st.title, wait: st.title }
    const state = stepToCarState(st.status)
    let waitBefore: BizCar['waitBefore']
    if (i > 0) {
      const waitState =
        st.status === 'active' ? 'current' : st.status === 'done' || st.status === 'skipped' ? 'done' : 'wait'
      waitBefore = { label: meta.wait || `待${meta.code}`, state: waitState }
    }
    cars.push({
      key: st.key,
      code: meta.code,
      label: meta.label,
      title: st.title,
      state,
      waitBefore,
    })
  }
  return cars
})

const focusBizKey = ref('')
const focusBizTouched = ref(false)
const focusStep = computed(() => bizSteps.value.find((s) => s.key === focusBizKey.value) || null)
const soRemarkDraft = ref('')
const soRemarkSaved = ref('')
const remarkSaving = ref(false)

function selectBizKey(key: string) {
  focusBizKey.value = key
  focusBizTouched.value = true
}

function syncFocusBizKey() {
  if (!props.bizInline) return
  const steps = bizSteps.value
  if (!steps.length) {
    focusBizKey.value = ''
    return
  }
  // 用户点过节点后，链刷新不抢焦点（方便在「录单」改备注）
  if (focusBizTouched.value && focusBizKey.value && steps.some((s) => s.key === focusBizKey.value)) {
    return
  }
  const active = steps.find((s) => s.status === 'active')
  if (active) {
    focusBizKey.value = active.key
    return
  }
  if (focusBizKey.value && steps.some((s) => s.key === focusBizKey.value)) return
  focusBizKey.value = steps[steps.length - 1]?.key || steps[0].key
}

watch(bizSteps, () => syncFocusBizKey(), { immediate: true })

function syncSoRemarkFromChain() {
  const remark =
    (chain.value?.so_confirm?.remark || '').trim() ||
    (chain.value?.steps || []).find((s) => s.key === 'sales_order')?.detail?.remark ||
    ''
  const text = String(remark || '')
  soRemarkDraft.value = text
  soRemarkSaved.value = text
}

async function saveSoRemark() {
  if (!props.soId) return
  remarkSaving.value = true
  try {
    const d = await updateSalesOrderRemark(props.soId, soRemarkDraft.value)
    const next = (d.remark || '').trim()
    soRemarkDraft.value = next
    soRemarkSaved.value = next
    if (chain.value?.so_confirm) {
      chain.value.so_confirm.remark = next
    }
    ElMessage.success('备注已保存')
    emit('updated')
    emitEmsDataChanged({ scope: 'sales-flow', soId: props.soId, source: 'remark' })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '备注保存失败')
  } finally {
    remarkSaving.value = false
  }
}

/** 与本厂工艺路线一致（工艺表顺序） */
const ENG_FLOW_ORDER = [
  'smt_load',
  'spi',
  'smt_bind',
  'smt',
  'prep',
  'dip_load',
  'plugin',
  'plugin_bind',
  'pre_oven',
  'post_oven',
  'ict',
  'post_solder',
  'post_solder_bind',
  'burn',
  'ate',
  'coating_load',
  'coating_pre',
  'coating_post',
  'coating',
  'qa',
  'packing',
  'pallet_pack',
  'assy',
  'assy_fct',
  'assy_aging',
  'assy_pack',
  'assy_pallet',
] as const
const engDefs = computed(() => chain.value?.eng_process?.defs || [])
const engFlowItems = computed(() => {
  const rank = new Map(ENG_FLOW_ORDER.map((k, i) => [k, i]))
  return [...engDefs.value].sort((a, b) => {
    const ra = rank.has(a.key) ? (rank.get(a.key) as number) : 999
    const rb = rank.has(b.key) ? (rank.get(b.key) as number) : 999
    if (ra !== rb) return ra - rb
    return String(a.key).localeCompare(String(b.key))
  })
})
const engMultiLine = computed(() => Boolean(chain.value?.eng_process?.multi_line))
const engLines = computed(() => chain.value?.eng_process?.lines || [])
const engConfirmed = computed(() => Boolean(chain.value?.eng_process?.confirmed))

const focusDisplayCode = computed(() => String(props.focusMaterialCode || '').trim())
const hasFocusLine = computed(() => {
  const lid = Number(props.focusLineId || 0)
  return lid > 0 || !!focusDisplayCode.value
})
/** 点料号进入时只解析出这一行，绝不列出整单 */
const focusLine = computed(() => {
  const lid = Number(props.focusLineId || 0)
  const code = focusDisplayCode.value.toUpperCase()
  if (lid > 0) {
    const byId = engLines.value.find((x) => Number(x.id) === lid)
    if (byId) return byId
  }
  if (code) {
    const hits = engLines.value.filter(
      (x) => String(x.material_code || '').trim().toUpperCase() === code,
    )
    if (hits.length === 1) return hits[0]
  }
  return null
})

const pickedLineId = ref(0)
const modelFlow = ref<ProcessFlow | null>(null)
const modelFlowLoading = ref(false)
const modelFlowSeq = ref(0)
const flowCatalog = ref<ProcessFlowMajor[]>([])
const modelFlowConfigured = computed(() => Number(modelFlow.value?.id || 0) > 0)
const flowLabelMap = computed(() => {
  const m = new Map<string, string>()
  for (const g of flowCatalog.value) {
    for (const s of g.steps || []) m.set(String(s.code || ''), String(s.label || s.code || ''))
  }
  return m
})
const modelFlowStepItems = computed(() =>
  (modelFlow.value?.steps || []).map((code) => ({
    code,
    label: flowLabelMap.value.get(code) || code,
  })),
)

async function ensureFlowCatalog() {
  if (flowCatalog.value.length) return
  try {
    flowCatalog.value = await fetchProcessFlowCatalog()
  } catch {
    flowCatalog.value = []
  }
}

async function loadModelFlowForLine(ln: EngLineProcessSummary | null | undefined) {
  const seq = ++modelFlowSeq.value
  modelFlow.value = null
  const mc = String(ln?.material_code || '').trim()
  const ic = String(chain.value?.customer_code || '').trim()
  if (!mc || !ic) {
    modelFlowLoading.value = false
    return
  }
  modelFlowLoading.value = true
  try {
    await ensureFlowCatalog()
    const flow = await lookupProcessFlow(ic, mc)
    if (seq !== modelFlowSeq.value) return
    // id=0 表示未配置，按未配置展示
    modelFlow.value = Number(flow?.id || 0) > 0 ? flow : null
  } catch {
    if (seq !== modelFlowSeq.value) return
    modelFlow.value = null
  } finally {
    if (seq === modelFlowSeq.value) modelFlowLoading.value = false
  }
}

async function goEditModelFlow() {
  const ic = String(chain.value?.customer_code || '').trim()
  const mc = String(
    activeEditLine.value?.material_code || props.focusMaterialCode || '',
  ).trim()
  if (!router.hasRoute('engineering-process-flows')) {
    ElMessage.error('页面版本过旧，请按 Ctrl+F5 强制刷新后再试')
    return
  }
  const query: Record<string, string> = {}
  if (ic) query.internal_code = ic
  if (mc) query.model_code = mc
  try {
    await router.push({ name: 'engineering-process-flows', query })
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e || '')
    if (/No match found/i.test(msg)) {
      ElMessage.error('页面版本过旧，请按 Ctrl+F5 强制刷新后再试')
      return
    }
    ElMessage.error('无法打开机型工艺流程图，请从左侧菜单进入或强制刷新')
  }
}

const activeEditLine = computed(() => {
  if (focusLine.value) return focusLine.value
  const pid = Number(pickedLineId.value || 0)
  if (pid > 0) return engLines.value.find((x) => Number(x.id) === pid) || null
  return null
})

function selectLineForModelFlow(ln: EngLineProcessSummary) {
  const id = Number(ln.id || 0)
  if (!(id > 0)) return false
  pickedLineId.value = id
  void loadModelFlowForLine(ln)
  return true
}

function onPickLineId(raw: number | string) {
  const id = Number(raw || 0)
  const ln = engLines.value.find((x) => Number(x.id) === id)
  if (!ln) return
  selectLineForModelFlow(ln)
}

let focusLineOpenedFor: string | number = 0
let inlineSeededFor: string | number = 0

function syncInlineEditorFromFocus() {
  const ln = focusLine.value || activeEditLine.value
  if (!ln) return
  const mark = Number(ln.id) || String(ln.material_code || '').trim()
  if (inlineSeededFor === mark && pickedLineId.value === Number(ln.id)) return
  inlineSeededFor = mark
  selectLineForModelFlow(ln)
}

/** 点料号进入：切到工程工序节点，右侧只读展示该料号机型图（不弹窗） */
function focusEngProcessFromLine() {
  syncInlineEditorFromFocus()
  if (!props.focusEngProcess) return
  if (!hasFocusLine.value) return
  const ln = focusLine.value
  if (!ln) return
  focusBizTouched.value = true
  focusBizKey.value = 'eng_process'
  focusLineOpenedFor = Number(ln.id) || String(ln.material_code || '').trim()
}
const engStep = computed(() => (chain.value?.steps || []).find((s) => s.key === 'eng_process'))
const needEngConfirm = computed(() =>
  (chain.value?.next_actions || []).some((a) => a.code === 'confirm_eng_process'),
)
const engEditable = computed(() => {
  // 后端标记可改；或订单已确认且非关闭时，允许随时更改工序
  if (chain.value?.eng_process?.editable === true) return true
  const st = (chain.value?.status || '').trim()
  if (['draft', 'void', 'closed'].includes(st)) return false
  const stepSt = engStep.value?.status
  return stepSt === 'active' || stepSt === 'done' || stepSt === 'skipped' || needEngConfirm.value
})
const engConfirmBy = computed(() => (chain.value?.eng_process?.confirmed_by || '').trim())
const engConfirmAt = computed(() => chain.value?.eng_process?.confirmed_at || '')

const soConfirmBy = computed(() => {
  const d = chain.value?.so_confirm
  const step = (chain.value?.steps || []).find((s) => s.key === 'sales_order')
  return (
    d?.finance_submitted_by ||
    d?.confirmed_by ||
    step?.detail?.finance_submitted_by ||
    step?.detail?.confirmed_by ||
    d?.created_by ||
    ''
  ).trim()
})
const soConfirmAt = computed(() => {
  const d = chain.value?.so_confirm
  const step = (chain.value?.steps || []).find((s) => s.key === 'sales_order')
  return (
    d?.finance_submitted_at ||
    d?.confirmed_at ||
    step?.detail?.finance_submitted_at ||
    step?.detail?.confirmed_at ||
    ''
  )
})

const ACTION_STEP_HOMES: Record<string, string[]> = {
  submit_finance: ['sales_order'],
  finance_approve: ['finance_approve'],
  confirm_so: ['eng_process', 'sales_order'],
  confirm_eng_process: ['eng_process'],
  hint_material_inbound: ['material_inbound'],
  hint_pre_production: ['pre_production'],
  hint_mc_kitting: ['mc_kitting'],
  mo_from_so: ['production_order'],
  push_production: ['production_order'],
  push_execute: ['production_order'],
  hint_mo_pick: ['material_issue'],
  hint_mo_fg: ['fg_receipt'],
  hint_bind_bom: ['bind_bom', 'sales_order'],
  hint_station: ['process_station'],
  hint_partial_ship: ['sales_issue'],
  issue_from_so: ['sales_issue'],
  post_issue: ['sales_issue'],
  hint_pack: ['sales_issue'],
  delivery_from_issue: ['delivery'],
  confirm_delivery: ['delivery'],
  hint_finance_recon: ['finance_ar'],
}

function homeStepForAction(code: string): string {
  const candidates = ACTION_STEP_HOMES[code] || []
  if (!candidates.length) return ''
  const steps = displaySteps.value
  const active = candidates.find((k) => steps.some((s) => s.key === k && s.status === 'active'))
  if (active) return active
  const exists = candidates.find((k) => steps.some((s) => s.key === k))
  return exists || candidates[0]
}

function stepActions(key: string): FlowAction[] {
  const acts = chain.value?.next_actions || []
  return acts.filter((a) => {
    if (a.code === 'confirm_eng_process') return false
    return homeStepForAction(a.code) === key
  })
}

async function openKitDetail() {
  if (!props.soId) return
  kitOpen.value = true
  kitLoading.value = true
  kitFilter.value = 'all'
  try {
    kitDetail.value = await fetchSoKitting(props.soId)
  } catch (e) {
    kitDetail.value = null
    ElMessage.error(e instanceof Error ? e.message : '加载齐料明细失败')
  } finally {
    kitLoading.value = false
  }
}

function exportKit() {
  const rows = kitRows.value
  if (!rows.length) {
    ElMessage.warning('没有可导出的明细')
    return
  }
  const no = kitDetail.value?.so_no || chain.value?.so_no || String(props.soId)
  downloadExcel(
    `齐料明细_${no}`,
    ['料号', '品名', '规格', '需', '有', '所在仓', '缺', '单位', '来源', '状态'],
    rows.map((r) => [
      r.material_code,
      r.material_name || '',
      r.spec || '',
      Number(r.required_qty) || 0,
      Number(r.available_qty) || 0,
      (r as { stock_location_label?: string }).stock_location_label || '',
      Number(r.shortage_qty) || 0,
      r.unit || '',
      r.supply_label || '',
      r.line_status_label || (Number(r.shortage_qty) > 0 ? '缺料' : '齐料'),
    ]),
    '齐料明细',
  )
}

function fmtQty(n?: number) {
  const x = Number(n)
  if (!Number.isFinite(x)) return '0'
  return String(Number(x.toFixed(4)))
}

function formatAt(raw?: string) {
  if (!raw) return ''
  const s = String(raw).replace('T', ' ').replace('Z', '')
  return s.length >= 19 ? s.slice(0, 19) : s
}

function syncDraftFromChain() {
  const steps = chain.value?.eng_process?.steps || {}
  Object.keys(draftSteps).forEach((k) => delete draftSteps[k])
  for (const [k, v] of Object.entries(steps)) {
    draftSteps[k] = Boolean(v)
  }
  // 面别：以链上 smt_faces 为准；空数组 = 不选手动面（两面都灰）；旧单无字段才默认双面
  if (draftSteps.smt && draftSteps.smt_face_t == null && draftSteps.smt_face_b == null) {
    const faces = (chain.value?.eng_process as { smt_faces?: string[] } | undefined)?.smt_faces
    if (Array.isArray(faces)) {
      draftSteps.smt_face_t = faces.includes('T')
      draftSteps.smt_face_b = faces.includes('B')
    } else {
      draftSteps.smt_face_t = true
      draftSteps.smt_face_b = true
    }
  }
}

function boolStep(key: string) {
  return Boolean(draftSteps[key])
}

function setBoolStep(key: string, v: boolean) {
  draftSteps[key] = Boolean(v)
  if (key !== 'smt') return
  // 勾 SMT 不再自动勾 T/B（机台计数，正规码后焊才贴）；取消 SMT 则清空面别
  if (!v) {
    draftSteps.smt_face_t = false
    draftSteps.smt_face_b = false
  }
}

function toggleEngChip(key: string) {
  if (!engEditable.value) return
  setBoolStep(key, !boolStep(key))
}

function setSmtFace(face: 'T' | 'B', v: boolean) {
  if (!engEditable.value) return
  const key = face === 'B' ? 'smt_face_b' : 'smt_face_t'
  // 显式写 true/false；面别仅手工补扫提示，可不选
  draftSteps[key] = Boolean(v)
  if (v) draftSteps.smt = true
}

function isNavigateAction(code: string) {
  // 业务明细内：财务/提交就地 push；工程核对打开本页核对弹窗（不跳工程模块）
  if (props.bizInline && (code === 'finance_approve' || code === 'submit_finance')) {
    return false
  }
  if (props.bizInline && (code === 'confirm_so' || code === 'hint_bind_bom' || code === 'confirm_eng_process')) {
    // confirm_eng_process 已有面板内勾选；其余进核对弹窗
    if (code === 'confirm_eng_process') return false
    return true
  }
  return [
    'confirm_so',
    'hint_bind_bom',
    'hint_mo_pick',
    'hint_mo_fg',
    'hint_finance_recon',
    'hint_station',
    'hint_partial_ship',
    'hint_material_inbound',
    'hint_pre_production',
    'hint_mc_kitting',
    'hint_pack',
    'hint_purchase_confirm',
    'hint_purchase_arrival',
    'hint_purchase_inspect',
    'hint_purchase_post',
    'hint_outsource_confirm',
    'hint_outsource_ship',
    'hint_outsource_inspect',
    'hint_outsource_post',
  ].includes(code)
}

function actionLabel(a: FlowAction) {
  if (!props.bizInline) return a.label
  if (a.code === 'finance_approve') return '财务确认'
  if (a.code === 'confirm_so' || a.code === 'hint_bind_bom') return '订单核对'
  if (a.code === 'submit_finance') return '提交财务审核'
  return a.label
}

function onNavigate(a: FlowAction) {
  if (props.bizInline && (a.code === 'confirm_so' || a.code === 'hint_bind_bom')) {
    emit('need-eng-confirm')
    return
  }
  if (a.code === 'hint_bind_bom') {
    if (props.bizInline) {
      emit('need-bom')
      return
    }
    const nav = (a.navigate || '').trim()
    if (nav) {
      pushWithSo(nav.split('?')[0], nav.includes('?') ? nav.split('?')[1].split('&') : [])
      return
    }
    if (props.soId) {
      const path = salesOrdersBindPath(props.soId, chain.value?.order_category)
      const [p, qs = ''] = path.split('?')
      pushWithSo(p, qs ? qs.split('&').filter(Boolean) : [])
      return
    }
    emit('need-bom')
    return
  }
  let path = (a as FlowAction & { navigate?: string }).navigate || ''
  if (!path) {
    // navigate 缺失时按 code 落到步骤兜底（与「去处理」一致）
    const codeKey: Record<string, string> = {
      hint_material_inbound: 'material_inbound',
      hint_pre_production: 'pre_production',
      hint_mc_kitting: 'mc_kitting',
      hint_station: 'process_station',
      hint_mo_pick: 'material_issue',
      hint_mo_fg: 'fg_receipt',
      hint_pack: 'sales_issue',
      hint_partial_ship: 'sales_issue',
      hint_finance_recon: 'finance_ar',
      issue_from_so: 'sales_issue',
      post_issue: 'sales_issue',
      delivery_from_issue: 'delivery',
      confirm_delivery: 'delivery',
    }
    path = stepNav(codeKey[a.code] || '') || ''
  }
  if (!path) return
  if (a.code === 'hint_pack' && path.includes('/shipping/issues') && !path.includes('pack=')) {
    path += (path.includes('?') ? '&' : '?') + 'pack=1'
  }
  const [p, qs = ''] = path.split('?')
  pushWithSo(p, qs ? qs.split('&').filter(Boolean) : [])
}

function tagType(s: string) {
  if (s === 'done') return 'success'
  if (s === 'active') return 'warning'
  if (s === 'skipped') return 'info'
  return ''
}

function statusLabel(s: string) {
  return ({ pending: '未开始', active: '进行中', done: '已完成', skipped: '可跳过' } as Record<string, string>)[s] || s
}

async function load() {
  if (!props.soId) {
    chain.value = null
    return
  }
  loading.value = true
  try {
    chain.value = await fetchFlowChain(props.soId)
    syncDraftFromChain()
    syncSoRemarkFromChain()
    // 下一帧再开：等 defs/lines 就绪；只开 focus 那一行的工程工序（机型图只读）
    await Promise.resolve()
    focusEngProcessFromLine()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载流程失败')
  } finally {
    loading.value = false
  }
}

async function applyPushResult(res: {
  message?: string
  chain: FlowChain
  kitting?: FlowKitting
  doc?: { kind: string; id: number; no: string }
  docs?: Array<{ kind: string; id: number; no: string }>
}, code: string) {
  // 先用返回值立刻画一帧，再强制重拉，避免偶发旧链
  chain.value = res.chain
  syncDraftFromChain()
  syncSoRemarkFromChain()
  emit('updated')
  emitEmsDataChanged({ scope: 'sales-flow', soId: props.soId, source: code })
  try {
    chain.value = await fetchFlowChain(props.soId)
    syncDraftFromChain()
    syncSoRemarkFromChain()
  } catch {
    /* 保留 push 返回的 chain */
  }
  // 业务明细内：确认完成后留在本火车头，不强制跳其它模块
  if (
    props.bizInline &&
    (code === 'submit_finance' || code === 'finance_approve' || code === 'confirm_so' || code === 'confirm_eng_process')
  ) {
    if (code === 'confirm_so') {
      try {
        await ElMessageBox.confirm(
          '工程已确认本单。请确认各料号扫码工序已在订单确认/工程设定中落库，再点「核对生产工艺」。',
          '下一步',
          { type: 'success', confirmButtonText: '知道了', showCancelButton: false },
        )
      } catch {
        /* */
      }
    }
    return
  }
  await offerPushHandoff(code, res.doc, res.docs, flowSeedQ(chain.value), {
    message: res.message,
    chain: chain.value,
    kitting: res.kitting,
  })
}

async function onConfirmEng() {
  if (!props.soId) return
  // 核对只确认各料号已保存工序；扫码按料号走，不再写整单并集
  const lines = engLines.value
  if (!lines.length) {
    ElMessage.warning('无销售明细行')
    return
  }
  const lineHasPlant = (ln: EngLineProcessSummary) => {
    const steps = ln.process_steps || {}
    return Object.entries(steps).some(
      ([k, v]) => v === true && !String(k).endsWith('_scan_mode'),
    )
  }
  const missing = lines.filter((ln) => !lineHasPlant(ln))
  if (missing.length) {
    ElMessage.warning(
      '以下料号尚未落库扫码工序（请在订单确认/工程工序设定中配置，本页仅展示机型图）：' +
        missing
          .map((ln) => ln.material_code || String(ln.id))
          .slice(0, 8)
          .join('、'),
    )
    return
  }
  const plants = new Set<string>()
  for (const ln of lines) {
    for (const [k, v] of Object.entries(ln.process_steps || {})) {
      const key = String(k).trim().toLowerCase()
      if (v === true && key && !key.endsWith('_scan_mode')) plants.add(key)
    }
  }
  if (!plants.size) {
    ElMessage.warning('请至少为一个料号勾选一道细工序')
    return
  }
  pushing.value = 'confirm_eng_process'
  try {
    // 后端核对仍需一份站码入参做确认态；真正扫码路线按各料号细站同步
    const process_steps: Record<string, boolean> = {}
    for (const d of engDefs.value) {
      process_steps[d.key] = plants.has(d.key)
    }
    process_steps.smt_face_t = false
    process_steps.smt_face_b = false
    const res = await pushFlowStep(props.soId, 'confirm_eng_process', { process_steps })
    ElMessage.success(res.message || '已按各料号细工序核对')
    await applyPushResult(res, 'confirm_eng_process')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '确认失败')
  } finally {
    pushing.value = ''
  }
}

async function onPush(a: FlowAction) {
  if (!props.soId || isNavigateAction(a.code)) return
  if (a.code === 'confirm_eng_process') {
    await onConfirmEng()
    return
  }
  pushing.value = a.code
  try {
    const body: Record<string, number | string> = {}
    if (a.plan_id) body.plan_id = a.plan_id
    if (a.issue_id) body.issue_id = a.issue_id
    if (a.delivery_id) body.delivery_id = a.delivery_id
    const res = await pushFlowStep(props.soId, a.code, body)
    ElMessage.success(res.message || '已执行')
    await applyPushResult(res, a.code)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '操作失败')
  } finally {
    pushing.value = ''
  }
}

function pushWithSo(path: string, parts: string[]) {
  const sid = props.soId
  const qs = [...parts, sid ? `so_id=${sid}` : ''].filter(Boolean).join('&')
  router.push(qs ? `${path}?${qs}` : path)
}

async function offerPushHandoff(
  code: string,
  doc?: { kind: string; id: number; no: string },
  docs?: Array<{ kind: string; id: number; no: string }>,
  soNo = '',
  opts: { message?: string; chain?: FlowChain | null; kitting?: FlowKitting } = {},
) {
  const first = doc || docs?.[0]
  try {
    if (code === 'push_purchase' && first?.id) {
      await ElMessageBox.confirm('采购单已下推。下一步：打开采购单。', '下一步', {
        type: 'success',
        confirmButtonText: '打开采购单',
        cancelButtonText: '稍后',
      })
      pushWithSo('/purchase/orders', [
        `id=${first.id}`,
        first.no ? `q=${encodeURIComponent(first.no)}` : '',
      ])
    } else if ((code === 'push_production' || code === 'push_execute') && first) {
      const mo = docs?.find((d) => d.kind === 'production_order') || (first.kind === 'production_order' ? first : null)
      const po = docs?.find((d) => d.kind === 'purchase_order') || (first.kind === 'purchase_order' ? first : null)
      const ww =
        docs?.find((d) => d.kind === 'outsource_order') || (first.kind === 'outsource_order' ? first : null)
      const label = code === 'push_execute' ? '三线已下推' : '生产单已下推'
      if (mo?.id) {
        const hasPo = Boolean(po?.id)
        const hasWw = Boolean(ww?.id)
        const cancelText = hasPo ? '去采购单' : hasWw ? '去委外单' : '稍后'
        const body =
          hasPo && hasWw
            ? `${label}（含采购/委外）。下一步：仓库发料；取消可先跟采购单。`
            : hasPo
              ? `${label}（含采购单）。下一步：仓库发料；也可稍后打开采购单跟到货。`
              : hasWw
                ? `${label}（含委外单）。下一步：仓库发料；也可先打开委外单。`
                : `${label}。下一步：仓库发料。`
        try {
          await ElMessageBox.confirm(body, '下一步', {
            type: 'success',
            confirmButtonText: '去发料',
            cancelButtonText: cancelText,
            distinguishCancelAndClose: true,
          })
          pushWithSo('/warehouse/material', [
            `mo_id=${mo.id}`,
            mo.no ? `q=${encodeURIComponent(mo.no)}` : '',
          ])
        } catch (e) {
          if (e === 'cancel') {
            if (hasPo && po?.id) {
              pushWithSo('/purchase/orders', [
                `id=${po.id}`,
                po.no ? `q=${encodeURIComponent(po.no)}` : '',
              ])
            } else if (hasWw && ww?.id) {
              pushWithSo('/outsource/orders', [
                `id=${ww.id}`,
                ww.no ? `q=${encodeURIComponent(ww.no)}` : '',
              ])
            }
          }
        }
      } else if (po?.id && ww?.id) {
        try {
          await ElMessageBox.confirm(
            `${label}（采购+委外）。下一步：打开采购单；取消可打开委外单。`,
            '下一步',
            {
              type: 'success',
              confirmButtonText: '去采购单',
              cancelButtonText: '去委外单',
              distinguishCancelAndClose: true,
            },
          )
          pushWithSo('/purchase/orders', [`id=${po.id}`, po.no ? `q=${encodeURIComponent(po.no)}` : ''])
        } catch (e) {
          if (e === 'cancel') {
            pushWithSo('/outsource/orders', [`id=${ww.id}`, ww.no ? `q=${encodeURIComponent(ww.no)}` : ''])
          }
        }
      } else if (first.id) {
        await ElMessageBox.confirm(`${label}。下一步：打开单据。`, '下一步', {
          type: 'success',
          confirmButtonText: '打开',
          cancelButtonText: '稍后',
        })
        if (first.kind === 'purchase_order') {
          pushWithSo('/purchase/orders', [`id=${first.id}`])
        } else if (first.kind === 'outsource_order') {
          pushWithSo('/outsource/orders', [
            `id=${first.id}`,
            first.no ? `q=${encodeURIComponent(first.no)}` : '',
          ])
        }
      }
    } else if (code === 'push_outsource' && first?.id) {
      await ElMessageBox.confirm('委外单已下推。下一步：打开委外单。', '下一步', {
        type: 'success',
        confirmButtonText: '打开委外单',
        cancelButtonText: '稍后',
      })
      pushWithSo('/outsource/orders', [
        `id=${first.id}`,
        first.no ? `q=${encodeURIComponent(first.no)}` : '',
      ])
    } else if (code === 'confirm_plans' && soNo) {
      const nextCodes = (opts.chain?.next_actions || []).map((a) => a.code)
      if (nextCodes.includes('hint_material_inbound')) {
        await ElMessageBox.confirm('计划已确认。下一步：物料入库汇合。', '下一步', {
          type: 'success',
          confirmButtonText: '去物料入库',
          cancelButtonText: '稍后',
        })
        pushWithSo('/warehouse/material-inbounds', [`q=${encodeURIComponent(soNo)}`])
      } else if (nextCodes.includes('hint_pre_production') || nextCodes.includes('hint_mc_kitting')) {
        await ElMessageBox.confirm('入库已汇合。下一步：物料齐套锁帐。', '下一步', {
          type: 'success',
          confirmButtonText: '去齐套锁帐',
          cancelButtonText: '稍后',
        })
        pushWithSo('/planning/mc-workbench', [
          props.soId ? `so_id=${props.soId}` : '',
          soNo ? `q=${encodeURIComponent(soNo)}` : '',
        ])
      } else if (nextCodes.includes('push_purchase')) {
        const act = (opts.chain?.next_actions || []).find((a) => a.code === 'push_purchase')
        const pid = Number(act?.plan_id || 0)
        await ElMessageBox.confirm('计划已确认。下一步：下推采购单。', '下一步', {
          type: 'success',
          confirmButtonText: '去采购单',
          cancelButtonText: '稍后',
        })
        pushWithSo('/purchase/orders', [
          pid > 0 ? `plan_id=${pid}` : '',
          'create=1',
          soNo ? `q=${encodeURIComponent(soNo)}` : '',
        ])
      } else if (nextCodes.includes('push_outsource')) {
        const act = (opts.chain?.next_actions || []).find((a) => a.code === 'push_outsource')
        const pid = Number(act?.plan_id || 0)
        await ElMessageBox.confirm('计划已确认。下一步：下推委外单。', '下一步', {
          type: 'success',
          confirmButtonText: '去委外单',
          cancelButtonText: '稍后',
        })
        pushWithSo('/outsource/orders', [
          pid > 0 ? `plan_id=${pid}` : '',
          'create=1',
          soNo ? `q=${encodeURIComponent(soNo)}` : '',
        ])
      } else if (nextCodes.includes('push_execute') || nextCodes.includes('push_production')) {
        try {
          await ElMessageBox.confirm('计划已确认。下一步：去生产指挥台挂线下达。', '下一步', {
            type: 'success',
            confirmButtonText: '去生产指挥台',
            cancelButtonText: '稍后',
            distinguishCancelAndClose: true,
          })
          pushWithSo('/planning/pmc-schedule', [
            props.soId ? `so_id=${props.soId}` : '',
            soNo ? `q=${encodeURIComponent(soNo)}` : '',
          ])
        } catch {
          /* 稍后：留在本页，上方已有下推按钮 */
        }
      } else {
        await ElMessageBox.confirm('计划已确认。下一步：可下推执行单，或先去生产指挥台。', '下一步', {
          type: 'success',
          confirmButtonText: '去生产指挥台',
          cancelButtonText: '稍后',
        })
        pushWithSo('/planning/pmc-schedule', [
          props.soId ? `so_id=${props.soId}` : '',
          soNo ? `q=${encodeURIComponent(soNo)}` : '',
        ])
      }
    } else if (code === 'confirm_so' && soNo) {
      await ElMessageBox.confirm(
        '销售订单已核对通过。请在本页继续：勾选生产工艺（与全链路工序产出一致）并点「核对工序」。',
        '下一步',
        {
          type: 'success',
          confirmButtonText: '知道了',
          showCancelButton: false,
        },
      )
      // 留在本流程面板，勾选态与按钮已由 applyPushResult 重拉
    } else if (code === 'confirm_eng_process' && soNo) {
      const nextCodes = (opts.chain?.next_actions || []).map((a) => a.code)
      if (nextCodes.includes('hint_mc_kitting')) {
        await ElMessageBox.confirm('生产工艺已确认。下一步：物料齐套锁帐，再进生产指挥台。', '下一步', {
          type: 'success',
          confirmButtonText: '去齐套锁帐',
          cancelButtonText: '稍后',
        })
        const act = (opts.chain?.next_actions || []).find((a) => a.code === 'hint_mc_kitting')
        if (act?.navigate) await router.push(act.navigate)
      } else if (nextCodes.includes('hint_production_plan')) {
        await ElMessageBox.confirm('生产工艺已确认。下一步：生产指挥台挂线下达。', '下一步', {
          type: 'success',
          confirmButtonText: '去生产指挥台',
          cancelButtonText: '稍后',
        })
        const act = (opts.chain?.next_actions || []).find((a) => a.code === 'hint_production_plan')
        if (act?.navigate) await router.push(act.navigate)
      } else if (nextCodes.includes('hint_pre_production')) {
        await ElMessageBox.confirm('生产工艺已确认。请继续本单流程。', '下一步', {
          type: 'success',
          confirmButtonText: '知道了',
          showCancelButton: false,
        })
      } else if (nextCodes.includes('mo_from_so')) {
        await ElMessageBox.confirm('齐套已就绪。可下推加工单。', '下一步', {
          type: 'success',
          confirmButtonText: '知道了',
          showCancelButton: false,
        })
      } else {
        await ElMessageBox.confirm('生产工艺已确认。可继续本单流程。', '下一步', {
          type: 'success',
          confirmButtonText: '知道了',
          showCancelButton: false,
        })
      }
    } else if (code === 'mo_from_so') {
      ElMessage.success(opts.message || '已下推加工单')
    } else if (code === 'issue_from_so' && first?.id) {
      await ElMessageBox.confirm('出库单已生成。下一步：过账出库。', '下一步', {
        type: 'success',
        confirmButtonText: '打开出库单',
        cancelButtonText: '稍后',
      })
      pushWithSo('/shipping/issues', [
        `id=${first.id}`,
        first.no ? `q=${encodeURIComponent(first.no)}` : '',
      ])
    } else if (code === 'post_issue' && first?.id) {
      await ElMessageBox.confirm('出库已过账。下一步：登记打包条码后再生成发货单。', '下一步', {
        type: 'success',
        confirmButtonText: '去打包',
        cancelButtonText: '稍后',
      })
      pushWithSo('/shipping/issues', [
        `id=${first.id}`,
        first.no ? `q=${encodeURIComponent(first.no)}` : '',
        'pack=1',
      ])
    } else if (code === 'delivery_from_issue' && first?.id) {
      await ElMessageBox.confirm('发货单已生成。下一步：确认发货。', '下一步', {
        type: 'success',
        confirmButtonText: '打开发货单',
        cancelButtonText: '稍后',
      })
      pushWithSo('/shipping/deliveries', [
        `id=${first.id}`,
        first.no ? `q=${encodeURIComponent(first.no)}` : '',
      ])
    } else if (code === 'confirm_delivery') {
      await ElMessageBox.confirm('发货已确认。下一步：财务对账关账。', '下一步', {
        type: 'success',
        confirmButtonText: '去对账',
        cancelButtonText: '稍后',
      })
      pushWithSo('/finance/so-recon', [
        props.soId ? `so_id=${props.soId}` : '',
        soNo ? `so_no=${encodeURIComponent(soNo)}` : '',
      ])
    }
  } catch {
    /* 稍后 */
  }
}

/** 无单据时的步骤入口（优先用 next_actions.navigate，落到岗位页面，不绕回流程列表） */
function isFlowLoopNav(nav: string) {
  const n = String(nav || '').split('#')[0]
  return /\/(sales\/)?flow(\?|$)/.test(n) || /^\/orders(\?|$)/.test(n)
}

/** 确认订单 / 工程工序：详情区已自带操作，不靠「去处理」 */
function isInPanelStep(key: string) {
  return ['sales_order', 'eng_process'].includes(key)
}

function planPagePath() {
  const seed = flowSeedQ(chain.value)
  const parts = [
    props.soId ? `so_id=${props.soId}` : '',
    seed ? `q=${encodeURIComponent(seed)}` : '',
  ].filter(Boolean)
  return `/planning/pmc-schedule${parts.length ? `?${parts.join('&')}` : ''}`
}

function stepNav(key: string): string {
  if (isInPanelStep(key)) return ''

  const act = (chain.value?.next_actions || []).find((a) => {
    const nav = a.navigate || ''
    if (isFlowLoopNav(nav) && a.code !== 'hint_bind_bom') return false
    if (key === 'process_station')
      return a.code === 'hint_station' || nav.includes('/production/stations') || nav.includes('/production/floor')
    if (key === 'fg_receipt') return a.code === 'hint_mo_fg' || nav.includes('fg-receipt')
    if (key === 'material_issue') return a.code === 'hint_mo_pick' || nav.includes('/warehouse/material')
    if (key === 'material_inbound') return a.code === 'hint_material_inbound'
    if (key === 'pre_production') return a.code === 'hint_pre_production'
    if (key === 'mc_kitting') return a.code === 'hint_mc_kitting'
    if (key === 'bind_bom') return a.code === 'hint_bind_bom' || nav.includes('highlight=')
    if (key === 'plan_empty') return a.code === 'confirm_plans' || a.code === 'mrp' || nav.includes('/planning/')
    if (key === 'purchase_plan')
      return (
        a.code === 'push_purchase' ||
        a.code === 'confirm_plans' ||
        a.code === 'push_execute' ||
        nav.includes('purchase-plan') ||
        nav.includes('/purchase/')
      )
    if (key === 'production_plan')
      return (
        a.code === 'push_production' ||
        a.code === 'push_execute' ||
        a.code === 'confirm_plans' ||
        nav.includes('production-plan')
      )
    if (key === 'outsource_plan')
      return a.code === 'push_outsource' || a.code === 'confirm_plans' || a.code === 'push_execute' || nav.includes('outsource')
    if (key === 'production_order')
      return a.code === 'push_production' || a.code === 'push_execute' || a.code === 'hint_mo_pick' || nav.includes('/production/')
    if (key === 'purchase_order')
      return a.code === 'push_purchase' || nav.includes('/purchase/')
    if (key === 'outsource_order')
      return a.code === 'push_outsource' || nav.includes('/outsource/')
    if (key === 'sales_issue')
      return a.code === 'hint_partial_ship' || a.code === 'hint_pack' || a.code === 'issue_from_so' || nav.includes('/shipping/issues')
    if (key === 'delivery')
      return (
        a.code === 'delivery_from_issue' ||
        a.code === 'confirm_delivery' ||
        nav.includes('/shipping/deliveries')
      )
    if (key === 'finance_ar') return a.code === 'hint_finance_recon'
    return false
  })

  if (act?.navigate && !isFlowLoopNav(act.navigate)) {
    if (act.code === 'hint_pack' && act.navigate.includes('/shipping/issues') && !act.navigate.includes('pack=')) {
      return act.navigate + (act.navigate.includes('?') ? '&' : '?') + 'pack=1'
    }
    if (act.code === 'delivery_from_issue') {
      const seed = flowSeedQ(chain.value)
      const parts = [
        props.soId ? `so_id=${props.soId}` : '',
        seed ? `q=${encodeURIComponent(seed)}` : '',
        'create=1',
      ].filter(Boolean)
      return `/shipping/deliveries?${parts.join('&')}`
    }
    if (act.code === 'confirm_plans' || act.code === 'push_execute') {
      return planPagePath()
    }
    return act.navigate
  }

  // 无 navigate 时：确认计划/下推类下一步，计划支线统一进排产计划
  const nextCodes = (chain.value?.next_actions || []).map((a) => a.code)
  if (
    ['purchase_plan', 'production_plan', 'outsource_plan', 'plan_empty', 'production_order'].includes(key) &&
    nextCodes.some((c) => ['confirm_plans', 'push_execute', 'push_production', 'push_purchase', 'push_outsource'].includes(c))
  ) {
    if (key === 'purchase_plan' && nextCodes.includes('push_purchase')) {
      const a = (chain.value?.next_actions || []).find((x) => x.code === 'push_purchase')
      if (a?.navigate && !isFlowLoopNav(a.navigate)) return a.navigate
    }
    if (key === 'outsource_plan' && nextCodes.includes('push_outsource')) {
      const a = (chain.value?.next_actions || []).find((x) => x.code === 'push_outsource')
      if (a?.navigate && !isFlowLoopNav(a.navigate)) return a.navigate
    }
    return planPagePath()
  }

  const seed = flowSeedQ(chain.value)
  const q = seed ? `q=${encodeURIComponent(seed)}` : ''
  const soQ = props.soId ? `so_id=${props.soId}` : ''
  const fallback: Record<string, string> = {
    bind_bom: props.soId
      ? salesOrdersBindPath(props.soId, chain.value?.order_category)
      : '/sales/orders/board',
    plan_empty: '/planning/pmc-schedule',
    purchase_plan: '/planning/purchase-plan',
    production_plan: '/planning/pmc-schedule',
    outsource_plan: '/planning/outsource-plan',
    production_order: '/production/orders',
    material_inbound: '/warehouse/material-inbounds',
    pre_production: '/planning/mc-workbench',
    mc_kitting: '/planning/mc-workbench',
    process_station: '/production/stations',
    material_issue: '/warehouse/material',
    fg_receipt: '/production/fg-receipt',
    sales_issue: '/shipping/issues',
    delivery: '/shipping/deliveries',
    finance_ar: '/finance/so-recon',
    purchase_order: '/purchase/orders',
    outsource_order: '/outsource/orders',
  }
  const base = fallback[key]
  if (!base) return ''
  const parts = [
    soQ,
    q,
    key === 'delivery' && props.soId ? 'create=1' : '',
    key === 'sales_issue' && props.soId ? 'create=1' : '',
    key === 'fg_receipt' && props.soId ? 'create=1' : '',
  ].filter(Boolean)
  return parts.length ? `${base}?${parts.join('&')}` : base
}

function goStep(key: string) {
  const path = stepNav(key)
  if (!path) return
  const [p, qs = ''] = path.split('?')
  pushWithSo(p, qs ? qs.split('&').filter(Boolean) : [])
}

function goDoc(d: { kind: string; id: number; no?: string }) {
  const map: Record<string, string> = {
    sales_order: '/sales/orders/board',
    purchase_plan: '/planning/purchase-plan',
    production_plan: '/planning/pmc-schedule',
    outsource_plan: '/planning/outsource-plan',
    purchase_order: '/purchase/orders',
    production_order: '/production/orders',
    outsource_order: '/outsource/orders',
    material_inbound: '/warehouse/material-inbounds',
    pre_production: '/planning/mc-workbench',
    mc_kitting: '/planning/mc-workbench',
    prod_material: '/warehouse/material',
    fg_receipt: '/production/fg-receipt',
    sales_issue: '/shipping/issues',
    delivery: '/shipping/deliveries',
    finance_recon: '/finance/so-recon',
    ar: '/finance/so-recon',
  }
  const path = map[d.kind]
  if (!path) return
  const soId = String(props.soId)
  const query: Record<string, string> = { so_id: soId }
  if (d.kind === 'production_order') {
    query.mo_id = String(d.id)
    if (d.no) query.q = d.no
  } else if (d.kind === 'sales_order') {
    query.highlight = String(d.id)
  } else if (d.kind === 'finance_recon' || d.kind === 'ar') {
    const soNo = chain.value?.so_no || ''
    if (soNo) query.so_no = soNo
  } else {
    query.id = String(d.id)
    if (d.no) query.q = d.no
  }
  router.push({ path, query })
}

watch(
  () => props.soId,
  () => {
    focusLineOpenedFor = 0
    inlineSeededFor = 0
    pickedLineId.value = 0
    void load()
  },
  { immediate: true },
)

watch(
  () => [props.focusLineId, props.focusMaterialCode, props.focusEngProcess] as const,
  () => {
    focusLineOpenedFor = 0
    inlineSeededFor = 0
    focusEngProcessFromLine()
  },
)

watch(
  () => [engLines.value.length, focusLine.value?.id, engFlowItems.value.length] as const,
  () => {
    syncInlineEditorFromFocus()
  },
)

watch(
  () =>
    [
      chain.value?.customer_code || '',
      activeEditLine.value?.id || 0,
      activeEditLine.value?.material_code || '',
    ] as const,
  () => {
    if (activeEditLine.value) void loadModelFlowForLine(activeEditLine.value)
  },
)

defineExpose({ load, chain })
</script>

<style scoped>
.so-flow {
  min-height: 120px;
}
.flow-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  align-items: flex-start;
  margin-bottom: 12px;
}
.hint {
  font-size: 12px;
  color: var(--erp-text-muted);
  max-width: 480px;
  line-height: 1.5;
}
.flow-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.muted {
  font-size: 12px;
  color: var(--erp-text-muted);
}
.sync-tip {
  font-size: 12px;
  color: #067a4a;
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  padding: 6px 10px;
  margin-bottom: 10px;
  border-radius: 2px;
}
.flow-steps {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.flow-step {
  display: flex;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--erp-border);
  border-radius: 2px;
  background: #fafafa;
}
.flow-step-index {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: #e2e8f0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 700;
  flex-shrink: 0;
}
.flow-step.is-active .flow-step-index {
  background: #f59e0b;
  color: #fff;
}
.flow-step.is-done .flow-step-index {
  background: #059669;
  color: #fff;
}
.flow-step.is-skipped .flow-step-index {
  background: #94a3b8;
  color: #fff;
}
.flow-step-title {
  font-size: 13px;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.flow-step-name {
  font-weight: 600;
}
.flow-step-btns {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.flow-step-hint {
  font-size: 12px;
  color: var(--erp-text-muted);
  margin-top: 2px;
}
.kit-dialog-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
  font-size: 13px;
}
.kit-dialog-head .el-radio-group {
  margin-left: auto;
}
.step-detail {
  margin-top: 8px;
  padding: 8px 10px;
  background: #fff;
  border: 1px solid #e5e7eb;
  border-radius: 2px;
}
.detail-row {
  display: flex;
  gap: 10px;
  font-size: 12px;
  line-height: 1.7;
}
.detail-row-block {
  align-items: flex-start;
}
.remark-edit {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: flex-start;
}
.remark-edit .el-textarea {
  width: 100%;
}
.detail-tip {
  font-size: 12px;
  color: #92400e;
  background: #fffbeb;
  border: 1px solid #fcd34d;
  padding: 6px 8px;
  border-radius: 2px;
  line-height: 1.5;
}
.eng-inline-editor {
  margin-top: 8px;
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  background: var(--el-fill-color-blank);
}
.eng-pick-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.eng-check-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin: 8px 0;
}
.eng-line-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 8px 0 10px;
}
.eng-line-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border: 1px solid #e5e7eb;
  border-radius: 2px;
  background: #fafafa;
}
.eng-line-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.eng-line-meta .muted {
  font-size: 12px;
  color: var(--erp-text-muted);
}
.model-flow-panel {
  min-height: 48px;
  margin-top: 6px;
}
.model-flow-route {
  font-size: 12px;
  color: var(--erp-text-muted);
  margin-bottom: 8px;
  word-break: break-all;
}
.model-flow-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}
.model-flow-arrow {
  color: var(--erp-text-muted);
  font-size: 12px;
}
.detail-label {
  width: 64px;
  flex-shrink: 0;
  color: var(--erp-text-muted);
}
.step-ops {
  margin-top: 8px;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.eng-inline .eng-steps {
  margin-top: 8px;
}
.eng-chip-flow {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.eng-chip {
  display: inline-flex;
  align-items: center;
  gap: 0;
  max-width: 100%;
  border: 1px solid #dcdfe6;
  border-radius: 999px;
  background: #f5f7fa;
  color: #909399;
  overflow: hidden;
  transition:
    background 0.15s ease,
    border-color 0.15s ease,
    color 0.15s ease,
    box-shadow 0.15s ease;
}
.eng-chip.is-on {
  background: #ecf5ff;
  border-color: #409eff;
  color: #1d4ed8;
  box-shadow: 0 0 0 1px rgba(64, 158, 255, 0.12);
}
.eng-chip.is-smt.is-on {
  padding-right: 4px;
}
.eng-chip.is-readonly {
  cursor: default;
}
.eng-chip-main,
.eng-face {
  appearance: none;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  line-height: 1;
  cursor: pointer;
}
.eng-chip-main {
  padding: 7px 12px;
  font-size: 13px;
  white-space: nowrap;
}
.eng-chip.is-on .eng-chip-main {
  font-weight: 600;
}
.eng-chip-main:disabled,
.eng-face:disabled {
  cursor: default;
}
.eng-chip-faces {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px;
  margin-right: 2px;
  border-left: 1px solid rgba(64, 158, 255, 0.28);
}
.eng-face {
  min-width: 26px;
  height: 22px;
  padding: 0 6px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  color: #64748b;
  background: rgba(255, 255, 255, 0.72);
}
.eng-face.is-on {
  color: #fff;
  background: #409eff;
}
.eng-face:not(:disabled):hover {
  filter: brightness(0.97);
}
.eng-chip:not(.is-readonly):not(.is-on):hover {
  border-color: #c0c4cc;
  color: #606266;
  background: #eef1f6;
}
.eng-chip.is-on:not(.is-readonly):hover {
  border-color: #337ecc;
}
.eng-sub {
  width: 110px;
}
.flow-docs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 6px;
}
.flow-doc {
  cursor: pointer;
}

/* —— 业务确认火车头：视觉对齐订单进度 StationHubPanel.flow-strip —— */
.is-biz-inline .flow-head {
  margin-bottom: 6px;
}
.hub-hint {
  margin: 0 0 4px;
  font-size: 13px;
  color: var(--erp-text-muted);
}
.flow-strip {
  --car-w: 112px;
  --car-h: 92px;
  --link-w: 92px;
  display: flex;
  flex-direction: row;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px 0;
  width: 100%;
  padding: 84px 0 8px;
}
.flow-unit {
  display: inline-flex;
  flex-direction: row;
  align-items: center;
  flex: 0 0 auto;
}
.flow-link {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  position: relative;
  width: var(--link-w);
  padding: 0 6px;
  flex: 0 0 auto;
  align-self: center;
}
.flow-wait {
  position: absolute;
  bottom: calc(100% + 4px);
  left: 50%;
  transform: translateX(-50%);
  box-sizing: border-box;
  width: 72px;
  height: 72px;
  min-width: 72px;
  min-height: 72px;
  white-space: normal;
  word-break: break-all;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  font-size: 11px;
  line-height: 1.25;
  color: #64748b;
  cursor: pointer;
  padding: 4px 5px;
  border: 1px dashed #cbd5e1;
  border-radius: 4px;
  background: #fff;
  z-index: 2;
}
.flow-wait:hover {
  color: var(--erp-primary, #1a6fb5);
  border-color: var(--erp-primary, #1a6fb5);
  background: #f0f7fc;
}
.flow-wait.is-done {
  color: #389e0d;
  border-color: #95de64;
  background: #f6ffed;
}
.flow-wait.is-current {
  color: #ad6800;
  font-weight: 700;
  border-color: #d48806;
  border-style: solid;
  background: #fffbe6;
}
.flow-wait.is-current em {
  display: block;
  font-style: normal;
  margin-top: 2px;
  font-size: 10px;
}
.flow-wait.is-wait {
  color: #94a3b8;
}
.flow-rail {
  display: flex;
  align-items: center;
  width: 100%;
  height: 12px;
  user-select: none;
}
.flow-rail-line {
  display: block;
  flex: 1 1 auto;
  height: 0;
  border-top: 2px solid #334155;
}
.flow-rail-head {
  display: block;
  flex: 0 0 auto;
  width: 0;
  height: 0;
  border-style: solid;
  border-width: 5px 0 5px 7px;
  border-color: transparent transparent transparent #334155;
  margin-left: -1px;
}
.flow-link.is-current .flow-rail-line {
  border-top-color: #d48806;
}
.flow-link.is-current .flow-rail-head {
  border-color: transparent transparent transparent #d48806;
}
.flow-link.is-done .flow-rail-line {
  border-top-color: #52c41a;
}
.flow-link.is-done .flow-rail-head {
  border-color: transparent transparent transparent #52c41a;
}
.flow-node {
  box-sizing: border-box;
  width: var(--car-w);
  height: var(--car-h);
  border: 1.5px solid #334155;
  background: #fff;
  border-radius: 4px;
  padding: 8px 8px 6px;
  text-align: center;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  gap: 2px;
  color: #1e293b;
  line-height: 1.25;
  flex: 0 0 auto;
  transition: border-color 0.12s, box-shadow 0.12s;
  position: relative;
}
.flow-node:hover {
  border-color: var(--erp-primary, #1a6fb5);
  box-shadow: 0 1px 4px rgba(26, 111, 181, 0.18);
}
.flow-node.is-done {
  border-color: #52c41a;
  background: #f6ffed;
  color: #237804;
}
.flow-node.is-current {
  border-color: #d48806;
  border-width: 2px;
  background: #fffbe6;
  color: #ad6800;
  box-shadow: 0 0 0 2px rgba(212, 136, 6, 0.2);
}
.flow-node.is-wait {
  border-color: #94a3b8;
  color: #64748b;
  background: #fff;
}
.flow-node.is-focus:not(.is-current) {
  box-shadow: 0 0 0 2px rgba(26, 111, 181, 0.25);
}
.flow-code {
  flex: 0 0 auto;
  font-weight: 700;
  font-size: 15px;
  letter-spacing: 0.04em;
  line-height: 1.2;
}
.flow-label {
  flex: 1 1 auto;
  width: 100%;
  font-size: 12px;
  font-weight: 500;
  overflow: hidden;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  word-break: break-all;
  max-height: 2.5em;
}
.flow-tag {
  display: none;
}
.flow-node.is-current .flow-tag {
  display: block;
  position: absolute;
  top: -9px;
  right: -6px;
  font-size: 10px;
  font-weight: 700;
  color: #fff;
  background: #d48806;
  padding: 1px 5px;
  border-radius: 2px;
  line-height: 1.4;
}
.biz-focus {
  margin-top: 8px;
  padding: 12px 14px;
  border: 1px solid var(--erp-border, #e5e7eb);
  border-radius: 2px;
  background: #fff;
}
.biz-focus-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 4px;
}
.biz-focus-title {
  font-size: 14px;
  font-weight: 650;
}
.biz-focus .flow-step-btns {
  margin-left: auto;
}
.is-biz-inline {
  padding: 4px 4px 8px 8px;
}
</style>
