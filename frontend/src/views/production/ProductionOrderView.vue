<template>
  <KgwListPage
    v-model:keyword="q"
    :loading="loading"
    :total="total"
    search-placeholder="PCBA编码 / 工单号 / 销售单 / 品名"
    :show-add="canAdd"
    @add="open = true"
    @refresh="load"
    @search="onSearch"
    @clear="onClearSearch"
  >
    <template #extra-actions>
      <span v-if="q.trim()" class="mo-line-hint">查询「{{ q.trim() }}」：命中 {{ total }} 张加工单</span>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
      <el-button v-if="canExport" size="small" @click="exportExcel">导出Excel</el-button>
      <el-button v-if="canAdd" size="small" @click="planOpen = true">从计划下推</el-button>
    </template>

        <FlowBacklink v-if="routeSoId" :so-id="routeSoId" style="margin: 8px 10px 0" />

        <div class="mo-line-filter">
          <el-radio-group v-model="lineTypeTab" size="small">
            <el-radio-button value="">全部线体</el-radio-button>
            <el-radio-button value="SMT">SMT</el-radio-button>
            <el-radio-button value="DIP">DIP</el-radio-button>
          </el-radio-group>
          <el-checkbox v-model="showAllLines" size="small">显示全部线体（无工单也列出）</el-checkbox>
          <span class="mo-line-hint">下面按线体分组；没有加工单时默认空白</span>
        </div>

        <el-table
          :key="listKey"
          v-show="lineRows.length"
          v-loading="loading"
          :data="lineRows"
          border
          stripe
          size="small"
          max-height="640"
          row-key="line_key"
          class="mo-line-table"
          style="width: 100%"
          :expand-row-keys="expandedLineKeys"
          @expand-change="onLineExpand"
        >
          <el-table-column type="expand" width="46">
            <template #default="{ row }">
              <div class="mo-expand">
                <div class="mo-expand-title">
                  {{ row.line_no === 'unassigned' ? '未排线' : row.line_no }} · 加工单
                  <span v-if="lineMoLoading[row.line_key]" class="muted">加载中…</span>
                  <span v-else class="muted">共 {{ (lineMoCache[row.line_key] || []).length }} 单</span>
                </div>
                <el-table
                  v-loading="!!lineMoLoading[row.line_key]"
                  :data="lineMoCache[row.line_key] || []"
                  border
                  size="small"
                  max-height="360"
                  row-key="id"
                >
                  <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" />
                  <el-table-column prop="mo_no" label="工单号" width="140" />
                  <el-table-column label="SMT线" width="120" show-overflow-tooltip>
                    <template #default="{ row: mo }">{{ mo.work_line_smt || mo.work_line || '—' }}</template>
                  </el-table-column>
                  <el-table-column label="DIP线" width="120" show-overflow-tooltip>
                    <template #default="{ row: mo }">{{ mo.work_line_dip || '—' }}</template>
                  </el-table-column>
                  <el-table-column prop="source_so_no" label="销售单" width="110" show-overflow-tooltip />
                  <el-table-column prop="material_code" label="PCBA编码" width="120" show-overflow-tooltip />
                  <el-table-column prop="material_name" label="名称" min-width="120" show-overflow-tooltip />
                  <el-table-column prop="qty" label="数量" width="72" align="right" />
                  <el-table-column prop="status" label="状态" width="88">
                    <template #default="{ row: mo }">{{ statusLabel(mo.status) }}</template>
                  </el-table-column>
                  <el-table-column prop="issued_sets" label="发料套" width="72" align="right" />
                  <el-table-column prop="qa_pass_qty" label="QA合格" width="72" align="right" />
                  <el-table-column prop="fg_qty" label="入库" width="64" align="right" />
                  <el-table-column v-if="canOps" label="操作" width="320" fixed="right">
                    <template #default="{ row: mo }">
                      <el-button
                        v-if="canAudit && mo.status === 'draft'"
                        link
                        type="success"
                        size="small"
                        @click="onStatus(mo, 'released')"
                      >
                        下达
                      </el-button>
                      <el-button
                        v-if="canDelete && ['draft', 'released', 'issuing', 'in_process', 'qa'].includes(mo.status)"
                        link
                        type="danger"
                        size="small"
                        @click="onVoid(mo)"
                      >
                        作废
                      </el-button>
                      <el-button link type="primary" size="small" @click="openFusion(mo)">链路</el-button>
                      <el-button link size="small" @click="openRuleCodes(mo)">全部编码</el-button>
                      <span
                        v-if="isMoPickDone(mo)"
                        class="mo-pick-done"
                      >{{ moPickDoneLabel(mo) }}</span>
                      <el-button
                        v-else-if="['released', 'issuing', 'in_process'].includes(mo.status)"
                        link
                        type="warning"
                        size="small"
                        @click="onIssue(mo)"
                      >
                        {{ moPickButtonLabel(mo) }}
                      </el-button>
                      <el-button
                        v-if="['in_process', 'issuing', 'qa'].includes(mo.status)"
                        link
                        type="primary"
                        size="small"
                        @click="onQa(mo)"
                      >
                        建QA
                      </el-button>
                    </template>
                  </el-table-column>
                </el-table>
                <el-empty
                  v-if="!lineMoLoading[row.line_key] && !(lineMoCache[row.line_key] || []).length"
                  description="该线体暂无加工单"
                  :image-size="56"
                />
              </div>
            </template>
          </el-table-column>
          <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" />
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="colSizeProps(col.key, col.width)"
            :fixed="colFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <el-tag
                v-if="col.key === 'type'"
                size="small"
                :type="row.type === 'SMT' ? 'primary' : row.type === 'DIP' ? 'success' : row.type === 'UNASSIGNED' ? 'warning' : 'info'"
              >
                {{ row.type_label || row.type || '—' }}
              </el-tag>
              <span v-else-if="col.key === 'line_no'">
                {{ row.line_no === 'unassigned' ? '未排线' : row.line_no }}
              </span>
              <span v-else-if="col.key === 'line_name'">
                {{ row.line_no === 'unassigned' ? '下达时未指定 SMT/DIP' : row.line_name || '—' }}
              </span>
              <span v-else-if="col.key === 'hint'" class="muted">
                {{ row.line_no === 'unassigned' ? '下达时未指定线体' : '点左侧展开查看加工单' }}
              </span>
              <span v-else>{{ col.prop ? row[col.prop] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <template v-if="row.line_no !== 'unassigned'">
                <el-button v-if="canEdit" link type="primary" size="small" @click="openEditLine(row)">修改</el-button>
                <el-button
                  v-if="canDelete"
                  link
                  type="danger"
                  size="small"
                  :disabled="(row.mo_count || 0) > 0"
                  :title="(row.mo_count || 0) > 0 ? '仍有加工单，不可删除' : '删除（停用）该线体'"
                  :loading="deletingLine === row.line_no"
                  @click="onDeleteLine(row)"
                >
                  删除
                </el-button>
              </template>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
        </el-table>

    <TableLayoutDialog
      v-model="layoutDialogOpen"
      :order="layoutOrder"
      :widths="layoutWidths"
      :visible="layoutVisible"
      :frozen="layoutFrozen"
      :order-labels="ORDER_LABELS"
      :default-order="DEFAULT_ORDER"
      :default-widths="DEFAULT_WIDTHS"
      @apply="applyLayout"
    />

        <el-empty
          v-if="!loading && !lineRows.length"
          :description="emptyHint"
          :image-size="72"
        />

    <el-dialog v-model="lineEditOpen" title="修改线体基本信息" width="480px" destroy-on-close>
      <el-form label-width="88px" size="small">
        <el-form-item label="线体编号">
          <el-input
            v-model="lineEditForm.new_line_no"
            :disabled="lineEditHasMos"
            :placeholder="lineEditHasMos ? '有加工单时不可改编号' : '线体编号'"
          />
        </el-form-item>
        <el-form-item label="线体名称">
          <el-input v-model="lineEditForm.line_name" placeholder="线体名称" />
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="lineEditForm.type" style="width: 100%" clearable placeholder="类型">
            <el-option label="SMT" value="SMT" />
            <el-option label="DIP" value="DIP" />
            <el-option label="ATE测试" value="ATE" />
            <el-option label="涂覆" value="TF" />
            <el-option label="组装" value="ZZ" />
            <el-option label="包装/QA" value="BZ" />
            <el-option label="其他" value="" />
          </el-select>
        </el-form-item>
        <p v-if="lineEditHasMos" class="mo-line-hint">该线体已有加工单：可改名称/类型，不可改编号。</p>
      </el-form>
      <template #footer>
        <el-button @click="lineEditOpen = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="lineEditSaving" @click="onSaveLineEdit">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="open" title="新建生产加工单" width="480px" destroy-on-close>
      <el-form label-width="88px" size="small">
        <el-form-item label="成品料号"><el-input v-model="form.material_code" /></el-form-item>
        <el-form-item label="品名"><el-input v-model="form.material_name" /></el-form-item>
        <el-form-item label="数量"><el-input-number v-model="form.qty" :min="1" /></el-form-item>
        <el-form-item label="BOM ID"><el-input-number v-model="form.bom_model_id" :min="1" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="open = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="planOpen" title="从排产计划下推" width="360px">
      <el-form-item label="计划ID"><el-input-number v-model="planId" :min="1" /></el-form-item>
      <template #footer>
        <el-button @click="planOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onFromPlan">下推</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="codeOpen" :title="codeTitle" width="760px" destroy-on-close>
      <div class="code-tip">
        按编码规则生成全部编码，导出给工程打印。规则：料号 + 日期 + 流水4位（多数带 -J）。工序位置：已扫到哪一站显示哪一站，未扫过显示「未生产」。
      </div>
      <div v-if="codeRuleMeta" class="code-meta">{{ codeRuleMeta }}</div>
      <div class="code-bar">
        <el-input v-model="codeQ" clearable placeholder="查编码" style="width: 240px" />
        <el-select v-model="codeStation" clearable placeholder="工序位置" style="width: 140px">
          <el-option label="全部位置" value="" />
          <el-option v-for="name in codeStationOptions" :key="name" :label="name" :value="name" />
        </el-select>
        <el-button v-if="canExport" size="small" type="primary" @click="exportRuleCodes">导出给工程</el-button>
        <span class="code-count">{{ filteredCodes.length }} 张</span>
      </div>
      <el-table v-loading="codeLoading" :data="pagedCodes" border size="small" max-height="460">
        <el-table-column type="index" :index="codeIndex" label="#" width="64" />
        <el-table-column prop="barcode" label="编码" min-width="220" />
        <el-table-column prop="station_label" label="工序位置" width="110" />
        <el-table-column prop="pcba" label="料号" width="140" />
        <el-table-column prop="work_order" label="加工单" width="150" />
      </el-table>
      <div class="code-page">
        <el-pagination
          v-model:current-page="codePage"
          :page-size="codePageSize"
          layout="total, prev, pager, next"
          :total="filteredCodes.length"
        />
      </div>
    </el-dialog>

    <el-dialog
      v-model="shortageOpen"
      :title="`缺料明细 · ${shortageMoNo || ''}`"
      width="720px"
      destroy-on-close
    >
      <p class="mo-lines-title" style="margin-bottom: 8px">
        齐套 {{ shortageKitPct }} · 缺 {{ shortageMissing }} 项（应领 − 已领 − 库存 &gt; 0）
      </p>
      <el-table v-loading="shortageLoading" :data="shortageRows" border size="small" max-height="420">
        <el-table-column prop="material_code" label="物料编码" width="140" />
        <el-table-column prop="material_name" label="名称" min-width="120" show-overflow-tooltip />
        <el-table-column prop="required_qty" label="应领" width="88" align="right" />
        <el-table-column prop="issued_qty" label="已领" width="88" align="right" />
        <el-table-column prop="stock_qty" label="库存" width="88" align="right" />
        <el-table-column prop="gap_qty" label="缺口" width="88" align="right" />
      </el-table>
      <el-empty v-if="!shortageLoading && !shortageRows.length" description="当前无缺料行" :image-size="64" />
      <template #footer>
        <el-button v-if="canExport"
          type="success"
          :disabled="shortageLoading || !shortageRows.length"
          @click="exportShortageLines"
        >
          导出（入库导入格式）
        </el-button>
        <el-button type="primary" @click="shortageOpen = false">关闭</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="pickOpen"
      :title="`仓库发料 · ${pickMoNo || ''}${pickGroupTab ? ' · ' + pickGroupLabel : ''}`"
      width="960px"
      destroy-on-close
      :close-on-click-modal="false"
    >
      <p class="mo-lines-title" style="margin-bottom: 8px">
        {{ pickPcba }} · 计划 {{ pickMoQty }} · {{ pickLabel || '—' }}
        · 未领 {{ pickRemainCount }} 项
        <span v-if="pickShortCount > 0" style="color: var(--el-color-danger)"> · 库存不足 {{ pickShortCount }} 项</span>
      </p>
      <p class="muted" style="margin: 0 0 10px; font-size: 12px">
        SMT / DIP 分开展示、分开确认领料。当前确认只生成「{{ pickGroupLabel || '本工艺' }}」一张领料单。
        本单线边仓已够计划的物料：未领按 0，无需再领。
        <template v-if="pickLockCovers">
          齐套已锁料扣库：本次只记领料套数，不二次扣库存。
        </template>
        <template v-else>
          本次领料默认 = min(未领, 主仓库存)。可改数量后确认；确认后扣库存并生成领料单。
        </template>
      </p>
      <el-radio-group
        v-if="pickGroups.length"
        v-model="pickGroupTab"
        size="small"
        style="margin-bottom: 10px"
      >
        <el-radio-button v-for="g in pickGroups" :key="g.key" :value="g.key">
          {{ g.label }}
          <span class="muted">(未领{{ g.remain_count }})</span>
        </el-radio-button>
      </el-radio-group>
      <el-table v-loading="pickLoading" :data="pickVisibleRows" border size="small" max-height="480">
        <el-table-column prop="material_code" label="物料编码" width="140" fixed />
        <el-table-column prop="material_name" label="名称" min-width="120" show-overflow-tooltip />
        <el-table-column prop="mount_group_label" label="工艺" width="72" align="center" />
        <el-table-column prop="required_qty" label="应领" width="80" align="right" />
        <el-table-column prop="issued_qty" label="已领" width="80" align="right" />
        <el-table-column prop="line_side_qty" label="线边" width="80" align="right" />
        <el-table-column prop="remain_qty" label="未领" width="80" align="right" />
        <el-table-column prop="stock_qty" label="主仓" width="80" align="right">
          <template #default="{ row }">
            <span :style="row.gap_qty > 0 ? { color: 'var(--el-color-danger)' } : undefined">
              {{ row.stock_qty }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="gap_qty" label="缺口" width="72" align="right" />
        <el-table-column label="本次领料" width="130" align="right" fixed="right">
          <template #default="{ row }">
            <el-input-number
              v-model="row.pick_qty"
              :min="0"
              :max="Math.max(0, Number(row.remain_qty) || 0)"
              :precision="4"
              :step="1"
              :controls="false"
              size="small"
              style="width: 110px"
            />
          </template>
        </el-table-column>
      </el-table>
      <el-empty
        v-if="!pickLoading && !pickVisibleRows.length"
        :description="
          pickLabel === '线边已够' || (!pickRemainCount && pickRows.length)
            ? '线边仓已够计划，无需再领料'
            : pickRows.length
              ? `${pickGroupLabel || '本工艺'}无未领物料（线边已够或已领齐）`
              : '无 BOM 明细或已领齐'
        "
        :image-size="64"
      />
      <template #footer>
        <el-button v-if="canExport" type="success" :disabled="pickLoading || !pickVisibleRows.length" @click.stop="exportPickLines">
          导出（入库导入格式）
        </el-button>
        <el-button @click="fillPickSuggest">按建议填满</el-button>
        <el-button @click="clearPickQty">清零</el-button>
        <el-button @click="pickOpen = false">取消</el-button>
        <el-button type="primary" :loading="pickSaving" :disabled="!pickCanConfirm" @click="confirmPick">
          确认{{ pickGroupLabel || '' }}发料
        </el-button>
      </template>
    </el-dialog>

    <MoFusionDrawer v-model="fusionOpen" :mo-id="fusionMoId" :title="fusionTitle" />
  </KgwListPage>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { usePersistedPager } from '@/composables/usePersistedPager'
import { useListRefresh } from '@/composables/useListRefresh'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useTableLayout } from '@/composables/useTableLayout'
import { usePagePerms } from '@/composables/usePagePerms'
import { useRoute, useRouter } from 'vue-router'

import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import MoFusionDrawer from '@/components/production/MoFusionDrawer.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createMaterialDoc,
  confirmMaterialDoc,
  createMo,
  createMoFromPlan,
  createQaFromMo,
  fetchMo,
  fetchMoFusion,
  fetchMos,
  fetchMoPickPreview,
  fetchMoRuleCodes,
  deleteMoWorkLine,
  fetchMoWorkLineBoard,
  setMoStatus,
  updateMoWorkLine,
  type Mo,
  type MoWorkLineBoard,
  type MoWorkLineOption,
} from '@/api/production'
import { fetchMoIntelBatch, fetchMoShortage, type ObjectIntel, type ShortageLine } from '@/api/intelligence'
import { downloadExcel } from '@/utils/exportExcel'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('prd-process')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'type', label: '类型', width: 80 },
  { key: 'line_no', label: '线体编号', prop: 'line_no', width: 160, tooltip: true },
  { key: 'line_name', label: '线体名称', prop: 'line_name', width: 140, tooltip: true },
  { key: 'mo_count', label: '加工单数', prop: 'mo_count', width: 96, align: 'right' },
  { key: 'hint', label: '说明', width: 140 },
]
const colMeta = Object.fromEntries(COL_DEFS.map((c) => [c.key, c])) as Record<string, ColDef>
const DEFAULT_ORDER = COL_DEFS.map((c) => c.key)
const DEFAULT_WIDTHS = Object.fromEntries(COL_DEFS.map((c) => [c.key, c.width])) as Record<string, number>
const ORDER_LABELS = COL_DEFS.map((c) => ({ key: c.key, label: c.label }))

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
  tableKey: 'production.orders',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
  // 宽屏吃满：文字列用 min-width；类型/数量/操作仍固定
  flexKeys: ['line_no', 'line_name', 'hint'],
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const router = useRouter()
const route = useRoute()
const { q, syncRouteFromInput, replaceQuerySilent, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id'],
    seedFromSoId: true,
  })
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const intelMap = ref<Record<number, ObjectIntel>>({})
const loading = ref(false)
const { listKey, bumpList, refreshAfterAction } = useListRefresh()
const shortageOpen = ref(false)
const shortageLoading = ref(false)
const shortageRows = ref<ShortageLine[]>([])
const shortageMoNo = ref('')
const shortageKitPct = ref('—')
const shortageMissing = ref(0)

type PickRow = {
  material_code: string
  material_name: string
  spec?: string
  required_qty: number
  issued_qty: number
  line_side_qty: number
  remain_qty: number
  stock_qty: number
  gap_qty: number
  suggest_qty: number
  pick_qty: number
  mount_group: string
  mount_group_label: string
}
type PickGroup = { key: string; label: string; remain_count: number; short_count: number; line_count: number }
const pickOpen = ref(false)
const pickLoading = ref(false)
const pickSaving = ref(false)
const pickMoId = ref(0)
const pickMoNo = ref('')
const pickPcba = ref('')
const pickMoQty = ref(0)
const pickLabel = ref('')
const pickShortCount = ref(0)
const pickRemainCount = ref(0)
const pickLockCovers = ref(false)
const pickRows = ref<PickRow[]>([])
const pickGroups = ref<PickGroup[]>([])
const pickGroupTab = ref('SMT')
const pickGroupLabel = computed(() => {
  const hit = pickGroups.value.find((g) => g.key === pickGroupTab.value)
  return hit?.label || pickGroupTab.value || ''
})
const pickVisibleRows = computed(() => {
  const tab = pickGroupTab.value
  const rows = !tab
    ? pickRows.value
    : pickRows.value.filter((r) => (r.mount_group || 'OTHER') === tab)
  // 线边已够 / 已领齐的行未领=0，不占领料表
  return rows.filter((r) => Number(r.remain_qty) > 1e-9)
})
const pickCanConfirm = computed(
  () => pickVisibleRows.value.some((r) => Number(r.pick_qty) > 0) && !pickLoading.value && !pickSaving.value,
)
const fusionOpen = ref(false)
const fusionMoId = ref(0)
const fusionTitle = ref('全链路')

function openFusion(mo: Mo) {
  fusionMoId.value = mo.id
  fusionTitle.value = `全链路 · ${mo.mo_no || mo.id}`
  fusionOpen.value = true
}
const saving = ref(false)
const { page, pageSize } = usePersistedPager({ key: 'prd.orders', defaultPageSize: 50 })
const total = ref(0)
const rows = ref<Mo[]>([])
const lineBoard = ref<MoWorkLineBoard | null>(null)
const lineTypeTab = ref('')
const showAllLines = ref(false)
const deletingLine = ref('')
const lineEditOpen = ref(false)
const lineEditSaving = ref(false)
const lineEditHasMos = ref(false)
const lineEditForm = reactive({
  line_no: '',
  new_line_no: '',
  line_name: '',
  type: '',
})
const open = ref(false)
const planOpen = ref(false)
const planId = ref(1)
const codeOpen = ref(false)
const codeLoading = ref(false)
const codeQ = ref('')
const codeStation = ref('')
const codePage = ref(1)
const codePageSize = 200
const codeMo = ref<Mo | null>(null)
const codeRows = ref<Array<{ barcode: string; pcba: string; work_order: string; station?: string; station_label?: string }>>([])
const codeTruncated = ref(false)
const codeRuleMeta = ref('')
const form = reactive({ material_code: '', material_name: '', qty: 1, bom_model_id: undefined as number | undefined })

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  released: '已下达',
  issuing: '领料中',
  in_process: '生产中',
  qa: 'QA中',
  fg_done: '已入库',
  closed: '已结案',
  void: '作废' }

function statusLabel(status: string) {
  return STATUS_LABEL[status] || status
}

function riskLabel(level?: string) {
  if (level === 'critical') return '紧急'
  if (level === 'warning') return '关注'
  if (level === 'info') return '提示'
  return '—'
}

function stuckLabel(code?: string | number) {
  const c = String(code || '')
  if (c === 'wait_pick') return '待领料'
  if (c === 'no_scan') return '停滞'
  if (c === 'wait_fg') return '待入库'
  if (c === 'no_mo') return '未开单'
  return ''
}

function kitLabel(summary: { ai_kit_ratio?: number | string; ai_kit_missing_count?: number | string }) {
  const ratio = Number(summary.ai_kit_ratio)
  if (!Number.isFinite(ratio)) return '—'
  const pct = Math.round(ratio * 100)
  const miss = Number(summary.ai_kit_missing_count || 0)
  if (miss > 0) return `${pct}%·缺${miss}`
  return `${pct}%`
}

type LineRow = MoWorkLineOption & { line_key: string }

const lineMoCache = ref<Record<string, Mo[]>>({})
const lineMoLoading = ref<Record<string, boolean>>({})
const expandedLineKeys = ref<string[]>([])
/** 同一线体子表只允许一条在途请求，杜绝展开事件叠刷 */
const lineMoInflight = new Map<string, Promise<void>>()
let lineMosQueryToken = ''

function currentLineMosQueryToken() {
  return `${q.value.trim()}|${routeSoId.value || ''}`
}

function setExpandedLineKeys(keys: string[]) {
  const prev = expandedLineKeys.value
  if (prev.length === keys.length && prev.every((k, i) => k === keys[i])) return
  expandedLineKeys.value = keys
}

const lineRows = computed<LineRow[]>(() => {
  const b = lineBoard.value
  if (!b) return []
  let lines: MoWorkLineOption[] = []
  if (lineTypeTab.value === 'SMT') lines = b.smt_lines || []
  else if (lineTypeTab.value === 'DIP') lines = b.dip_lines || []
  else lines = b.lines || []
  const searching = !!q.value.trim()
  const needMo = searching || !showAllLines.value
  let out: LineRow[] = lines
    .filter((l) => !needMo || (l.mo_count || 0) > 0)
    .map((l) => ({ ...l, line_key: l.line_no }))
  if (!lineTypeTab.value) {
    const ua = b.unassigned || 0
    if (!needMo || ua > 0) {
      out.push({
        line_key: 'unassigned',
        line_no: 'unassigned',
        line_name: '未排线',
        type: 'UNASSIGNED',
        type_label: '未排',
        label: '未排线',
        mo_count: ua,
      })
    }
  }
  return out
})

const emptyHint = computed(() => {
  if (q.value.trim()) return `未找到 PCBA/单号匹配「${q.value.trim()}」的加工单`
  if (!showAllLines.value) return '暂无生产制令单（工单已清空；勾选「显示全部线体」可维护 SMT/DIP 线）'
  return '暂无线体主数据，请先同步 MRS 线体'
})

async function loadLineMos(lineKey: string, force = false, quiet = false) {
  if (!lineKey) return
  if (!force && lineMoCache.value[lineKey]) return
  const existing = lineMoInflight.get(lineKey)
  if (existing) {
    await existing
    if (!force || lineMoCache.value[lineKey]) return
  }
  const token = currentLineMosQueryToken()
  const run = (async () => {
    if (!quiet) lineMoLoading.value = { ...lineMoLoading.value, [lineKey]: true }
    try {
      const res = await fetchMos({
        q: q.value || undefined,
        so_id: routeSoId.value,
        work_line: lineKey,
        page: 1,
        page_size: 100,
      })
      // 查询条件已变：丢弃过期结果，避免旧请求回来又点亮转圈
      if (token !== currentLineMosQueryToken()) return
      lineMoCache.value = { ...lineMoCache.value, [lineKey]: res.items || [] }
      const ids = (res.items || []).slice(0, 20).map((r) => r.id)
      if (ids.length) {
        void fetchMoIntelBatch(ids)
          .then((intelRes) => {
            const next = { ...intelMap.value }
            for (const [k, v] of Object.entries(intelRes.items || {})) {
              const id = Number(k)
              if (id && v) next[id] = v
            }
            intelMap.value = next
          })
          .catch(() => {})
      }
    } catch (e) {
      if (!quiet && token === currentLineMosQueryToken()) {
        ElMessage.error(e instanceof Error ? e.message : '加载线体加工单失败')
        lineMoCache.value = { ...lineMoCache.value, [lineKey]: [] }
      }
    } finally {
      if (!quiet) lineMoLoading.value = { ...lineMoLoading.value, [lineKey]: false }
    }
  })()
  lineMoInflight.set(lineKey, run)
  try {
    await run
  } finally {
    if (lineMoInflight.get(lineKey) === run) lineMoInflight.delete(lineKey)
  }
}

function onLineExpand(row: LineRow, expanded: LineRow[]) {
  const keys = expanded.map((r) => r.line_key)
  setExpandedLineKeys(keys)
  const open = keys.includes(row.line_key)
  // 已有缓存或在途时不再打：挡住 expand-row-keys 受控回写触发的叠刷
  if (open) void loadLineMos(row.line_key, false)
}

function openEditLine(row: LineRow) {
  if (row.line_no === 'unassigned') return
  lineEditForm.line_no = row.line_no
  lineEditForm.new_line_no = row.line_no
  lineEditForm.line_name = row.line_name || ''
  lineEditForm.type = row.type || ''
  lineEditHasMos.value = (row.mo_count || 0) > 0
  lineEditOpen.value = true
}

async function onSaveLineEdit() {
  const oldNo = (lineEditForm.line_no || '').trim()
  const newNo = (lineEditForm.new_line_no || '').trim()
  if (!oldNo) return
  if (!newNo) {
    ElMessage.warning('请填写线体编号')
    return
  }
  lineEditSaving.value = true
  try {
    await updateMoWorkLine({
      line_no: oldNo,
      new_line_no: newNo,
      line_name: lineEditForm.line_name,
      type: lineEditForm.type,
    })
    ElMessage.success('线体已保存')
    lineEditOpen.value = false
    if (oldNo !== newNo && lineMoCache.value[oldNo]) {
      delete lineMoCache.value[oldNo]
    }
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    lineEditSaving.value = false
  }
}

async function onDeleteLine(row: LineRow) {
  if (row.line_no === 'unassigned') return
  if ((row.mo_count || 0) > 0) {
    ElMessage.warning('该线体仍有加工单，请先作废或改排后再删除')
    return
  }
  try {
    await ElMessageBox.confirm(
      `删除线体 ${row.line_no}（${row.line_name || ''}）？\n删除后不再出现在加工单/下达线体列表（可从 MRS 主数据恢复）。`,
      '删除线体',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  deletingLine.value = row.line_no
  try {
    await deleteMoWorkLine(row.line_no)
    ElMessage.success(`已删除线体 ${row.line_no}`)
    delete lineMoCache.value[row.line_key]
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  } finally {
    deletingLine.value = ''
  }
}

async function openShortage(row: { id: number; mo_no?: string }) {
  shortageOpen.value = true
  shortageLoading.value = true
  shortageRows.value = []
  shortageMoNo.value = row.mo_no || String(row.id)
  shortageKitPct.value = '—'
  shortageMissing.value = 0
  try {
    const res = await fetchMoShortage(row.id)
    shortageRows.value = res.items || []
    shortageMoNo.value = res.mo_no || shortageMoNo.value
    const ratio = Number(res.ai_kit_ratio)
    shortageKitPct.value = Number.isFinite(ratio) ? `${Math.round(ratio * 100)}%` : '—'
    shortageMissing.value = Number(res.ai_kit_missing_count || 0)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '缺料明细加载失败')
    shortageOpen.value = false
  } finally {
    shortageLoading.value = false
  }
}

/** 合并并发 load，避免深链/watch/挂载叠在一起一直转圈 */
let loadBoardSeq = 0
let loadBoardInflight: Promise<void> | null = null

async function loadBoard(opts?: { quiet?: boolean; skipFocus?: boolean }) {
  const quiet = !!opts?.quiet && !!lineBoard.value
  const skipFocus = !!opts?.skipFocus
  const seq = ++loadBoardSeq
  const run = async () => {
    await ensureInitialSeed()
    if (seq !== loadBoardSeq) return
    if (!quiet) loading.value = true
    try {
      const boardRes = await fetchMoWorkLineBoard({
        q: q.value || undefined,
        so_id: routeSoId.value,
      })
      if (seq !== loadBoardSeq) return
      lineBoard.value = boardRes
      total.value = Number(boardRes.total_mo || 0)
      const nextToken = currentLineMosQueryToken()
      const queryChanged = nextToken !== lineMosQueryToken
      lineMosQueryToken = nextToken
      const opened = quiet
        ? expandedLineKeys.value.filter((k) => lineMoCache.value[k])
        : [...expandedLineKeys.value]
      // 仅查询条件变化才清空子表缓存；否则保留，避免展开行被反复强制重拉
      if (!quiet && queryChanged) {
        lineMoCache.value = {}
        lineMoInflight.clear()
      }
      for (const key of opened) {
        void loadLineMos(key, queryChanged, quiet)
      }
      // 领料深链：只开窗；普通 mo 定位：只展开。禁止再写搜索框 q
      if (!quiet && !skipFocus) {
        if (wantPickFromRoute()) void openPickFromRoute()
        else void focusMoLocateOnly()
      }
    } catch (e) {
      if (!quiet && seq === loadBoardSeq) {
        ElMessage.error(e instanceof Error ? e.message : '加载失败')
      }
    } finally {
      if (!quiet && seq === loadBoardSeq) loading.value = false
    }
  }
  // 非静默请求互相合并；静默可跟在当前请求后
  if (!quiet && loadBoardInflight) {
    await loadBoardInflight
    if (seq !== loadBoardSeq) return
  }
  const p = run().finally(() => {
    if (loadBoardInflight === p) loadBoardInflight = null
  })
  if (!quiet) loadBoardInflight = p
  await p
}

async function load(opts?: { quiet?: boolean }) {
  await loadBoard(opts)
}

async function onSearch() {
  page.value = 1
  lineMoCache.value = {}
  lineMoInflight.clear()
  lineMosQueryToken = ''
  await syncRouteFromInput()
  void load()
}

async function onClearSearch() {
  q.value = ''
  page.value = 1
  lineMoCache.value = {}
  lineMoInflight.clear()
  lineMosQueryToken = ''
  await syncRouteFromInput()
  void load()
}

function onPageSizeChange() {
  page.value = 1
  void load()
}

async function onSave() {
  saving.value = true
  try {
    await createMo({ ...form })
    ElMessage.success('已建生产单')
    open.value = false
    await refreshAfterAction(load)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    saving.value = false
  }
}

async function onStatus(row: Mo, status: string) {
  try {
    await setMoStatus(row.id, status)
    ElMessage.success(`已 → ${statusLabel(status)}`)
    bumpList()
    await refreshAfterAction(load)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onVoid(row: Mo) {
  try {
    await ElMessageBox.confirm(
      `作废加工单 ${row.mo_no}？作废后若来自排产计划，该计划行可重新下推一张加工单。`,
      '作废加工单',
      { type: 'warning', confirmButtonText: '作废', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  await onStatus(row, 'void')
}

async function onFromPlan() {
  saving.value = true
  try {
    const r = await createMoFromPlan(planId.value)
    ElMessage.success(`下推 ${r.items?.length || 0} 张`)
    planOpen.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    saving.value = false
  }
}

const codeTitle = computed(() => {
  const mo = codeMo.value
  if (!mo) return '全部编码'
  return `工单 ${mo.mo_no} 全部编码`
})

const codeStationOptions = computed(() => {
  const order = ['未生产', 'SMT AOI', '成型', '插件', '插件AOI', '炉后AOI', '后焊', 'ICT', '烧录', 'ATE', '三防', '组装', '整机测试', '包装']
  const present = new Set(codeRows.value.map((r) => r.station_label || '未生产'))
  return order.filter((name) => present.has(name))
})

const filteredCodes = computed(() => {
  const needle = codeQ.value.trim().toUpperCase()
  const station = codeStation.value
  return codeRows.value.filter((r) => {
    if (station && (r.station_label || '未生产') !== station) return false
    if (needle && !r.barcode.toUpperCase().includes(needle)) return false
    return true
  })
})

const pagedCodes = computed(() => {
  const start = (codePage.value - 1) * codePageSize
  return filteredCodes.value.slice(start, start + codePageSize)
})

function codeIndex(index: number) {
  return (codePage.value - 1) * codePageSize + index + 1
}

watch([codeQ, codeStation], () => {
  codePage.value = 1
})

async function openRuleCodes(row: Mo) {
  codeMo.value = row
  codeQ.value = ''
  codeStation.value = ''
  codePage.value = 1
  codeRows.value = []
  codeTruncated.value = false
  codeRuleMeta.value = ''
  codeOpen.value = true
  codeLoading.value = true
  try {
    const data = await fetchMoRuleCodes(row.id)
    codeRows.value = data.items || []
    codeTruncated.value = !!data.truncated
    const day = data.day || ''
    const from = data.seq_from
    const to = data.seq_to
    const suf = data.suffix ? `-${data.suffix}` : ''
    if (day && from != null && to != null) {
      codeRuleMeta.value = `规则分配：${data.pcba || ''} ${day}${String(from).padStart(4, '0')}${suf} ～ ${day}${String(to).padStart(4, '0')}${suf}（共 ${data.total_qty || codeRows.value.length} 张）`
    } else if (data.rule) {
      codeRuleMeta.value = data.rule
    }
    if (data.fresh) {
      ElMessage.success('已按规则分配编码，可导出给工程打印')
    } else if (data.truncated) {
      ElMessage.warning('编码太多，这里只列出前 20000 张，导出也是这一部分')
    } else if (!codeRows.value.length) {
      ElMessage.warning('无法生成编码（请检查料号与数量）')
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载编码失败')
  } finally {
    codeLoading.value = false
  }
}

function exportRuleCodes() {
  if (!filteredCodes.value.length) {
    ElMessage.warning('没有可导出的编码')
    return
  }
  const mo = codeMo.value?.mo_no || '加工单'
  downloadExcel(
    `${mo}-工程打印编码.xls`,
    ['编码', '工序位置', '料号', '加工单'],
    filteredCodes.value.map((r) => [r.barcode, r.station_label || '未生产', r.pcba, r.work_order]),
    '工程打印编码',
  )
}

function inboundReceiptNo(moNo: string) {
  const day = new Date().toISOString().slice(0, 10).replace(/-/g, '')
  const mo = (moNo || 'MO').replace(/[\\/:*?"<>|\s]+/g, '_')
  return `RK${day}-${mo}`
}

/** 与物料入库导入模板同一套表头：入库号 / 物料编码 / 数量 / 品名 / 规格 / 条码号 / 备注 */
const INBOUND_IMPORT_HEADERS = ['入库号', '物料编码', '数量', '品名', '规格', '条码号', '备注'] as const

function exportInboundImportFormat(
  filename: string,
  receiptNo: string,
  rows: Array<{
    material_code: string
    material_name?: string
    spec?: string
    qty: number
    remark?: string
  }>,
) {
  const data = rows.filter((r) => (r.material_code || '').trim() && Number(r.qty) > 0)
  if (!data.length) {
    ElMessage.warning('没有可导出的数量（缺口/未领为 0）')
    return
  }
  downloadExcel(
    filename,
    [...INBOUND_IMPORT_HEADERS],
    data.map((r) => [
      receiptNo,
      (r.material_code || '').trim(),
      Number(r.qty) || 0,
      r.material_name || '',
      r.spec || '',
      '',
      r.remark || '',
    ]),
    '来料导入',
  )
  ElMessage.success(`已导出 ${data.length} 行（与物料入库导入格式一致），可直接导入入库`)
}

function exportPickLines() {
  if (pickLoading.value) {
    ElMessage.warning('明细加载中，请稍候')
    return
  }
  const rows = pickVisibleRows.value
  if (!rows.length) {
    ElMessage.warning(`没有可导出的${pickGroupLabel.value || ''}明细`)
    return
  }
  try {
    const mo = (pickMoNo.value || '加工单').replace(/[\\/:*?"<>|]+/g, '_')
    const tag = (pickGroupTab.value || '来料').replace(/[\\/:*?"<>|]+/g, '_')
    const receiptNo = inboundReceiptNo(mo)
    // 优先导「缺口」供入库补料；无缺口则导「未领」
    const mapped = rows.map((r) => {
      const gap = Number(r.gap_qty) || 0
      const remain = Number(r.remain_qty) || 0
      const qty = gap > 1e-9 ? gap : remain
      return {
        material_code: r.material_code,
        material_name: r.material_name || '',
        spec: r.spec || '',
        qty,
        remark: gap > 1e-9 ? `缺口${gap}` : remain > 1e-9 ? `未领${remain}` : '',
      }
    })
    exportInboundImportFormat(`${mo}-${tag}-导入.xls`, receiptNo, mapped)
    ElMessage.success(`已导出 ${mapped.length} 行（${pickGroupLabel.value || '本工艺'}）`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  }
}

function exportShortageLines() {
  if (shortageLoading.value) {
    ElMessage.warning('明细加载中，请稍候')
    return
  }
  if (!shortageRows.value.length) {
    ElMessage.warning('没有可导出的缺料行')
    return
  }
  try {
    const mo = (shortageMoNo.value || '加工单').replace(/[\\/:*?"<>|]+/g, '_')
    const receiptNo = inboundReceiptNo(mo)
    exportInboundImportFormat(
      `${mo}-缺料来料导入.xls`,
      receiptNo,
      shortageRows.value.map((r) => ({
        material_code: r.material_code || '',
        material_name: r.material_name || '',
        spec: (r as { spec?: string }).spec || '',
        qty: Number(r.gap_qty) || 0,
        remark: `缺口${Number(r.gap_qty) || 0}`,
      })),
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  }
}

function fillPickSuggest() {
  for (const r of pickVisibleRows.value) {
    r.pick_qty = Number(r.suggest_qty) || 0
  }
}

function clearPickQty() {
  for (const r of pickVisibleRows.value) {
    r.pick_qty = 0
  }
}

watch(pickGroupTab, (tab, prev) => {
  if (!pickOpen.value || !tab || tab === prev) return
  for (const r of pickRows.value) {
    if (r.mount_group === tab) {
      if (!(Number(r.pick_qty) > 0)) r.pick_qty = Number(r.suggest_qty) || 0
    } else {
      r.pick_qty = 0
    }
  }
})

function isMoPickDone(mo: Mo) {
  const lab = String(mo.components_label || '').trim()
  if (lab === '已领齐' || lab === '线边已够' || lab === '无需发料') return true
  const qty = Number(mo.qty) || 0
  const issued = Number(mo.issued_sets) || 0
  // 发料套已满也不再显示仓库发料
  if (qty > 0 && issued + 1e-9 >= qty) return true
  return false
}

function moPickDoneLabel(mo: Mo) {
  const lab = String(mo.components_label || '').trim()
  if (lab === '线边已够') return '线边已够'
  return '已领齐'
}

function moPickButtonLabel(mo: Mo) {
  const lab = String(mo.components_label || '').trim()
  if (lab === '部分已领') return '继续领料'
  return '仓库发料'
}

async function onIssue(row: Mo) {
  pickOpen.value = true
  pickLoading.value = true
  pickSaving.value = false
  pickMoId.value = row.id
  pickMoNo.value = row.mo_no || String(row.id)
  pickPcba.value = [row.material_code, row.material_name].filter(Boolean).join(' ')
  pickMoQty.value = Number(row.qty) || 0
  pickLabel.value = row.components_label || ''
  pickShortCount.value = 0
  pickRemainCount.value = 0
  pickLockCovers.value = false
  pickRows.value = []
  pickGroups.value = []
  pickGroupTab.value = 'SMT'
  try {
    const [res, fusion] = await Promise.all([
      fetchMoPickPreview(row.id),
      fetchMoFusion(row.id).catch(() => null),
    ])
    pickLockCovers.value = Boolean(fusion?.material?.lock_covers_stock)
    pickMoNo.value = res.mo_no || pickMoNo.value
    pickPcba.value = [res.material_code, res.material_name].filter(Boolean).join(' ') || pickPcba.value
    pickMoQty.value = Number(res.qty) || pickMoQty.value
    pickLabel.value = res.components_label || pickLabel.value
    pickShortCount.value = Number(res.short_count || 0)
    pickRemainCount.value = Number(res.remain_line_count || 0)
    // 线边已够 / 已领齐：不要打开「缺料」表误导操作，直接提示关闭
    if (!pickRemainCount.value) {
      pickOpen.value = false
      ElMessage.success(
        pickLabel.value === '线边已够'
          ? '线边仓已够本单计划，无需再发料。请到订单进度过站生产。'
          : '已领齐，没有可发数量。',
      )
      row.components_label = pickLabel.value || row.components_label
      return
    }
    const groups = (res.groups || []).filter(
      (g) => Number(g.line_count) > 0 && Number(g.remain_count) > 0,
    )
    pickGroups.value = groups.map((g) => ({
      key: g.key,
      label: g.label,
      remain_count: Number(g.remain_count) || 0,
      short_count: Number(g.short_count) || 0,
      line_count: Number(g.line_count) || 0,
    }))
    const prefer =
      pickGroups.value.find((g) => g.remain_count > 0)?.key ||
      pickGroups.value[0]?.key ||
      'SMT'
    pickGroupTab.value = prefer
    // 只保留仍需从仓库发的行，不把线边已够的料列成「缺料」
    pickRows.value = (res.items || [])
      .filter((it) => Number(it.remain_qty) > 1e-9)
      .map((it) => ({
        material_code: it.material_code,
        material_name: it.material_name || '',
        spec: it.spec || '',
        required_qty: Number(it.required_qty) || 0,
        issued_qty: Number(it.issued_qty) || 0,
        line_side_qty: Number(it.line_side_qty) || 0,
        remain_qty: Number(it.remain_qty) || 0,
        stock_qty: Number(it.stock_qty) || 0,
        gap_qty: Number(it.gap_qty) || 0,
        suggest_qty: Number(it.suggest_qty) || 0,
        pick_qty: Number(it.suggest_qty) || 0,
        mount_group: it.mount_group || 'OTHER',
        mount_group_label: it.mount_group_label || it.mount_group || '其他',
      }))
    for (const r of pickRows.value) {
      if (r.mount_group !== pickGroupTab.value) r.pick_qty = 0
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '发料明细加载失败')
    pickOpen.value = false
  } finally {
    pickLoading.value = false
  }
}

async function confirmPick() {
  const moId = pickMoId.value
  if (!moId) return
  const group = pickGroupTab.value || ''
  const lines = pickVisibleRows.value
    .filter((r) => Number(r.pick_qty) > 0)
    .map((r) => ({
      material_code: r.material_code,
      material_name: r.material_name || '',
      qty: Number(r.pick_qty),
    }))
  if (!lines.length) {
    ElMessage.warning(`请填写${pickGroupLabel.value || ''}本次领料数量`)
    return
  }
  if (!pickLockCovers.value) {
    const overStock = pickVisibleRows.value.filter(
      (r) => Number(r.pick_qty) > Number(r.stock_qty) + 1e-9 && Number(r.pick_qty) > 0,
    )
    if (overStock.length) {
      try {
        await ElMessageBox.confirm(
          `${overStock.length} 项本次领料大于库存，确认后将因库存不足失败。是否仍继续？`,
          '库存不足提示',
          { type: 'warning', confirmButtonText: '继续', cancelButtonText: '返回修改' },
        )
      } catch {
        return
      }
    }
  }
  pickSaving.value = true
  try {
    const doc = await createMaterialDoc({
      mo_id: moId,
      kind: 'issue',
      from_bom: false,
      mount_group: group || undefined,
      remark: `${pickGroupLabel.value || group}领料`,
      lines,
    })
    const posted = await confirmMaterialDoc(doc.id)
    ElMessage.success(`${pickGroupLabel.value || ''}领料已确认 ${doc.doc_no}`)
    // 刷新预览，看是否还有别的工艺未领
    try {
      const res = await fetchMoPickPreview(moId)
      pickRemainCount.value = Number(res.remain_line_count || 0)
      pickShortCount.value = Number(res.short_count || 0)
      pickGroups.value = (res.groups || [])
        .filter((g) => Number(g.line_count) > 0)
        .map((g) => ({
          key: g.key,
          label: g.label,
          remain_count: Number(g.remain_count) || 0,
          short_count: Number(g.short_count) || 0,
          line_count: Number(g.line_count) || 0,
        }))
      pickLabel.value = res.components_label || pickLabel.value
      pickRows.value = (res.items || []).map((it) => ({
        material_code: it.material_code,
        material_name: it.material_name || '',
        spec: it.spec || '',
        required_qty: Number(it.required_qty) || 0,
        issued_qty: Number(it.issued_qty) || 0,
        line_side_qty: Number(it.line_side_qty) || 0,
        remain_qty: Number(it.remain_qty) || 0,
        stock_qty: Number(it.stock_qty) || 0,
        gap_qty: Number(it.gap_qty) || 0,
        suggest_qty: Number(it.suggest_qty) || 0,
        pick_qty: 0,
        mount_group: it.mount_group || 'OTHER',
        mount_group_label: it.mount_group_label || it.mount_group || '其他',
      }))
      const still = pickGroups.value.find((g) => g.key !== group && g.remain_count > 0)
      if (still) {
        pickGroupTab.value = still.key
        for (const r of pickRows.value) {
          if (r.mount_group === still.key) r.pick_qty = Number(r.suggest_qty) || 0
        }
        ElMessage.info(`请继续确认「${still.label}」领料`)
        await load()
        return
      }
    } catch {
      /* 刷新失败则关闭 */
    }
    pickOpen.value = false
    await load()
    try {
      await ElMessageBox.confirm(
        '领料完成。下一步：到订单进度展开订单，点工位扫码过站。',
        '下一步',
        { type: 'success', confirmButtonText: '去订单进度', cancelButtonText: '稍后' },
      )
      const soId = posted.source_so_id || routeSoId.value
      const rawNext = (posted.next_path || '').trim()
      let next =
        rawNext && soId && !rawNext.includes('so_id=')
          ? rawNext + (rawNext.includes('?') ? '&' : '?') + `so_id=${soId}`
          : rawNext
      // 工序扫码不再独立入口：旧 floor/stations 无工序时改回订单进度
      if (next.includes('/production/floor') || /\/production\/stations\/?(\?|$)/.test(next.split('&')[0])) {
        const hasStation = /[?&]station=/.test(next)
        if (!hasStation) {
          const qq = encodeURIComponent(posted.mo_no || pickMoNo.value || q.value || '')
          const parts = [qq ? `q=${qq}` : '', soId ? `so_id=${soId}` : ''].filter(Boolean)
          next = parts.length ? `/orders?${parts.join('&')}` : '/orders'
        }
      }
      if (next) {
        await router.push(next)
      } else {
        const qq = encodeURIComponent(posted.mo_no || pickMoNo.value || q.value || '')
        const parts = [
          qq ? `q=${qq}` : '',
          soId ? `so_id=${soId}` : '',
        ].filter(Boolean)
        await router.push(parts.length ? `/orders?${parts.join('&')}` : '/orders')
      }
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '领料失败')
  } finally {
    pickSaving.value = false
  }
}

async function onQa(row: Mo) {
  try {
    const remain = Math.max(0, Number(row.qty || 0) - Number(row.fg_qty || 0))
    if (remain <= 0) {
      ElMessage.warning('已全部入库，无需再建 QA')
      return
    }
    const { value } = await ElMessageBox.prompt(
      `本批送检数量（未入库余量 ${remain}）`,
      '分批建 QA',
      {
        confirmButtonText: '建QA',
        cancelButtonText: '取消',
        inputValue: String(remain),
        inputPattern: /^\d+(\.\d+)?$/,
        inputErrorMessage: '请输入有效数量' },
    )
    const qty = Number(value)
    if (!(qty > 0) || qty > remain + 1e-6) {
      ElMessage.error(`数量须在 0～${remain} 之间`)
      return
    }
    const qa = await createQaFromMo(row.id, qty)
    ElMessage.success(`已建 QA ${qa.qa_no}（本批 ${qty}）`)
    try {
      await ElMessageBox.confirm('QA 单已生成。下一步：去判定合格数。', '下一步', {
        type: 'success',
        confirmButtonText: '去判定',
        cancelButtonText: '稍后',
      })
    } catch {
      /* 稍后仍定位到单据 */
    }
    const soId = row.source_so_id || qa.source_so_id
    const parts = [
      `id=${qa.id}`,
      `q=${encodeURIComponent(qa.qa_no || row.mo_no || '')}`,
      soId ? `so_id=${soId}` : '',
    ].filter(Boolean)
    await router.push(`/production/qa?${parts.join('&')}`)
  } catch (e) {
    if (e === 'cancel' || (e as { action?: string })?.action === 'cancel') return
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

function exportExcel() {
  const exportRows = Object.values(lineMoCache.value).flat()
  if (!exportRows.length) {
    ElMessage.warning('请先展开线体后再导出，或暂无线体加工单')
    return
  }
  const data: (string | number)[][] = []
  for (const row of exportRows) {
    const lines = row.components || []
    if (!lines.length) {
      data.push([
        row.mo_no,
        row.material_code,
        row.material_name || '',
        row.spec || '',
        row.qty,
        statusLabel(row.status),
        row.issued_sets ?? 0,
        row.qa_pass_qty ?? 0,
        row.fg_qty ?? 0,
        row.components_label || '',
        '',
        '',
        '',
        '',
        '',
        '',
      ])
      continue
    }
    for (const line of lines) {
      data.push([
        row.mo_no,
        row.material_code,
        row.material_name || '',
        row.spec || '',
        row.qty,
        statusLabel(row.status),
        row.issued_sets ?? 0,
        row.qa_pass_qty ?? 0,
        row.fg_qty ?? 0,
        row.components_label || '',
        line.material_code,
        line.material_name || '',
        line.spec || '',
        line.required_qty,
        line.issued_qty,
        line.remain_qty,
      ])
    }
  }
  downloadExcel(
    '生产加工单',
    [
      '工单号',
      'PCBA编码',
      '名称',
      '规格',
      '数量',
      '状态',
      '发料套',
      'QA合格',
      '入库',
      '领料状态',
      '物料编码',
      '物料名称',
      '物料规格',
      '应领数',
      '已领数量',
      '未领数',
    ],
    data,
    '加工单',
  )
}

usePageReload(load, {
  busy: () =>
    expandedLineKeys.value.length > 0 ||
    open.value ||
    pickOpen.value ||
    fusionOpen.value ||
    lineEditOpen.value ||
    planOpen.value ||
    codeOpen.value ||
    shortageOpen.value,
})

function wantPickFromRoute() {
  const pick = String(route.query.pick || '').trim()
  const open = String(route.query.open || '').trim().toLowerCase()
  return pick === '1' || open === 'pick' || open === 'issue'
}

function wantFusionFromRoute() {
  const open = String(route.query.open || '').trim().toLowerCase()
  return open === 'fusion' || open === 'chain' || String(route.query.fusion || '') === '1'
}

const lastFocusedMoId = ref(0)
/** 深链定位进行中：禁止重入 */
let focusMoInflight = false
/** 领料深链处理中，防止 pick watch 与列表 load 互踢 */
let pickFromRouteInflight = false

async function clearPickQueryFlag() {
  if (!wantPickFromRoute()) return
  const next: Record<string, unknown> = { ...route.query }
  delete next.pick
  const op = String(next.open || '').toLowerCase()
  if (op === 'pick' || op === 'issue') delete next.open
  await replaceQuerySilent(next)
}

/** 仅展开定位，绝不改搜索框 q、绝不自动弹全链路 */
async function focusMoLocateOnly() {
  const id = Number(route.query.mo_id || route.query.id || 0)
  if (!(id > 0) || focusMoInflight || wantPickFromRoute()) return
  if (lastFocusedMoId.value === id && !wantFusionFromRoute()) return
  focusMoInflight = true
  try {
    const doFusion = wantFusionFromRoute() && lastFocusedMoId.value !== id
    lastFocusedMoId.value = id

    const expandOnly = async (key: string, mo: Mo) => {
      if (!expandedLineKeys.value.includes(key)) {
        setExpandedLineKeys([...expandedLineKeys.value, key])
      }
      await loadLineMos(key, false)
      if (doFusion) openFusion(mo)
    }

    for (const [key, list] of Object.entries(lineMoCache.value)) {
      const hit = list.find((r) => r.id === id)
      if (hit) {
        await expandOnly(key, hit)
        return
      }
    }

    let mo: Mo
    try {
      mo = await fetchMo(id)
    } catch {
      return
    }

    const available = new Set(lineRows.value.map((r) => r.line_key))
    const candidates = [
      (mo.work_line_smt || '').trim(),
      (mo.work_line || '').trim(),
      (mo.work_line_dip || '').trim(),
      'unassigned',
    ].filter(Boolean)
    const key = candidates.find((k) => available.has(k)) || candidates[0] || 'unassigned'
    await expandOnly(key, mo)
  } finally {
    focusMoInflight = false
  }
}

/** 进度/全链路点领料：只开领料窗，不改搜索、不刷列表 */
async function openPickFromRoute() {
  const id = Number(route.query.mo_id || route.query.id || 0)
  if (!(id > 0) || !wantPickFromRoute() || pickFromRouteInflight) return
  pickFromRouteInflight = true
  try {
    let mo: Mo | undefined
    for (const list of Object.values(lineMoCache.value)) {
      mo = list.find((r) => r.id === id)
      if (mo) break
    }
    if (!mo) {
      try {
        mo = await fetchMo(id)
      } catch (e) {
        ElMessage.error(e instanceof Error ? e.message : '加工单加载失败')
        await clearPickQueryFlag()
        return
      }
    }
    await onIssue(mo)
    await clearPickQueryFlag()
  } finally {
    pickFromRouteInflight = false
  }
}

// 搜索/so 变化：只刷列表，不跑领料深链
watch(
  () => [route.query.q, route.query.so_id] as const,
  async () => {
    if (isSyncingFromInput()) return
    if (wantPickFromRoute()) return
    await seedFromRoute()
    void loadBoard({ skipFocus: true })
  },
)

// mo 定位（无领料意图）
watch(
  () => [route.query.mo_id, route.query.id, route.query.fusion, route.query.open] as const,
  async () => {
    if (isSyncingFromInput() || wantPickFromRoute()) return
    void focusMoLocateOnly()
  },
)

// 领料深链：必须监听 pick；keep-alive 下再次带 pick=1 进来也要开窗
watch(
  () => [route.query.pick, route.query.open, route.query.mo_id, route.query.id] as const,
  async () => {
    if (isSyncingFromInput()) return
    if (!wantPickFromRoute()) return
    await openPickFromRoute()
  },
  { flush: 'post' },
)
</script>

<style scoped>
.mo-line-filter {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin: 8px 10px 6px;
}
.mo-line-hint {
  font-size: 12px;
  color: var(--erp-text-muted);
}
.mo-line-table {
  width: 100%;
  margin: 0;
}
/* 防止 100% 宽 + 外边距把 kgw-table-wrap 撑出横向滚动条 */
.mo-line-table :deep(.el-table__inner-wrapper),
.mo-line-table :deep(.el-table__header),
.mo-line-table :deep(.el-table__body) {
  width: 100% !important;
}
.mo-expand {
  padding: 8px 12px 12px 40px;
  background: #fafafa;
}
.mo-expand-title {
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--erp-text);
  display: flex;
  gap: 8px;
  align-items: center;
}
.mo-expand-title .muted,
.muted {
  color: var(--erp-text-muted);
  font-size: 12px;
}
.lv-critical {
  color: #c45656;
}
.lv-warning {
  color: #b88230;
}
.lv-info {
  color: #909399;
}
.mo-lines {
  padding: 8px 12px 12px 48px;
  background: #fafafa;
}
.mo-lines-title {
  margin-bottom: 6px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.mo-lines-empty {
  font-size: 12px;
  color: var(--erp-text-muted);
}
.mo-pick-done {
  display: inline-block;
  margin: 0 4px;
  font-size: 12px;
  color: var(--el-color-success);
  cursor: default;
  user-select: none;
}
.code-tip {
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.code-meta {
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--erp-text);
}
.code-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.code-count {
  font-size: 12px;
  color: var(--erp-text-muted);
}
.code-page {
  display: flex;
  justify-content: flex-end;
  margin-top: 8px;
}
</style>
