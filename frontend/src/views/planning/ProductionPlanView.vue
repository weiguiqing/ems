<template>
  <KgwListPage :loading="loading" :total="flatRows.length" :show-search="false" @refresh="load">
    <template #filters>
      <el-input
        v-model="soNo"
        clearable
        size="small"
        placeholder="销售单号"
        style="width: 140px"
        @keyup.enter="onSearch"
        @clear="onClearSearch"
      />
      <el-button v-if="can('prd-plan', 'add')" size="small" type="success" @click="openAddPlan">新增计划</el-button>
      <el-input v-model="preNo" clearable size="small" placeholder="预生产计划号" style="width: 150px" />
      <el-button size="small" type="primary" :loading="creating" :disabled="!preNo.trim()" @click="createFromPre">
        从预生产下推
      </el-button>
      <el-button size="small" type="primary" plain @click="onSearch">查询</el-button>
      <el-button v-if="can('prd-plan', 'export')" size="small" :disabled="!flatRows.length" @click="exportAll">导出本页</el-button>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
      <span class="hint">审核 → 下达加工单（同步发料计划）→ 发料审核 → SMT/DIP/组装扫码入线边仓才扣账</span>
    </template>

    <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
    <div class="pp-scroll">
      <el-table
        :key="listKey"
        v-loading="loading"
        :data="flatRows"
        border
        stripe
        size="small"
        height="100%"
        row-key="_key"
        highlight-current-row
        class="pp-table"
        table-layout="fixed"
        :row-class-name="planRowClass"
      >
        <el-table-column type="index" label="#" width="44" :index="(i: number) => i + 1" fixed="left" align="center" />
        <el-table-column v-if="canOps" label="操作" width="168" fixed="left" class-name="pp-ops-col">
          <template #default="{ row }">
            <div class="pp-ops">
              <el-button
                v-if="row.plan.status === 'draft' && can('prd-plan', 'audit')"
                link
                type="primary"
                size="small"
                :loading="auditLoading && auditPlan?.id === row.plan.id"
                @click="openAudit(row.plan)"
              >
                审核
              </el-button>
              <el-button
                v-if="row.plan.status === 'confirmed' && can('prd-plan', 'unaudit')"
                link
                type="warning"
                size="small"
                :loading="acting === `${row.plan.id}:reverse`"
                @click="reversePlan(row.plan)"
              >
                反审
              </el-button>
              <el-button
                v-if="canPushMore(row.plan) && can('prd-plan', 'edit')"
                link
                type="success"
                size="small"
                :loading="acting === `${row.plan.id}:push`"
                @click="openPush(row.plan)"
              >
                {{ pushBtnLabel(row.plan) }}
              </el-button>
              <span
                v-else-if="isFullyPushed(row.plan)"
                class="muted"
                title="计划数量已全部下达"
              >已下达</span>
              <el-button link type="info" size="small" @click="goMo(row)">加工单</el-button>
              <span v-if="!hasAnyAction(row)" class="muted">—</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="plan.plan_no" label="计划号" width="128" fixed="left" show-overflow-tooltip />
        <el-table-column label="状态" width="72" align="center">
          <template #default="{ row }">
            <el-tag :type="statusTag(row.plan.status)" size="small" effect="plain">
              {{ shortStatus(row.plan.status_label) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="行/量" width="72" align="center">
          <template #default="{ row }">
            {{ row.plan.line_count ?? '—' }}/{{ row.plan.total_qty ?? '—' }}
          </template>
        </el-table-column>
        <el-table-column label="计划数" width="64" align="right">
          <template #default="{ row }">{{ row.planLine.qty ?? 0 }}</template>
        </el-table-column>
        <el-table-column label="已下推" width="88" align="center">
          <template #default="{ row }">
            <el-tag
              v-if="pushedQtyOf(row) > 0"
              :type="lineRemainOf(row) > 0 ? 'warning' : 'success'"
              size="small"
              effect="plain"
              :title="`加工单 ${row.plan.mo_count || 0} 张 · 已下 ${pushedQtyOf(row)} / 计划 ${row.planLine.qty ?? 0}`"
            >
              {{ pushedQtyOf(row) }}
            </el-tag>
            <span v-else class="muted">0</span>
          </template>
        </el-table-column>

        <el-table-column
          v-for="col in visibleCols"
          :key="col.key"
          :label="col.label"
          v-bind="colSizeProps(col.key, col.width || col.minWidth || 100)"
          :fixed="colFixed(col.key)"
          :align="col.align || 'left'"
          show-overflow-tooltip
        >
          <template #default="{ row }">{{ colText(row, col.key) }}</template>
        </el-table-column>

        <el-table-column prop="plan.created_by" label="创建人" width="72" show-overflow-tooltip />
        <el-table-column label="计划备注" width="100" show-overflow-tooltip>
          <template #default="{ row }">{{ row.plan.remark || '—' }}</template>
        </el-table-column>
      </el-table>
    </div>

    <TableLayoutDialog
      v-model="layoutDialogOpen"
      :order="layoutOrder"
      :widths="layoutWidths"
      :visible="layoutVisible"
      :frozen="layoutFrozen"
      :order-labels="SO_LAYOUT_LABELS"
      :default-order="SO_DEFAULT_ORDER"
      :default-widths="SO_DEFAULT_WIDTHS"
      @apply="applyLayout"
    />
    <el-dialog
      v-model="pushOpen"
      :title="`下达加工单 · ${pushPreview?.plan_no || ''}`"
      width="92%"
      top="4vh"
      class="push-mo-dialog"
      destroy-on-close
      @closed="onPushClosed"
    >
      <p class="push-tip">
        同一计划行只允许一张未作废加工单，一次按下计划数量下达；不可分批、不可再推第二次。
        请分别指定 SMT 线与 DIP 线。已下推的请先作废后才能重下。
      </p>
      <div v-if="pushPreview" class="push-meta">
        <el-tag size="small">{{ pushPreview.status_label }}</el-tag>
        <span>可下推行数：<b>{{ pushableLineCount }}</b></span>
        <span>默认 SMT 线</span>
        <el-select
          v-model="pushDefaultSmt"
          size="small"
          style="width: 260px"
          allow-create
          filterable
          placeholder="SMT 线体"
        >
          <el-option v-for="o in pushSmtOptions" :key="o.line_no" :label="o.label" :value="o.line_no" />
        </el-select>
        <span>默认 DIP 线</span>
        <el-select
          v-model="pushDefaultDip"
          size="small"
          style="width: 260px"
          allow-create
          filterable
          placeholder="DIP 线体"
        >
          <el-option v-for="o in pushDipOptions" :key="o.line_no" :label="o.label" :value="o.line_no" />
        </el-select>
        <el-button size="small" @click="fillRemainAll">可下行填计划数</el-button>
        <el-button size="small" @click="clearPushQty">本次清零</el-button>
      </div>

      <div v-if="(pushPreview?.mos || []).length" class="push-mos">
        <div class="push-mos-title">已下推加工单（作废后该行才可重下）</div>
        <el-table :data="pushPreview?.mos || []" border size="small" max-height="260">
          <el-table-column prop="mo_no" label="加工单" width="140" />
          <el-table-column prop="source_so_no" label="销售单" width="120" show-overflow-tooltip />
          <el-table-column prop="material_code" label="料号" width="120" show-overflow-tooltip />
          <el-table-column prop="qty" label="数量" width="80" align="right" />
          <el-table-column label="SMT 线" width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.work_line_smt || row.work_line || '—' }}</template>
          </el-table-column>
          <el-table-column label="DIP 线" width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.work_line_dip || '—' }}</template>
          </el-table-column>
          <el-table-column prop="status_label" label="状态" width="90" />
          <el-table-column v-if="canOps" label="操作" width="100" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.can_void"
                link
                type="danger"
                size="small"
                :loading="voidingMoId === row.id"
                @click="voidPushedMo(row)"
              >
                作废
              </el-button>
              <span v-else class="muted" :title="row.block_hint || ''">不可作废</span>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="push-mos-title" style="margin-top: 12px">本次下达</div>
      <el-table v-loading="pushLoading" :data="pushLines" border size="small" max-height="560">
        <el-table-column prop="source_so_no" label="销售单" width="120" show-overflow-tooltip />
        <el-table-column prop="material_code" label="料号" width="120" show-overflow-tooltip />
        <el-table-column prop="material_name" label="品名" min-width="120" show-overflow-tooltip />
        <el-table-column prop="plan_qty" label="计划数" width="80" align="right" />
        <el-table-column label="状态" width="168">
          <template #default="{ row }">
            <el-tag v-if="rowCanPush(row)" size="small" type="success" effect="plain">可下推</el-tag>
            <el-tag v-else size="small" type="info" effect="plain">
              已下推：{{ row.active_mo_no || '—' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="本次下达" width="120" align="right">
          <template #default="{ row }">
            <el-input-number
              v-model="row.push_qty"
              :min="0"
              :max="row.plan_qty"
              :step="1"
              :precision="4"
              size="small"
              controls-position="right"
              style="width: 110px"
              :disabled="!rowCanPush(row)"
            />
          </template>
        </el-table-column>
        <el-table-column label="SMT 线" width="220">
          <template #default="{ row }">
            <el-select
              v-model="row.work_line_smt"
              size="small"
              allow-create
              filterable
              style="width: 200px"
              :disabled="!rowCanPush(row)"
            >
              <el-option v-for="o in pushSmtOptions" :key="o.line_no" :label="o.label" :value="o.line_no" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="DIP 线" width="220">
          <template #default="{ row }">
            <el-select
              v-model="row.work_line_dip"
              size="small"
              allow-create
              filterable
              style="width: 200px"
              :disabled="!rowCanPush(row)"
            >
              <el-option v-for="o in pushDipOptions" :key="o.line_no" :label="o.label" :value="o.line_no" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="班组" width="100">
          <template #default="{ row }">
            <el-input v-model="row.work_team" size="small" placeholder="可选" :disabled="!rowCanPush(row)" />
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <span class="muted">本次合计 {{ pushThisTotal }}</span>
        <el-button @click="pushOpen = false">取消</el-button>
        <el-button type="primary" :loading="pushSaving" :disabled="pushThisTotal <= 0" @click="confirmPush">
          确认下达
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="auditOpen"
      :title="`审核排产计划 · ${auditPlan?.plan_no || ''}`"
      width="920px"
      destroy-on-close
      :close-on-click-modal="false"
      @closed="onAuditClosed"
    >
      <p class="push-tip">请核对计划明细后确认审核。审核通过后下达加工单，才会同步生成发料计划（SMT / DIP / 组装）。</p>
      <div v-if="auditPlan" class="push-meta" v-loading="auditLoading">
        <el-tag size="small" :type="statusTag(auditPlan.status)" effect="plain">
          {{ auditPlan.status_label || shortStatus(auditPlan.status) }}
        </el-tag>
        <span>行数 <b>{{ auditPlan.line_count ?? (auditPlan.lines || []).length }}</b></span>
        <span>合计数量 <b>{{ auditPlan.total_qty ?? auditLineTotal }}</b></span>
        <span v-if="(auditPlan.so_nos || []).length">销售单 {{ (auditPlan.so_nos || []).join('、') }}</span>
        <span>制单 {{ auditPlan.created_by || '—' }}</span>
      </div>
      <el-table
        v-loading="auditLoading"
        :data="auditPlan?.lines || []"
        border
        size="small"
        max-height="360"
        style="margin-top: 10px"
      >
        <el-table-column type="index" label="#" width="44" align="center" />
        <el-table-column prop="source_no" label="销售单" width="120" show-overflow-tooltip />
        <el-table-column prop="material_code" label="料号" width="130" show-overflow-tooltip />
        <el-table-column prop="material_name" label="品名" min-width="140" show-overflow-tooltip />
        <el-table-column prop="qty" label="计划数" width="90" align="right" />
        <el-table-column prop="unit" label="单位" width="56" align="center" />
        <el-table-column prop="due_date" label="交期" width="100" />
        <el-table-column prop="remark" label="备注" min-width="100" show-overflow-tooltip />
      </el-table>
      <el-empty
        v-if="!auditLoading && auditPlan && !(auditPlan.lines || []).length"
        description="无计划明细"
        :image-size="56"
      />
      <template #footer>
        <el-button @click="auditOpen = false">取消</el-button>
        <el-button
          type="primary"
          :loading="acting.endsWith(':confirm')"
          :disabled="!auditPlan || auditPlan.status !== 'draft' || !(auditPlan.lines || []).length"
          @click="confirmAudit"
        >
          确认审核
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="addOpen"
      title="新增排产计划（分批）"
      width="820px"
      destroy-on-close
      :close-on-click-modal="false"
    >
      <p class="push-tip">
        按销售单再建一张计划。默认数量=订单数−已有未作废计划数；可改小做第二批。生成后需审核，再下达加工单。
      </p>
      <div class="push-meta">
        <span>销售单号</span>
        <el-input
          v-model="addSoNo"
          size="small"
          clearable
          placeholder="如 456"
          style="width: 160px"
          @keyup.enter="loadAddPreview"
        />
        <el-button size="small" type="primary" :loading="addLoading" @click="loadAddPreview">加载剩余</el-button>
        <span v-if="addPreview" class="muted">
          {{ addPreview.customer_name || '' }} · 剩余可计划合计 <b>{{ addPreview.remain_total }}</b>
        </span>
      </div>
      <el-alert
        v-if="addPreview?.soft_gate && (addPreview.warnings || []).length"
        type="warning"
        :closable="false"
        show-icon
        style="margin-top: 10px"
        title="软闸提示（仍可生成计划）"
      >
        <ul style="margin: 4px 0 0; padding-left: 18px">
          <li v-for="(w, i) in addPreview.warnings" :key="i">{{ w }}</li>
        </ul>
      </el-alert>
      <el-table v-loading="addLoading" :data="addLines" border size="small" max-height="360" style="margin-top: 10px">
        <el-table-column prop="material_code" label="成品料号" width="130" />
        <el-table-column prop="material_name" label="品名" min-width="140" show-overflow-tooltip />
        <el-table-column prop="order_qty" label="订单数" width="80" align="right" />
        <el-table-column prop="planned_qty" label="已计划" width="80" align="right" />
        <el-table-column prop="remain_qty" label="剩余可计划" width="96" align="right" />
        <el-table-column label="本次计划" width="130" align="right">
          <template #default="{ row }">
            <el-input-number
              v-model="row.qty"
              :min="0"
              :max="row.remain_qty"
              :step="1"
              :precision="4"
              size="small"
              controls-position="right"
              style="width: 110px"
              :disabled="row.remain_qty <= 0"
            />
          </template>
        </el-table-column>
      </el-table>
      <el-empty
        v-if="!addLoading && addPreview && !addLines.length"
        description="无成品行"
        :image-size="56"
      />
      <template #footer>
        <el-button @click="addOpen = false">取消</el-button>
        <el-button type="primary" :loading="addSaving" :disabled="addThisTotal <= 0" @click="confirmAddPlan">
          生成计划草稿
        </el-button>
      </template>
    </el-dialog>
  </KgwListPage>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { usePageReload } from '@/composables/usePageReload'
import { useListRefresh } from '@/composables/useListRefresh'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { ElMessage, ElMessageBox } from 'element-plus'
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { useTableLayout } from '@/composables/useTableLayout'
import { downloadExcel } from '@/utils/exportExcel'
import type { SalesOrder, SalesOrderLine } from '@/api/sales'
import {
  createMoFromPlan,
  previewMoFromPlan,
  setMoStatus,
  type PlanPushLine,
  type PlanPushMo,
  type PlanPushPreview,
  type WorkLineOption,
} from '@/api/production'
import {
  createProductionFromPre,
  createProductionFromSo,
  fetchProductionPlan,
  fetchProductionPlans,
  previewProductionFromSo,
  setProductionPlanStatus,
  type ProductionFromSoLine,
  type ProductionFromSoPreview,
  type ProductionPlan,
  type ProductionPlanLine,
} from '@/api/productionPlan'
import { useTabsStore } from '@/stores/tabs'
import { usePerms } from '@/composables/usePerms'
const { canOps } = usePagePerms('prd-plan')


const { can } = usePerms()

type FlatRow = {
  _key: string
  plan: ProductionPlan
  planLine: ProductionPlanLine
  so: SalesOrder | null
  soLine: SalesOrderLine | null
}

type ColDef = {
  key: string
  label: string
  width?: number
  minWidth?: number
  align?: 'left' | 'center' | 'right'
}

/** 销售订单字段：列宽收紧，完整内容靠 tooltip；列序/显隐/宽度跟账号保存 */
const SO_COLS: ColDef[] = [
  { key: 'so_no', label: '订单号', width: 110 },
  { key: 'customer_name', label: '客户', width: 88 },
  { key: 'customer_code', label: '客户码', width: 72 },
  { key: 'delivery_date', label: '交期', width: 96 },
  { key: 'tax_method', label: '计税', width: 64 },
  { key: 'tax_rate', label: '税率', width: 56, align: 'right' },
  { key: 'require_bom', label: 'BOM', width: 48, align: 'center' },
  { key: 'goods_category', label: '类别', width: 64 },
  { key: 'material_code', label: '货品编号', width: 100 },
  { key: 'material_name', label: '货品名称', width: 110 },
  { key: 'spec', label: '规格', width: 100 },
  { key: 'unit', label: '单位', width: 48 },
  { key: 'qty', label: '订单数', width: 68, align: 'right' },
  { key: 'shipped_qty', label: '已送', width: 64, align: 'right' },
  { key: 'unshipped_qty', label: '未送', width: 64, align: 'right' },
  { key: 'shipped_total', label: '累计送', width: 68, align: 'right' },
  { key: 'return_qty', label: '退货', width: 56, align: 'right' },
  { key: 'unit_price', label: '单价', width: 68, align: 'right' },
  { key: 'engineering_fee', label: '工程费', width: 68, align: 'right' },
  { key: 'bom_no', label: 'BOM号', width: 96 },
  { key: 'remark', label: '备注', width: 88 },
  { key: 'status', label: '订单状态', width: 72 },
]
const colMeta = Object.fromEntries(SO_COLS.map((c) => [c.key, c])) as Record<string, ColDef>
const SO_DEFAULT_ORDER = SO_COLS.map((c) => c.key)
const SO_DEFAULT_WIDTHS = Object.fromEntries(
  SO_COLS.map((c) => [c.key, c.width || c.minWidth || 100]),
) as Record<string, number>
const SO_LAYOUT_LABELS = SO_COLS.map((c) => ({ key: c.key, label: c.label }))

const {
  order: layoutOrder,
  widths: layoutWidths,
  visible: layoutVisible,
  frozen: layoutFrozen,
  colWidth,
  colSizeProps,
  colFixed,
  isColVisible,
  applyLayout,
} = useTableLayout({
  tableKey: 'planning.production-plan',
  defaultOrder: [...SO_DEFAULT_ORDER],
  defaultWidths: { ...SO_DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  confirmed: '已确认',
  planning: '计划中',
  executing: '执行中',
  partial_shipped: '部分出货',
  done: '已完成',
  closed: '已关闭',
  void: '作废',
}

const router = useRouter()
const route = useRoute()
const tabs = useTabsStore()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const loading = ref(false)
const { listKey, bumpList, refreshAfterAction } = useListRefresh()
const creating = ref(false)
const acting = ref('')
const { q: soNo, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id', 'id'],
    seedFromSoId: true,
  })
const focusPlanId = ref(Number(route.query.id || 0) || 0)
const preNo = ref('')
const items = ref<ProductionPlan[]>([])

const addOpen = ref(false)
const addLoading = ref(false)
const addSaving = ref(false)
const addSoNo = ref('')
const addPreview = ref<ProductionFromSoPreview | null>(null)
const addLines = ref<ProductionFromSoLine[]>([])
const addThisTotal = computed(() =>
  addLines.value.reduce((s, r) => s + (Number(r.qty) > 0 ? Number(r.qty) : 0), 0),
)

const auditOpen = ref(false)
const auditLoading = ref(false)
const auditPlan = ref<ProductionPlan | null>(null)
const auditLineTotal = computed(() =>
  round4((auditPlan.value?.lines || []).reduce((s, r) => s + Number(r.qty || 0), 0)),
)

const pushOpen = ref(false)
const pushLoading = ref(false)
const pushSaving = ref(false)
const voidingMoId = ref<number | null>(null)
const pushPreview = ref<PlanPushPreview | null>(null)
const pushLines = ref<PlanPushLine[]>([])
const pushDefaultSmt = ref('')
const pushDefaultDip = ref('')
const pushPlanId = ref<number | null>(null)
const pushSmtOptions = computed<WorkLineOption[]>(() => {
  const items = pushPreview.value?.smt_line_options
  if (items?.length) return items
  const all = pushPreview.value?.work_line_option_items || []
  const smt = all.filter((x) => (x.type || '').toUpperCase() === 'SMT')
  if (smt.length) return smt
  return (pushPreview.value?.work_line_options || []).map((line_no) => ({
    line_no,
    line_name: line_no,
    type: 'SMT',
    type_label: 'SMT',
    label: line_no,
  }))
})
const pushDipOptions = computed<WorkLineOption[]>(() => {
  const items = pushPreview.value?.dip_line_options
  if (items?.length) return items
  const all = pushPreview.value?.work_line_option_items || []
  return all.filter((x) => (x.type || '').toUpperCase() === 'DIP')
})
const pushThisTotal = computed(() =>
  round4(pushLines.value.reduce((s, r) => s + Number(r.push_qty || 0), 0)),
)
const pushableLineCount = computed(
  () => pushLines.value.filter((r) => rowCanPush(r)).length,
)

function rowCanPush(row: PlanPushLine) {
  if (row.can_push != null) return !!row.can_push
  return !row.active_mo_no && Number(row.remain_qty || 0) > 0
}

function round4(n: number) {
  return Math.round(n * 10000) / 10000
}

function planRowClass({ row }: { row: FlatRow }) {
  return focusPlanId.value > 0 && row.plan.id === focusPlanId.value ? 'is-focus-plan' : ''
}

const flatRows = computed<FlatRow[]>(() => {
  const out: FlatRow[] = []
  const sid = routeSoId.value
  const plans = focusPlanId.value > 0 ? items.value.filter((p) => p.id === focusPlanId.value) : items.value
  const planList = plans.length ? plans : items.value
  for (const plan of planList) {
    // 无明细空表头（销售单级联删后的幽灵草稿）不占行；后端也会自愈作废
    if (plan.status === 'void' || !(plan.lines || []).length) continue
    const lines = plan.lines
    for (const planLine of lines) {
      const row: FlatRow = {
        _key: `${plan.id}-${planLine.id || out.length}`,
        plan,
        planLine,
        so: planLine.so || null,
        soLine: planLine.so_line || null,
      }
      if (sid) {
        const rowSid = Number(planLine.source_so_id || planLine.so?.id || 0)
        const qv = soNo.value.trim().toLowerCase()
        const noHit =
          qv &&
          ((planLine.source_no || '').toLowerCase().includes(qv) ||
            (plan.so_nos || []).some((n) => String(n || '').toLowerCase().includes(qv)))
        if (rowSid > 0 && rowSid !== sid && !noHit) continue
        if (!(rowSid > 0) && qv && !noHit) continue
      }
      out.push(row)
    }
  }
  return out
})

function soIdOf(row: FlatRow): number | null {
  const id = row.planLine.source_so_id || row.so?.id
  return id ? Number(id) : null
}

function planRemainOf(plan: ProductionPlan) {
  if (plan.remain_qty != null) return Number(plan.remain_qty) || 0
  const lines = plan.lines || []
  if (!lines.length) return 0
  return lines.reduce((s, ln) => {
    if (ln.remain_qty != null) return s + Number(ln.remain_qty || 0)
    return s + Math.max(0, Number(ln.qty || 0) - Number(ln.pushed_qty || 0))
  }, 0)
}

function planPushedOf(plan: ProductionPlan) {
  if (plan.pushed_qty != null) return Number(plan.pushed_qty) || 0
  return (plan.lines || []).reduce((s, ln) => s + Number(ln.pushed_qty || 0), 0)
}

function lineRemainOf(row: FlatRow) {
  const ln = row.planLine
  if (ln.remain_qty != null) return Number(ln.remain_qty) || 0
  return Math.max(0, Number(ln.qty || 0) - Number(ln.pushed_qty || 0))
}

function pushedQtyOf(row: FlatRow) {
  return Number(row.planLine.pushed_qty || 0)
}

/** 审核后或已部分下达且仍有余量 → 可继续点下达 */
function canPushMore(plan: ProductionPlan) {
  const st = plan.status
  if (st !== 'confirmed' && st !== 'released') return false
  return planRemainOf(plan) > 1e-6
}

/** 已全部下达完（无余量且已有下推） */
function isFullyPushed(plan: ProductionPlan) {
  const st = plan.status
  if (st !== 'confirmed' && st !== 'released') return false
  if (planRemainOf(plan) > 1e-6) return false
  return planPushedOf(plan) > 1e-6 || (plan.mo_count || 0) > 0
}

function pushBtnLabel(plan: ProductionPlan) {
  return planPushedOf(plan) > 1e-6 || (plan.mo_count || 0) > 0 ? '续下达' : '下达'
}

function hasAnyAction(row: FlatRow) {
  const st = row.plan.status
  return (
    st === 'draft' ||
    canPushMore(row.plan) ||
    isFullyPushed(row.plan) ||
    !!soIdOf(row)
  )
}

function statusTag(st: string) {
  if (st === 'confirmed' || st === 'released') return 'success'
  if (st === 'void') return 'info'
  return 'warning'
}

function shortStatus(label: string) {
  const s = (label || '').trim()
  if (s === '已确认') return '确认'
  if (s === '已下达') return '已下达'
  if (s === '草稿') return '草稿'
  if (s === '作废') return '作废'
  return s || '—'
}

function unshippedOf(line: SalesOrderLine | null, fallbackQty?: number) {
  if (line) {
    const q = Number(line.qty || 0)
    const s = Number(line.shipped_qty || 0)
    return Math.max(0, Math.round((q - s) * 10000) / 10000)
  }
  return Number(fallbackQty || 0)
}

function colText(row: FlatRow, key: string) {
  const so = row.so
  const line = row.soLine
  const pl = row.planLine
  switch (key) {
    case 'so_no':
      return so?.so_no || pl.source_no || '—'
    case 'customer_name':
      return so?.customer_name || '—'
    case 'customer_code':
      return so?.customer_code || '—'
    case 'delivery_date':
      return so?.delivery_date || pl.due_date || '—'
    case 'tax_method':
      return so?.tax_method || '—'
    case 'tax_rate':
      return line?.tax_rate ?? so?.tax_rate ?? 0
    case 'require_bom':
      return so ? (so.require_bom ? '是' : '否') : '—'
    case 'goods_category':
      return line?.goods_category || '—'
    case 'material_code':
      return line?.material_code || pl.material_code || '—'
    case 'material_name':
      return line?.material_name || pl.material_name || '—'
    case 'spec':
      return line?.spec || '—'
    case 'unit':
      return line?.unit || pl.unit || '—'
    case 'qty':
      return line?.qty ?? pl.qty ?? 0
    case 'shipped_qty':
      return line?.shipped_qty ?? 0
    case 'unshipped_qty':
      return unshippedOf(line, pl.qty)
    case 'shipped_total':
      return line?.shipped_total ?? 0
    case 'return_qty':
      return line?.return_qty ?? 0
    case 'unit_price':
      return line?.unit_price ?? 0
    case 'engineering_fee':
      return line?.engineering_fee ?? 0
    case 'bom_no':
      return line?.bom_no || '—'
    case 'remark':
      return so?.remark || pl.remark || '—'
    case 'status':
      return so?.status_name || (so ? STATUS_LABEL[so.status] || so.status : '—')
    default:
      return '—'
  }
}

function goMo(row: FlatRow) {
  const so = row.so?.so_no || row.planLine.source_no || ''
  const path = so
    ? `/production/orders?q=${encodeURIComponent(so)}${row.so?.id ? `&so_id=${row.so.id}` : ''}`
    : '/production/orders'
  tabs.openTab('/production/orders', '加工单')
  // replace 避免历史栈堆一串旧 q，返回时又把单号顶回输入框
  router.replace(path)
}

async function onSearch() {
  await syncRouteFromInput()
  await load()
}

async function onClearSearch() {
  soNo.value = ''
  await syncRouteFromInput()
  await load()
}

async function load(opts?: { quiet?: boolean }) {
  await ensureInitialSeed()
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const res = await fetchProductionPlans({ so_no: soNo.value.trim() || undefined })
    items.value = res.items || []
    focusFromQuery()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function focusFromQuery() {
  const id = Number(route.query.id || 0)
  focusPlanId.value = id > 0 ? id : 0
  if (id > 0) {
    const hit = items.value.find((p) => p.id === id)
    if (hit) {
      const nos = hit.so_nos || []
      if (!soNo.value.trim() && nos.length === 1) {
        soNo.value = nos[0]
      }
    }
  }
}

watch(
  () => [route.query.id, route.query.q, route.query.so_id],
  async () => {
    if (isSyncingFromInput()) return
    await seedFromRoute()
    focusPlanId.value = Number(route.query.id || 0) || 0
    await load()
    focusFromQuery()
  },
)

async function createFromPre() {
  creating.value = true
  try {
    const plan = await createProductionFromPre({ pre_plan_no: preNo.value.trim() })
    ElMessage.success(`已下推 ${plan.plan_no}`)
    await refreshAfterAction(load)
    try {
      await ElMessageBox.confirm('排产计划已下推。下一步：审核后下达加工单。', '下一步', {
        type: 'success',
        confirmButtonText: '去审核',
        cancelButtonText: '稍后',
      })
      const fresh = items.value.find((p) => p.id === plan.id) || plan
      await openAudit(fresh)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下推失败')
  } finally {
    creating.value = false
  }
}

function openAddPlan() {
  addSoNo.value = soNo.value.trim()
  addPreview.value = null
  addLines.value = []
  addOpen.value = true
  if (addSoNo.value) void loadAddPreview()
}

async function loadAddPreview() {
  const no = addSoNo.value.trim()
  if (!no) {
    ElMessage.warning('请输入销售单号')
    return
  }
  addLoading.value = true
  try {
    const res = await previewProductionFromSo({ so_no: no })
    addPreview.value = res
    addLines.value = (res.items || []).map((x) => ({ ...x, qty: Number(x.remain_qty) || 0 }))
    if (!(res.remain_total > 0)) {
      ElMessage.warning(`订单 ${res.so_no} 已无剩余可计划数量`)
    }
  } catch (e) {
    addPreview.value = null
    addLines.value = []
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    addLoading.value = false
  }
}

async function confirmAddPlan() {
  if (!addPreview.value?.so_id) {
    ElMessage.warning('请先加载销售单')
    return
  }
  const lines = addLines.value
    .filter((r) => Number(r.qty) > 0)
    .map((r) => ({ material_code: r.material_code, qty: Number(r.qty) }))
  if (!lines.length) {
    ElMessage.warning('请填写本次计划数量')
    return
  }
  const softWarns = addPreview.value.warnings || []
  if (softWarns.length) {
    try {
      await ElMessageBox.confirm(
        `${softWarns.join('\n')}\n\n仍要生成计划草稿吗？`,
        '软闸确认',
        { type: 'warning', confirmButtonText: '仍要生成', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
  }
  addSaving.value = true
  try {
    const plan = await createProductionFromSo({
      so_id: addPreview.value.so_id,
      so_no: addPreview.value.so_no,
      lines,
    })
    ElMessage.success(`已生成计划草稿 ${plan.plan_no}，请审核后下达`)
    addOpen.value = false
    soNo.value = addPreview.value.so_no || soNo.value
    await refreshAfterAction(load)
    try {
      await ElMessageBox.confirm('计划草稿已生成。下一步：审核后下达加工单。', '下一步', {
        type: 'success',
        confirmButtonText: '去审核',
        cancelButtonText: '稍后',
      })
      const fresh = items.value.find((p) => p.id === plan.id) || plan
      await openAudit(fresh)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '生成失败')
  } finally {
    addSaving.value = false
  }
}

async function openAudit(row: ProductionPlan) {
  auditOpen.value = true
  auditLoading.value = true
  auditPlan.value = row
  try {
    const detail = await fetchProductionPlan(row.id)
    // 列表里可能已挂销售字段；详情接口更全的明细优先，保留列表上的 so 挂载若详情无
    const listed = items.value.find((p) => p.id === row.id)
    if (listed?.lines?.length && detail.lines?.length) {
      const byId = new Map((listed.lines || []).map((l) => [l.id, l]))
      detail.lines = detail.lines.map((l) => {
        const hit = byId.get(l.id)
        return hit ? { ...l, so: hit.so, so_line: hit.so_line } : l
      })
    }
    auditPlan.value = detail
    if (detail.status !== 'draft') {
      ElMessage.warning(`${detail.plan_no} 当前不是草稿，无法审核`)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载计划明细失败')
  } finally {
    auditLoading.value = false
  }
}

function onAuditClosed() {
  auditPlan.value = null
  auditLoading.value = false
}

async function confirmAudit() {
  const row = auditPlan.value
  if (!row) return
  if (row.status !== 'draft') {
    ElMessage.warning('仅草稿可审核')
    return
  }
  if (!(row.lines || []).length) {
    ElMessage.warning('计划无明细，无法审核')
    return
  }
  acting.value = `${row.id}:confirm`
  try {
    await setProductionPlanStatus(row.id, 'confirmed')
    ElMessage.success(`${row.plan_no} 已审核`)
    auditOpen.value = false
    items.value = items.value.map((p) => (p.id === row.id ? { ...p, status: 'confirmed' } : p))
    bumpList()
    await refreshAfterAction(load)
    try {
      await ElMessageBox.confirm(
        '排产计划已审核。下一步：下达加工单（同步生成发料计划）。发料审核后，SMT/DIP/组装扫码入线边仓才扣仓库账，订单进度会更新已领。',
        '下一步',
        {
          type: 'success',
          confirmButtonText: '下达加工单',
          cancelButtonText: '稍后',
        },
      )
      const fresh = items.value.find((p) => p.id === row.id) || { ...row, status: 'confirmed' }
      await openPush(fresh)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  } finally {
    acting.value = ''
  }
}

async function reversePlan(row: ProductionPlan) {
  try {
    await ElMessageBox.confirm(
      `反审排产计划 ${row.plan_no}？将回到草稿。若已下推加工单须先作废加工单。`,
      '反审',
      { type: 'warning' },
    )
  } catch {
    return
  }
  acting.value = `${row.id}:reverse`
  try {
    await setProductionPlanStatus(row.id, 'draft')
    ElMessage.success(`${row.plan_no} 已反审`)
    items.value = items.value.map((p) => (p.id === row.id ? { ...p, status: 'draft' } : p))
    bumpList()
    await refreshAfterAction(load)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  } finally {
    acting.value = ''
  }
}

async function reloadPushPreview(planId: number) {
  const preview = await previewMoFromPlan(planId)
  pushPreview.value = preview
  const defaultSmt =
    pushDefaultSmt.value ||
    preview.default_work_line_smt ||
    preview.default_work_line ||
    preview.smt_line_options?.[0]?.line_no ||
    'HZ/SMT-L01'
  const defaultDip =
    pushDefaultDip.value ||
    preview.default_work_line_dip ||
    preview.dip_line_options?.[0]?.line_no ||
    'HZ/DIP-L01'
  pushDefaultSmt.value = defaultSmt
  pushDefaultDip.value = defaultDip
  pushLines.value = (preview.lines || []).map((l) => {
    const can = l.can_push !== false && !l.active_mo_no && Number(l.remain_qty || 0) > 0
    return {
      ...l,
      can_push: can,
      push_qty: can ? Number(l.plan_qty || l.remain_qty || 0) : 0,
      work_line_smt: can ? defaultSmt : l.work_line_smt || l.work_line || defaultSmt,
      work_line_dip: can ? defaultDip : l.work_line_dip || defaultDip,
      work_line: can ? defaultSmt : l.work_line || defaultSmt,
      work_team: l.work_team || '',
    }
  })
}

async function openPush(row: ProductionPlan) {
  acting.value = `${row.id}:push`
  pushOpen.value = true
  pushLoading.value = true
  pushPreview.value = null
  pushLines.value = []
  pushPlanId.value = row.id
  try {
    await reloadPushPreview(row.id)
    if ((pushPreview.value?.remain_total || 0) <= 0 && !(pushPreview.value?.mos || []).length) {
      ElMessage.warning('该计划没有可下达余量，也没有已下推加工单')
    } else if ((pushPreview.value?.remain_total || 0) <= 0) {
      ElMessage.info('计划行已各有一张加工单。如需重下，请先作废对应加工单')
    }
  } catch (e) {
    pushOpen.value = false
    ElMessage.error(e instanceof Error ? e.message : '加载下达信息失败')
  } finally {
    pushLoading.value = false
    acting.value = ''
  }
}

function onPushClosed() {
  pushPreview.value = null
  pushLines.value = []
  pushPlanId.value = null
}

async function voidPushedMo(row: PlanPushMo) {
  try {
    await ElMessageBox.confirm(
      `作废加工单 ${row.mo_no}（数量 ${row.qty}）？作废后该计划行可重新下推一张加工单。`,
      '作废加工单',
      { type: 'warning', confirmButtonText: '作废', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  voidingMoId.value = row.id
  try {
    await setMoStatus(row.id, 'void')
    ElMessage.success(`${row.mo_no} 已作废`)
    // 弹窗内立刻去掉该加工单，再重拉余量
    if (pushPreview.value?.mos) {
      pushPreview.value = {
        ...pushPreview.value,
        mos: pushPreview.value.mos.filter((m) => m.id !== row.id),
      }
    }
    if (pushPlanId.value) await reloadPushPreview(pushPlanId.value)
    await refreshAfterAction(load)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '作废失败')
  } finally {
    voidingMoId.value = null
  }
}
function applyDefaultLines() {
  const smt = (pushDefaultSmt.value || '').trim()
  const dip = (pushDefaultDip.value || '').trim()
  for (const r of pushLines.value) {
    if (!rowCanPush(r)) continue
    if (smt) {
      r.work_line_smt = smt
      r.work_line = smt
    }
    if (dip) r.work_line_dip = dip
  }
}

/** 上面默认 SMT/DIP 一改，可下达行自动同步 */
watch([pushDefaultSmt, pushDefaultDip], () => {
  if (!pushOpen.value) return
  applyDefaultLines()
})

function fillRemainAll() {
  for (const r of pushLines.value) {
    r.push_qty = rowCanPush(r) ? Number(r.plan_qty || r.remain_qty || 0) : 0
  }
}

function clearPushQty() {
  for (const r of pushLines.value) r.push_qty = 0
}

async function confirmPush() {
  const planId = pushPreview.value?.plan_id
  if (!planId) return
  const lines = pushLines.value
    .filter((r) => Number(r.push_qty || 0) > 0)
    .map((r) => {
      const smt = (r.work_line_smt || '').trim() || pushDefaultSmt.value
      const dip = (r.work_line_dip || '').trim() || pushDefaultDip.value
      return {
        plan_line_id: r.plan_line_id,
        qty: Number(r.push_qty),
        work_line: smt,
        work_line_smt: smt,
        work_line_dip: dip,
        work_team: (r.work_team || '').trim(),
      }
    })
  if (!lines.length) {
    ElMessage.warning('请填写本次下达数量')
    return
  }
  for (const r of pushLines.value) {
    if (Number(r.push_qty || 0) <= 0) continue
    if (!rowCanPush(r)) {
      ElMessage.error(`${r.material_code} 已下推 ${r.active_mo_no || ''}，不允许再次下推`)
      return
    }
    if (Number(r.push_qty || 0) > Number(r.plan_qty || 0) + 1e-9) {
      ElMessage.error(`${r.material_code} 本次数量不可超过计划数`)
      return
    }
    if (!(r.work_line_smt || '').trim()) {
      ElMessage.warning(`${r.material_code} 请选择 SMT 线`)
      return
    }
    if (!(r.work_line_dip || '').trim()) {
      ElMessage.warning(`${r.material_code} 请选择 DIP 线`)
      return
    }
  }
  pushSaving.value = true
  try {
    const res = await createMoFromPlan(planId, {
      lines,
      work_line_smt: pushDefaultSmt.value,
      work_line_dip: pushDefaultDip.value,
    })
    const mos = res.items || []
    const nIssue = (res.issue_docs || []).length
    ElMessage.success(
      nIssue
        ? `已下达 ${mos.length} 张加工单，发料计划已同步 ${nIssue} 张`
        : `已下达 ${mos.length} 张加工单`,
    )
    pushOpen.value = false
    await refreshAfterAction(load)
    try {
      await ElMessageBox.confirm(
        nIssue
          ? '加工单已下达，发料计划已同步。下一步：发料计划审核 → SMT/DIP/组装扫码入线边仓（此时扣账）→ 订单进度「已领/SMT/DIP/组装」更新。'
          : '加工单已下达。本单暂无 BOM 发料行，可稍后在发料计划补单。',
        '下一步',
        {
          type: 'success',
          confirmButtonText: '去发料计划',
          cancelButtonText: '稍后',
        },
      )
      const mo0 = mos[0] as { id?: number; mo_no?: string; source_so_id?: number; source_so_no?: string } | undefined
      const soId = mo0?.source_so_id || routeSoId.value
      const soQ = (mo0?.source_so_no || soNo.value || '').trim()
      // 多张工单一起下达：按销售单看全部发料计划，勿锁死第一张 mo_id / 工单号搜索
      const parts = [
        mos.length === 1 && mo0?.id ? `mo_id=${mo0.id}` : '',
        soQ ? `q=${encodeURIComponent(soQ)}` : mos.length === 1 && mo0?.mo_no ? `q=${encodeURIComponent(mo0.mo_no)}` : '',
        soId ? `so_id=${soId}` : '',
      ].filter(Boolean)
      const path = parts.length ? `/warehouse/material?${parts.join('&')}` : '/warehouse/material'
      tabs.openTab(path, '发料计划')
      await router.push(path)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下达失败')
  } finally {
    pushSaving.value = false
  }
}

async function pushMo(row: ProductionPlan) {
  await openPush(row)
}

function exportAll() {
  if (!flatRows.value.length) {
    ElMessage.warning('没有明细可导出')
    return
  }
  const headers = [
    '计划号',
    '计划状态',
    '行数',
    '计划总数量',
    '本行计划数量',
    '已下推加工单',
    '关联销售单',
    ...SO_COLS.map((c) => c.label),
    '创建人',
    '计划备注',
  ]
  downloadExcel(
    `排产计划_${new Date().toISOString().slice(0, 10)}`,
    headers,
    flatRows.value.map((r) => [
      r.plan.plan_no,
      r.plan.status_label,
      r.plan.line_count,
      r.plan.total_qty,
      r.planLine.qty,
      r.plan.mo_count ?? 0,
      (r.plan.so_nos || []).join(',') || r.planLine.source_no,
      ...SO_COLS.map((c) => colText(r, c.key)),
      r.plan.created_by,
      r.plan.remark,
    ]),
  )
}

usePageReload(load)
</script>

<style scoped>
.hint {
  color: var(--erp-text-muted, #94a3b8);
  font-size: 12px;
}
.muted {
  color: var(--erp-text-muted, #94a3b8);
}
.pp-scroll {
  height: 100%;
  min-height: 0;
  overflow: auto;
}
.pp-ops {
  display: flex;
  flex-wrap: wrap;
  gap: 0 2px;
  align-items: center;
  line-height: 1.2;
}
.pp-ops :deep(.el-button) {
  margin: 0;
  padding: 0 4px;
}
.pp-table {
  width: max-content;
  min-width: 100%;
}
.pp-table :deep(.el-table__header th.el-table__cell) {
  padding: 6px 4px;
  font-size: 12px;
  background: #f8fafc;
}
.pp-table :deep(.el-table__body td.el-table__cell) {
  padding: 4px 4px;
  font-size: 12px;
}
.pp-table :deep(tr.is-focus-plan > td.el-table__cell) {
  background: #eff6ff !important;
}
.pp-table :deep(.cell) {
  padding-left: 6px;
  padding-right: 6px;
}
.push-tip {
  margin: 0 0 10px;
  color: var(--erp-text-muted, #64748b);
  font-size: 13px;
}
.push-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 10px;
  font-size: 13px;
}
.push-mos {
  margin-bottom: 4px;
}
.push-mos-title {
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  margin-bottom: 6px;
}
</style>

<style>
/* dialog 挂到 body，需非 scoped */
.push-mo-dialog.el-dialog {
  width: 92% !important;
  max-width: 1680px;
  margin-top: 4vh !important;
}
.push-mo-dialog .el-dialog__body {
  max-height: calc(92vh - 140px);
  overflow: auto;
}
</style>

