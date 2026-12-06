<template>
  <KgwListPage
    v-model:keyword="q"
    :loading="loading"
    :total="filteredGroups.length"
    search-placeholder="单号/工单/PCBA/料号/名称"
    :show-search="true"
    @refresh="() => load({ ensure: true })"
    @search="onSearch"
    @clear="onClearSearch"
  >
    <template #extra-actions>
      <span class="hint">跟生产指挥台节拍发料：已排日计划/今日优先/加急在前。审核 → 扫码发出 → 入线边；车间领用在「订单进度」。</span>
      <el-tag v-if="beatTodayCount" type="danger" size="small" effect="plain">今日优先 {{ beatTodayCount }}</el-tag>
      <el-tag v-if="beatPlannedCount" type="success" size="small" effect="plain">已排 {{ beatPlannedCount }}</el-tag>
      <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
        列设置
      </el-button>
      <el-checkbox v-model="onlyTodayBeat" size="small">仅今日优先</el-checkbox>
      <el-checkbox v-model="showConfirmed" size="small" @change="load">含已入线边</el-checkbox>
      <el-button size="small" type="success" plain @click="goScanNext()">下一步：扫码发出</el-button>
      <el-button size="small" @click="goLineSide">线边仓</el-button>
      <el-button size="small" @click="goMaterialInbound">物料入库</el-button>
      <el-button size="small" @click="goPurchasePlan">采购计划</el-button>
    </template>

    <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
    <el-alert
      v-if="beatAlertOpenMo > 0"
      type="warning"
      :closable="false"
      show-icon
      class="mat-beat-alert"
      :title="`指挥台今日优先：${beatAlertOpenMo} 单待发/待调拨（${beatAlertOpenDoc} 张），请优先审核/发出（不自动过账）`"
    />
    <el-table
      v-loading="loading"
      :data="filteredGroups"
      border
      stripe
      size="small"
      height="100%"
      highlight-current-row
      row-key="key"
      :expand-row-keys="expandedKeys"
      :row-class-name="beatRowClass"
      @expand-change="onExpandChange"
    >
      <el-table-column type="expand" width="46">
        <template #default="{ row }">
          <div class="mat-expand">
            <div class="mat-order-bar">
              <el-tag
                v-if="row.pmc_beat_label"
                :type="row.pmc_beat_plan_today > 0 ? 'danger' : row.pmc_beat_planned ? 'success' : 'info'"
                size="small"
                effect="dark"
              >
                {{ beatText(row) }}
              </el-tag>
              <span>销售单 {{ row.source_so_no || '—' }}</span>
              <span>客户 {{ row.customer_name || row.customer_code || '—' }}</span>
              <span v-if="row.external_po_no">客户PO {{ row.external_po_no }}</span>
              <span>成品 {{ row.pcba_code || '—' }} {{ row.pcba_name || '' }}</span>
              <span>工单数 {{ row.mo_qty ?? '—' }} {{ row.mo_unit || '' }}</span>
              <span v-if="row.delivery_date || row.mo_due_date">交期 {{ row.delivery_date || row.mo_due_date }}</span>
            </div>
            <div class="mat-expand-title">
              工艺段发料单
              <span class="muted">同工单按 SMT / DIP / 组装 / 其他分仓；每段进行中仅一张</span>
            </div>
            <el-table :data="row.docs" border size="small" max-height="480">
              <el-table-column prop="doc_no" label="发料单号" width="140" show-overflow-tooltip />
              <el-table-column label="工艺段" width="88">
                <template #default="{ row: doc }">{{ doc.mount_group_label || '整BOM' }}</template>
              </el-table-column>
              <el-table-column label="目标线边仓" width="110" show-overflow-tooltip>
                <template #default="{ row: doc }">{{ doc.line_wh_name || lineWhByGroup(doc) || '—' }}</template>
              </el-table-column>
              <el-table-column label="物料行" width="72" align="right">
                <template #default="{ row: doc }">{{ doc.line_count ?? (doc.lines || []).length }}</template>
              </el-table-column>
              <el-table-column label="类型" width="120" show-overflow-tooltip>
                <template #default="{ row: doc }">
                  <el-tag v-if="isRepairSupp(doc)" type="danger" size="small" effect="plain">维修补料</el-tag>
                  <el-tag v-else-if="isLossSupp(doc)" type="warning" size="small" effect="plain">超损补料</el-tag>
                  <span v-else>{{ kindText(doc) }}</span>
                  <span v-if="doc.ticket_id" class="muted" style="margin-left: 4px">票#{{ doc.ticket_id }}</span>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="130">
                <template #default="{ row: doc }">
                  <el-tag :type="statusTag(doc)" size="small">{{ statusText(doc) }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column v-if="canOps" label="操作" min-width="300" fixed="right">
                <template #default="{ row: doc }">
                  <el-button link type="primary" size="small" @click="openDoc(doc)">打开</el-button>
                  <el-button v-if="doc.status === 'draft' && can('prd-pick', 'audit')" link type="success" size="small" @click="onAudit(doc)">
                    审核
                  </el-button>
                  <el-button
                    v-if="doc.status === 'audited' && canReceive"
                    link
                    :type="row.pmc_beat_plan_today > 0 ? 'danger' : 'primary'"
                    size="small"
                    @click="goScan(doc)"
                  >
                    {{ row.pmc_beat_plan_today > 0 ? '今日优先·' : '' }}{{ issueBtn(doc) }}发出
                  </el-button>
                  <el-button
                    v-if="doc.status === 'audited' && canReceive"
                    link
                    :type="row.pmc_beat_plan_today > 0 ? 'danger' : 'success'"
                    size="small"
                    :loading="oneClickLoadingId === doc.id"
                    @click="openOneClick(doc)"
                  >
                    {{ row.pmc_beat_plan_today > 0 ? '今日优先·' : '' }}一键调拨
                  </el-button>
                  <el-button v-if="doc.status === 'received' && can('prd-pick', 'audit')" link type="warning" size="small" @click="onPost(doc)">
                    确认入线边
                  </el-button>
                  <el-button
                    v-if="doc.status === 'confirmed' && !(doc.dept_received || doc.dept_received_at) && canReceive"
                    link
                    type="success"
                    size="small"
                    :loading="actingId === doc.id"
                    @click="onDeptReceive(doc)"
                  >
                    确认领用
                  </el-button>
                  <el-button v-if="canReverse(doc) && can('prd-pick', 'unaudit')" link type="info" size="small" @click="onReverse(doc)">
                    反审
                  </el-button>
                  <el-button v-if="canVoid(doc) && can('prd-pick', 'delete')" link type="danger" size="small" @click="onVoid(doc)">
                    删除
                  </el-button>
                  <el-button
                    v-if="doc.next_path"
                    link
                    type="primary"
                    size="small"
                    @click="router.push(mergeSoPath(doc.next_path, doc.source_so_id || routeSoId))"
                  >
                    去{{ doc.next_label || '工序' }}
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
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
          <template v-if="col.key === 'pmc_beat'">
            <el-tag
              v-if="row.pmc_beat_label"
              :type="row.pmc_beat_plan_today > 0 ? 'danger' : row.pmc_beat_planned ? 'success' : 'info'"
              size="small"
              :effect="row.pmc_beat_plan_today > 0 ? 'dark' : 'plain'"
            >
              {{ beatText(row) }}
            </el-tag>
            <span v-else class="muted">—</span>
          </template>
          <span v-else-if="col.key === 'source_so_no'">{{ row.source_so_no || '—' }}</span>
          <span v-else-if="col.key === 'customer_name'">{{ row.customer_name || row.customer_code || '—' }}</span>
          <span v-else-if="col.key === 'external_po_no'">{{ row.external_po_no || '—' }}</span>
          <span v-else-if="col.key === 'pcba_name'">{{ row.pcba_name || '—' }}</span>
          <span v-else-if="col.key === 'mo_qty'">{{ row.mo_qty != null ? row.mo_qty : '—' }}</span>
          <div v-else-if="col.key === 'segments'" class="seg-tags">
            <el-tag v-for="s in row.segments" :key="s.key" size="small" :type="s.tagType" effect="plain">
              {{ s.label }}
            </el-tag>
            <span v-if="!row.segments.length" class="muted">—</span>
          </div>
          <span v-else-if="col.key === 'docs'">{{ row.docs.length }}</span>
          <template v-else-if="col.key === 'openCount'">
            <el-tag v-if="row.openCount" type="warning" size="small">进行中 {{ row.openCount }}</el-tag>
            <span v-else class="muted">—</span>
          </template>
          <span v-else>{{ col.prop ? row[col.prop as keyof MoIssueGroup] : '' }}</span>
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
      v-if="!loading && !filteredGroups.length"
      description="暂无调拨发料单。请先到 PMC → 生产指挥台：挂线后点下达（自动建审计划并同步发料草稿）。"
    />

    <el-drawer v-model="drawerOpen" :title="drawerTitle" size="860px" destroy-on-close>
      <template v-if="current">
        <el-descriptions :column="2" size="small" border>
          <el-descriptions-item label="发料单号">{{ current.doc_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="statusTag(current)" size="small">{{ statusText(current) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="销售单号">{{ current.source_so_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="客户">{{ current.customer_name || current.customer_code || '—' }}</el-descriptions-item>
          <el-descriptions-item label="客户PO">{{ current.external_po_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="交期">{{ current.delivery_date || current.mo_due_date || '—' }}</el-descriptions-item>
          <el-descriptions-item label="工单">{{ current.mo_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="工单数">{{ current.mo_qty ?? '—' }} {{ current.mo_unit || '' }}</el-descriptions-item>
          <el-descriptions-item label="成品/PCBA">{{ current.pcba_code || '—' }}</el-descriptions-item>
          <el-descriptions-item label="成品名称">{{ current.pcba_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="工艺段">{{ current.mount_group_label || '整BOM' }}</el-descriptions-item>
          <el-descriptions-item label="目标线边仓">{{ current.line_wh_name || lineWhByGroup(current) || '—' }}</el-descriptions-item>
          <el-descriptions-item label="类型">
            <el-tag v-if="isRepairSupp(current)" type="danger" size="small" effect="plain">维修补料</el-tag>
            <el-tag v-else-if="isLossSupp(current)" type="warning" size="small" effect="plain">超损补料</el-tag>
            <span v-else>{{ kindText(current) }}</span>
            <span v-if="current.supplement_category_label" class="muted" style="margin-left: 6px">
              {{ current.supplement_category_label }}
            </span>
          </el-descriptions-item>
          <el-descriptions-item label="维修票">{{ current.ticket_id ? `#${current.ticket_id}` : '—' }}</el-descriptions-item>
          <el-descriptions-item label="SMT线">{{ current.work_line_smt || '—' }}</el-descriptions-item>
          <el-descriptions-item label="DIP线">{{ current.work_line_dip || '—' }}</el-descriptions-item>
          <el-descriptions-item label="物料行数">{{ (current.lines || []).length }}</el-descriptions-item>
        </el-descriptions>
        <div style="margin: 12px 0 6px; font-size: 13px; font-weight: 600">物料明细</div>
        <el-table :data="current.lines || []" border size="small" max-height="420">
          <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" />
          <el-table-column prop="material_code" label="料号" width="130" show-overflow-tooltip />
          <el-table-column prop="material_name" label="名称" min-width="120" show-overflow-tooltip />
          <el-table-column prop="spec" label="规格" min-width="120" show-overflow-tooltip />
          <el-table-column prop="position" label="位号" min-width="100" show-overflow-tooltip />
          <el-table-column prop="unit" label="单位" width="56" />
          <el-table-column prop="qty" label="计划数" width="80" align="right" />
          <el-table-column label="实发数" width="80" align="right">
            <template #default="{ row }">{{ row.received_qty ?? 0 }}</template>
          </el-table-column>
          <el-table-column label="超发" width="72" align="right">
            <template #default="{ row }">
              <span v-if="overIssue(row) > 0" style="color: #b88230">{{ overIssue(row) }}</span>
              <span v-else>—</span>
            </template>
          </el-table-column>
        </el-table>
        <p class="hint" style="margin-top: 8px">
          实发以扫码为准。审核后点「扫码发出」。SMT 可整盘超发（实发可大于计划，多出进线边仓）；DIP/组装不得超过计划。
        </p>
        <div style="margin-top: 16px; display: flex; gap: 8px; flex-wrap: wrap">
          <el-button @click="exportDoc" :disabled="!can('prd-pick', 'export')">导出</el-button>
          <el-button v-if="current.status === 'draft' && can('prd-pick', 'audit')" type="success" @click="onAudit(current)">审核</el-button>
          <el-button v-if="current.status === 'audited' && canReceive" type="primary" @click="goScan(current)">
            {{ issueBtn(current) }}发出
          </el-button>
          <el-button
            v-if="current.status === 'audited' && canReceive"
            type="success"
            :loading="oneClickLoadingId === current.id"
            @click="openOneClick(current)"
          >
            一键调拨
          </el-button>
          <el-button v-if="current.status === 'received' && can('prd-pick', 'audit')" type="warning" @click="onPost(current)">确认入线边</el-button>
          <el-button
            v-if="current.status === 'confirmed' && !(current.dept_received || current.dept_received_at) && canReceive"
            type="success"
            :loading="actingId === current.id"
            @click="onDeptReceive(current)"
          >
            确认领用
          </el-button>
          <el-button v-if="canReverse(current) && can('prd-pick', 'unaudit')" @click="onReverse(current)">反审</el-button>
          <el-button v-if="canVoid(current) && can('prd-pick', 'delete')" type="danger" plain @click="onVoid(current)">删除</el-button>
        </div>
      </template>
    </el-drawer>

    <el-dialog
      v-model="oneClickOpen"
      :title="oneClickTitle"
      width="960px"
      destroy-on-close
      append-to-body
    >
      <template v-if="oneClickPreview">
        <el-alert
          v-if="oneClickPreview.issue_complete || oneClickPreview.summary.issue_complete"
          type="warning"
          :closable="false"
          show-icon
          title="本加工单物料已发齐（应领已满），无需再调拨。请关闭本单或反审后处理重复草稿。"
          style="margin-bottom: 10px"
        />
        <el-descriptions :column="3" size="small" border style="margin-bottom: 10px">
          <el-descriptions-item label="发料单">{{ oneClickPreview.doc_no }}</el-descriptions-item>
          <el-descriptions-item label="工艺段">{{ oneClickPreview.mount_group_label || '—' }}</el-descriptions-item>
          <el-descriptions-item label="目标线边仓">
            {{ oneClickPreview.line_wh_name || lineWhByGroup(oneClickPreview as any) || '—' }}
          </el-descriptions-item>
          <el-descriptions-item label="销售单">{{ oneClickPreview.source_so_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="客户">{{ oneClickPreview.customer_name || '—' }}</el-descriptions-item>
          <el-descriptions-item label="成品">{{ oneClickPreview.pcba_code || '—' }}</el-descriptions-item>
        </el-descriptions>
        <div class="one-click-sum">
          <span>行数 {{ oneClickPreview.summary.line_count }}</span>
          <span>计划合计 {{ oneClickPreview.summary.plan_qty }}</span>
          <span>建议调拨 {{ oneClickTransferTotal }}</span>
          <span v-if="oneClickPreview.summary.remain_blocked_count" class="warn">
            已发齐 {{ oneClickPreview.summary.remain_blocked_count }} 行
          </span>
          <span v-if="oneClickPreview.summary.short_count" class="warn">
            可发不足 {{ oneClickPreview.summary.short_count }} 行
          </span>
          <span v-if="oneClickPreview.allow_over" class="muted">SMT 可改大于计划（仍不得超过还能领与可发）</span>
          <span v-else class="muted">可发=本单锁+未锁；结存含他单占用，默认按可发调</span>
        </div>
        <el-table :data="oneClickLines" border size="small" max-height="420">
          <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" />
          <el-table-column prop="material_code" label="料号" width="130" show-overflow-tooltip />
          <el-table-column prop="material_name" label="名称" min-width="120" show-overflow-tooltip />
          <el-table-column prop="spec" label="规格" min-width="100" show-overflow-tooltip />
          <el-table-column prop="plan_qty" label="计划" width="80" align="right" />
          <el-table-column prop="remain_qty" label="还能领" width="80" align="right">
            <template #default="{ row }">
              <span :class="{ warn: Number(row.remain_qty) <= 0 && Number(row.plan_qty) > 0 }">
                {{ row.remain_qty ?? '—' }}
              </span>
            </template>
          </el-table-column>
          <el-table-column prop="physical_qty" label="主仓结存" width="96" align="right">
            <template #default="{ row }">
              <span class="muted" :title="oneClickStockTip(row)">{{ row.physical_qty ?? row.stock_qty }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="可发" width="88" align="right">
            <template #default="{ row }">
              <span :class="{ warn: Number(row.gap_qty) > 0 }" :title="oneClickStockTip(row)">{{ row.stock_qty }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="gap_qty" label="缺口" width="72" align="right">
            <template #default="{ row }">
              <span v-if="Number(row.gap_qty) > 0" class="warn">{{ row.gap_qty }}</span>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="调拨数" width="120" align="right">
            <template #default="{ row }">
              <el-input-number
                v-model="row.transfer_qty"
                :min="0"
                :max="oneClickTransferMax(row)"
                :disabled="Number(row.remain_qty ?? row.plan_qty) <= 0"
                :step="1"
                :precision="4"
                controls-position="right"
                size="small"
                style="width: 108px"
              />
            </template>
          </el-table-column>
        </el-table>
      </template>
      <template #footer>
        <el-button @click="exportOneClick" :disabled="!oneClickLines.length">导出明细</el-button>
        <el-button @click="oneClickOpen = false">取消</el-button>
        <el-button
          type="primary"
          :loading="oneClickSubmitting"
          :disabled="!oneClickTransferTotal || oneClickIssueComplete"
          @click="confirmOneClick"
        >
          {{ oneClickIssueComplete ? '已发齐' : '确认调拨' }}
        </el-button>
      </template>
    </el-dialog>
  </KgwListPage>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { useTableLayout } from '@/composables/useTableLayout'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import { downloadExcel } from '@/utils/exportExcel'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
  approveMaterialDoc,
  deptReceiveMaterialDoc,
  fetchMaterialDoc,
  fetchMaterialDocs,
  fetchOneClickTransferPreview,
  postMaterialDoc,
  receiveMaterialDoc,
  reverseMaterialDoc,
  voidMaterialDoc,
  type MaterialDoc,
  type OneClickTransferPreview,
} from '@/api/production'
import { fetchPmcBeatAlerts } from '@/api/planning'
import { fetchSalesOrder } from '@/api/sales'
import { usePerms } from '@/composables/usePerms'
import { useAuthStore } from '@/stores/auth'
const { canOps } = usePagePerms('prd-pick')


type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'pmc_beat', label: '节拍', width: 120, align: 'center' },
  { key: 'source_so_no', label: '销售单号', prop: 'source_so_no', width: 130, tooltip: true },
  { key: 'customer_name', label: '客户', prop: 'customer_name', width: 120, tooltip: true },
  { key: 'external_po_no', label: '客户PO', prop: 'external_po_no', width: 120, tooltip: true },
  { key: 'pcba_code', label: '成品/PCBA', prop: 'pcba_code', width: 140, tooltip: true },
  { key: 'pcba_name', label: '成品名称', prop: 'pcba_name', width: 140, tooltip: true },
  { key: 'mo_qty', label: '工单数', width: 88, align: 'right' },
  { key: 'mo_no', label: '工单号', prop: 'mo_no', width: 140, tooltip: true },
  { key: 'segments', label: '工艺段', width: 220 },
  { key: 'docs', label: '发料单', width: 88, align: 'right' },
  { key: 'openCount', label: '待办', width: 120 },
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
  tableKey: 'production.material',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const { can } = usePerms()
const auth = useAuthStore()
const canReceive = computed(() => {
  if (can('prd-pick', 'edit')) return true
  return ['admin', 'pmc', 'production', 'floor', 'warehouse'].includes(auth.user?.role || '')
})

function issueBtn(row: MaterialDoc) {
  const g = (row.mount_group || row.mount_group_label || '').toUpperCase()
  if (g.includes('DIP')) return 'DIP'
  if (g.includes('ASSY') || g.includes('组装')) return '组装'
  if (g.includes('SMT')) return 'SMT'
  return ''
}

function lineWhByGroup(row?: MaterialDoc | null) {
  const g = (row?.mount_group || row?.mount_group_label || '').toUpperCase()
  if (g.includes('DIP')) return 'DIP线边仓'
  if (g.includes('ASSY') || g.includes('组装')) return '组装线边仓'
  if (g.includes('SMT')) return 'SMT线边仓'
  return ''
}

function overIssue(ln: { qty?: number; received_qty?: number | null }) {
  const plan = Number(ln.qty || 0)
  const got = Number(ln.received_qty ?? 0)
  return Math.max(0, Math.round((got - plan) * 10000) / 10000)
}

function canReverse(row: MaterialDoc) {
  return ['audited', 'received', 'confirmed'].includes(row.status)
}

function canVoid(row: MaterialDoc) {
  return ['draft', 'audited', 'received'].includes(row.status)
}

function isRepairSupp(row: MaterialDoc) {
  const cat = String(row.supplement_category || '').trim()
  const src = String(row.source || '').trim()
  return cat === 'repair_fail' || cat === 'repair' || src === 'repair' || (src === 'shop_supp' && cat === 'repair_fail')
}

function isLossSupp(row: MaterialDoc) {
  const cat = String(row.supplement_category || '').trim()
  const src = String(row.source || '').trim()
  return cat === 'loss' || (src === 'shop_supp' && cat === 'loss')
}

function kindText(row: MaterialDoc) {
  if (row.kind_label) return row.kind_label
  if (isRepairSupp(row)) return '维修补料'
  if (isLossSupp(row)) return '超损补料'
  return KIND_LABEL[row.kind] || row.kind
}

function statusText(row: MaterialDoc) {
  if (row.status_label) return row.status_label
  if (row.status === 'confirmed') {
    return row.dept_received || row.dept_received_at ? '已领用' : '待领用'
  }
  if (row.status === 'l1_ok') return '待二级审核'
  if (row.status === 'draft' && (isRepairSupp(row) || isLossSupp(row) || row.source === 'shop_supp')) {
    return '待一级审核'
  }
  return STATUS_LABEL[row.status] || row.status
}

function statusTag(row: MaterialDoc | string): 'success' | 'warning' | 'info' | 'primary' | 'danger' {
  const st = typeof row === 'string' ? row : row.status
  if (st === 'draft' || st === 'l1_ok') return 'warning'
  if (st === 'audited') return 'info'
  if (st === 'received') return 'primary'
  if (st === 'confirmed') {
    const done = typeof row === 'string' ? false : !!(row.dept_received || row.dept_received_at)
    return done ? 'success' : 'warning'
  }
  return 'info'
}

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
type MoIssueGroup = {
  key: string
  mo_id: number
  mo_no: string
  source_so_id?: number | null
  source_so_no?: string
  customer_name?: string
  customer_code?: string
  external_po_no?: string
  pcba_code?: string
  pcba_name?: string
  mo_qty?: number
  mo_unit?: string
  delivery_date?: string
  mo_due_date?: string
  docs: MaterialDoc[]
  openCount: number
  segments: Array<{ key: string; label: string; tagType: 'success' | 'warning' | 'info' | 'primary' | 'danger' }>
  pmc_beat_rank: number
  pmc_beat_label: string
  pmc_beat_planned: boolean
  pmc_beat_plan_today: number
}

const loading = ref(false)
const actingId = ref(0)
/** 默认不含已入线边，避免历史单挤掉待发 */
const showConfirmed = ref(false)
/** 仅看指挥台「今日有计划」的工单 */
const onlyTodayBeat = ref(String(route.query.beat || '').toLowerCase() === 'today')
const beatAlertOpenMo = ref(0)
const beatAlertOpenDoc = ref(0)

async function loadBeatAlert() {
  try {
    const s = await fetchPmcBeatAlerts()
    beatAlertOpenMo.value = Number(s.today_open_mo_count || 0)
    beatAlertOpenDoc.value = Number(s.open_doc_count || 0)
  } catch {
    beatAlertOpenMo.value = 0
    beatAlertOpenDoc.value = 0
  }
}

function beatRankNo(row: { pmc_beat_rank?: number }) {
  const r = Number(row.pmc_beat_rank ?? 10_000_000)
  return r < 10_000_000 ? r + 1 : 0
}

function beatText(row: MoIssueGroup) {
  const n = beatRankNo(row)
  const lab = row.pmc_beat_label || ''
  if (n > 0 && lab) return `#${n} ${lab}`
  return lab || '—'
}

function beatRowClass({ row }: { row: MoIssueGroup }) {
  if (row.pmc_beat_plan_today > 0) return 'row-beat-today'
  if (row.pmc_beat_planned) return 'row-beat-planned'
  return ''
}
const { q, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id'],
    seedFromSoId: true,
  })
const rows = ref<MaterialDoc[]>([])
const drawerOpen = ref(false)
const current = ref<MaterialDoc | null>(null)
const expandedKeys = ref<string[]>([])
const drawerTitle = computed(() => (current.value ? `发料单 ${current.value.doc_no}` : '发料单'))

const oneClickOpen = ref(false)
const oneClickLoadingId = ref(0)
const oneClickSubmitting = ref(false)
const oneClickPreview = ref<OneClickTransferPreview | null>(null)
const oneClickLines = ref<OneClickTransferPreview['lines']>([])
const oneClickTitle = computed(() => {
  const p = oneClickPreview.value
  if (!p) return '一键调拨明细'
  const dest = p.line_wh_name || lineWhByGroup(p as any) || '线边仓'
  return `一键调拨 · ${p.doc_no} → ${dest}`
})
const oneClickTransferTotal = computed(() =>
  Math.round(oneClickLines.value.reduce((s, ln) => s + Number(ln.transfer_qty || 0), 0) * 10000) / 10000,
)
const oneClickIssueComplete = computed(
  () =>
    !!(
      oneClickPreview.value?.issue_complete ||
      oneClickPreview.value?.summary?.issue_complete
    ),
)

function oneClickStockTip(row: {
  physical_qty?: number
  stock_qty?: number
  locked_qty?: number
  my_hold_qty?: number
  unlocked_qty?: number
}) {
  const phys = Number(row.physical_qty ?? row.stock_qty ?? 0)
  const issuable = Number(row.stock_qty ?? 0)
  const locked = Number(row.locked_qty ?? 0)
  const hold = Number(row.my_hold_qty ?? 0)
  const unlocked = Number(row.unlocked_qty ?? Math.max(0, phys - locked))
  return `主仓结存 ${phys} · 本单锁 ${hold} · 未锁 ${unlocked} · 他单占用 ${locked} · 可发 ${issuable}（非线边仓）`
}

function oneClickTransferMax(row: {
  plan_qty?: number
  remain_qty?: number | null
  stock_qty?: number | null
}) {
  const remain = Number(row.remain_qty ?? row.plan_qty ?? 0)
  const plan = Number(row.plan_qty || 0)
  const stock = Number(row.stock_qty ?? 0)
  const cap = oneClickPreview.value?.allow_over
    ? Math.max(0, remain)
    : Math.max(0, Math.min(plan, remain))
  // 不得超过本单可发（与后端校验一致）
  return Math.max(0, Math.min(cap, stock))
}

async function openOneClick(row: MaterialDoc) {
  oneClickLoadingId.value = row.id
  try {
    const data = await fetchOneClickTransferPreview(row.id)
    oneClickPreview.value = data
    oneClickLines.value = (data.lines || []).map((ln) => ({
      ...ln,
      transfer_qty: Number(ln.suggest_qty ?? ln.transfer_qty ?? 0),
    }))
    oneClickOpen.value = true
    if (data.issue_complete || data.summary?.issue_complete) {
      ElMessage.warning('本加工单物料已发齐，不能再调拨')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '一键调拨预览失败')
  } finally {
    oneClickLoadingId.value = 0
  }
}

function exportOneClick() {
  const p = oneClickPreview.value
  const lines = oneClickLines.value
  if (!p || !lines.length) {
    ElMessage.warning('没有明细可导出')
    return
  }
  downloadExcel(
    `一键调拨_${p.doc_no}`,
    ['序号', '销售单', '客户', '成品', '工艺段', '线边仓', '料号', '名称', '规格', '单位', '计划数', '还能领', '主仓结存', '可发', '缺口', '调拨数'],
    lines.map((l, i) => [
      i + 1,
      p.source_so_no || '',
      p.customer_name || '',
      p.pcba_code || '',
      p.mount_group_label || '',
      p.line_wh_name || '',
      l.material_code,
      l.material_name,
      l.spec || '',
      l.unit || '',
      l.plan_qty,
      l.remain_qty ?? '',
      l.physical_qty ?? l.stock_qty,
      l.stock_qty,
      l.gap_qty,
      l.transfer_qty,
    ]),
  )
}

async function confirmOneClick() {
  const p = oneClickPreview.value
  if (!p) return
  if (oneClickIssueComplete.value) {
    ElMessage.warning('本加工单物料已发齐，不能再调拨')
    return
  }
  const payload = oneClickLines.value
    .map((ln) => ({
      id: Number(ln.id),
      received_qty: Math.max(0, Number(ln.transfer_qty || 0)),
    }))
    .filter((x) => x.id > 0)
  const total = payload.reduce((s, x) => s + x.received_qty, 0)
  if (total <= 0) {
    ElMessage.warning('调拨数量合计为 0')
    return
  }
  const dest = p.line_wh_name || lineWhByGroup(p as any) || '线边仓'
  try {
    await ElMessageBox.confirm(
      `确认按明细调拨发料单 ${p.doc_no}？\n合计调拨 ${oneClickTransferTotal.value} → ${dest}（主仓库存扣减、线边仓增加）。`,
      '确认一键调拨',
      { type: 'warning', confirmButtonText: '确认调拨', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  oneClickSubmitting.value = true
  try {
    const doc = await receiveMaterialDoc(p.doc_id, payload)
    ElMessage.success(doc.line_wh_name ? `已调拨入${doc.line_wh_name}` : '已一键调拨入线边仓')
    oneClickOpen.value = false
    applyDocPatch(doc)
    if (current.value?.id === doc.id) current.value = doc
    await load({ quiet: true })
  } catch (e: any) {
    const msg = e?.message || '一键调拨失败'
    if (String(msg).includes('库存不足') || String(msg).includes('缺料')) {
      try {
        await ElMessageBox.confirm(msg + '\n\n去处理缺料？', '无法调拨', {
          confirmButtonText: '采购计划',
          distinguishCancelAndClose: true,
          cancelButtonText: '物料入库',
          type: 'error',
        })
        goPurchasePlan()
      } catch (e2) {
        if (e2 === 'cancel') goMaterialInbound()
      }
      return
    }
    ElMessage.error(msg)
  } finally {
    oneClickSubmitting.value = false
  }
}

function onExpandChange(_row: MoIssueGroup, expanded: MoIssueGroup[]) {
  expandedKeys.value = expanded.map((r) => r.key)
}

/** 列表刷新后只丢掉已不存在的展开行，避免自动收起。 */
function pruneExpanded() {
  const keySet = new Set(moGroups.value.map((g) => g.key))
  const next = expandedKeys.value.filter((k) => keySet.has(k))
  if (next.length !== expandedKeys.value.length) expandedKeys.value = next
}

function segmentChip(doc: MaterialDoc) {
  const seg = doc.mount_group_label || doc.mount_group || '整BOM'
  const st = statusText(doc)
  const kind = isRepairSupp(doc) ? '维修补料' : isLossSupp(doc) ? '超损补料' : ''
  return {
    key: `${doc.id}-${seg}`,
    label: kind ? `${kind}·${seg}·${st}` : `${seg}·${st}`,
    tagType: isRepairSupp(doc) ? 'danger' : statusTag(doc),
  }
}

function soQueryParts(extra: string[] = []) {
  const sid = routeSoId.value || current.value?.source_so_id
  return [...extra, sid ? `so_id=${sid}` : ''].filter(Boolean)
}

function mergeSoPath(path: string, soId?: number | null) {
  const sid = Number(soId || routeSoId.value || 0)
  if (!(sid > 0) || !path || path.includes('so_id=')) return path
  return path + (path.includes('?') ? '&' : '?') + `so_id=${sid}`
}

async function goMaterialInbound() {
  const sid = routeSoId.value || current.value?.source_so_id
  let qv = ''
  if (sid) {
    try {
      const so = await fetchSalesOrder(Number(sid))
      qv = (so.external_po_no || so.so_no || '').trim()
    } catch {
      qv = (current.value?.source_so_no || q.value || '').trim()
    }
  } else {
    qv = (current.value?.mo_no || q.value || '').trim()
  }
  const parts = soQueryParts(qv ? [`q=${encodeURIComponent(qv)}`] : [])
  void router.push(parts.length ? `/warehouse/material-inbounds?${parts.join('&')}` : '/warehouse/material-inbounds')
}

function goPurchasePlan() {
  const qv = (current.value?.source_so_no || q.value || '').trim()
  const parts = soQueryParts(qv ? [`q=${encodeURIComponent(qv)}`] : [])
  void router.push(parts.length ? `/planning/purchase-plan?${parts.join('&')}` : '/planning/purchase-plan')
}

function goLineSide() {
  const g = (current.value?.mount_group || '').toUpperCase()
  const bin = g === 'DIP' ? 'LS-DIP' : g === 'ASSY' ? 'LS-ASSY' : g === 'SMT' ? 'LS-SMT' : ''
  void router.push(bin ? `/warehouse/line-side?bin=${bin}` : '/warehouse/line-side')
}

function applyDocPatch(doc: MaterialDoc) {
  rows.value = rows.value.map((r) => (r.id === doc.id ? { ...r, ...doc } : r))
  if (current.value?.id === doc.id) current.value = { ...current.value, ...doc }
}

async function onDeptReceive(row: MaterialDoc) {
  const g = row.mount_group_label || row.mount_group || '车间'
  const plan = (row.lines || []).reduce((s, ln) => s + Number(ln.qty || 0), 0)
  const got = (row.lines || []).reduce((s, ln) => s + Number(ln.received_qty ?? 0), 0)
  const out = Math.min(plan, got)
  try {
    await ElMessageBox.confirm(
      `确认从 ${g} 线边仓领用发料单 ${row.doc_no}？\n本单扣减 ${out}（计划 ${plan}、实发 ${got} 取小；超发留线边）。`,
      '车间领用',
      { type: 'warning', confirmButtonText: '确认领用', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  actingId.value = row.id
  try {
    const data = await deptReceiveMaterialDoc(row.id)
    applyDocPatch({ ...data, dept_received: true })
    ElMessage.success('已确认领用，可去工序过站')
  } catch (e: any) {
    ElMessage.error(e?.message || '领用失败')
  } finally {
    actingId.value = 0
  }
}

function goScan(row?: MaterialDoc) {
  const doc = row || current.value
  const g = (doc?.mount_group || groupFromLabel(doc) || 'SMT').toUpperCase()
  const group = g.includes('DIP') ? 'DIP' : g.includes('ASSY') || g.includes('组装') ? 'ASSY' : 'SMT'
  if (doc?.id && doc.status === 'audited') {
    void router.push(`/scan/warehouse/pick?doc_id=${doc.id}&group=${group}`)
    return
  }
  ElMessage.warning('请先选择一张「已审核待发」的发料单再扫码发出')
}

/** 工具栏：自动找第一张已审核待发单，避免空跳扫码页 */
function goScanNext() {
  const hit =
    (current.value?.status === 'audited' ? current.value : null) ||
    rows.value.find((d) => d.status === 'audited')
  if (!hit) {
    ElMessage.warning('当前没有「已审核待发」单据。请先审核发料单，或勾选「含已入线边」核对历史。')
    return
  }
  goScan(hit)
}

function groupFromLabel(doc?: MaterialDoc | null) {
  return doc?.mount_group_label || ''
}

const KIND_LABEL: Record<string, string> = { issue: '调拨发料', supplement: '补料调拨', return: '线边退仓' }
const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  l1_ok: '待二级审核',
  audited: '已审核待发',
  received: '已发出待入线边',
  confirmed: '已调入线边仓',
  void: '作废',
}

/** 按工单聚合；库内仍按工艺段拆单 */
const moGroups = computed<MoIssueGroup[]>(() => {
  const map = new Map<string, MoIssueGroup>()
  for (const doc of rows.value) {
    const moId = Number(doc.mo_id || 0)
    const key = moId > 0 ? `mo:${moId}` : `doc:${doc.id}`
    let g = map.get(key)
    if (!g) {
      g = {
        key,
        mo_id: moId,
        mo_no: doc.mo_no || '',
        source_so_id: doc.source_so_id,
        source_so_no: doc.source_so_no,
        customer_name: doc.customer_name,
        customer_code: doc.customer_code,
        external_po_no: doc.external_po_no,
        pcba_code: doc.pcba_code,
        pcba_name: doc.pcba_name,
        mo_qty: doc.mo_qty,
        mo_unit: doc.mo_unit,
        delivery_date: doc.delivery_date,
        mo_due_date: doc.mo_due_date,
        docs: [],
        openCount: 0,
        segments: [],
        pmc_beat_rank: Number(doc.pmc_beat_rank ?? 10_000_000),
        pmc_beat_label: doc.pmc_beat_label || '',
        pmc_beat_planned: !!doc.pmc_beat_planned,
        pmc_beat_plan_today: Number(doc.pmc_beat_plan_today || 0),
      }
      map.set(key, g)
    }
    g.docs.push(doc)
    // 取本组最优节拍（今日 > 已排 > rank）
    const rank = Number(doc.pmc_beat_rank ?? 10_000_000)
    const today = Number(doc.pmc_beat_plan_today || 0)
    const planned = !!doc.pmc_beat_planned
    const better =
      (today > 0 && g.pmc_beat_plan_today <= 0) ||
      (planned && !g.pmc_beat_planned) ||
      (rank < g.pmc_beat_rank && today >= g.pmc_beat_plan_today && planned === g.pmc_beat_planned)
    if (better || !g.pmc_beat_label) {
      g.pmc_beat_rank = rank
      g.pmc_beat_label = doc.pmc_beat_label || g.pmc_beat_label
      g.pmc_beat_planned = planned || g.pmc_beat_planned
      g.pmc_beat_plan_today = Math.max(g.pmc_beat_plan_today, today)
    }
  }
  const order = ['SMT', 'DIP', 'ASSY', '组装', 'OTHER', '其他', '整BOM']
  for (const g of map.values()) {
    g.docs.sort((a, b) => {
      const la = a.mount_group_label || a.mount_group || '整BOM'
      const lb = b.mount_group_label || b.mount_group || '整BOM'
      const ia = order.findIndex((x) => la.toUpperCase().includes(x))
      const ib = order.findIndex((x) => lb.toUpperCase().includes(x))
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || b.id - a.id
    })
    g.openCount = g.docs.filter((d) => ['draft', 'audited', 'received'].includes(d.status)).length
    g.segments = g.docs.map(segmentChip)
  }
  // 跟指挥台：今日优先 → 已排计划 → beat_rank
  return Array.from(map.values()).sort((a, b) => {
    const at = a.pmc_beat_plan_today > 0 ? 0 : 1
    const bt = b.pmc_beat_plan_today > 0 ? 0 : 1
    if (at !== bt) return at - bt
    const ap = a.pmc_beat_planned ? 0 : 1
    const bp = b.pmc_beat_planned ? 0 : 1
    if (ap !== bp) return ap - bp
    if (a.pmc_beat_rank !== b.pmc_beat_rank) return a.pmc_beat_rank - b.pmc_beat_rank
    const aid = Math.max(...a.docs.map((d) => d.id), 0)
    const bid = Math.max(...b.docs.map((d) => d.id), 0)
    return bid - aid
  })
})

const beatTodayCount = computed(
  () => moGroups.value.filter((g) => g.pmc_beat_plan_today > 0).length,
)
const beatPlannedCount = computed(
  () => moGroups.value.filter((g) => g.pmc_beat_planned).length,
)

const filteredGroups = computed(() => {
  const sid = routeSoId.value
  const k = q.value.trim().toLowerCase()
  let list = moGroups.value
  if (onlyTodayBeat.value) {
    list = list.filter((g) => g.pmc_beat_plan_today > 0)
  }
  if (sid) {
    const hit = list.filter((g) => Number(g.source_so_id || 0) === sid)
    if (hit.length) list = hit
  }
  if (!k) return list
  // 搜索词若是本页某张工单号，且已按销售单收窄：仍展示该销售单下全部工单（避免下达跳转只剩一张）
  if (sid && list.some((g) => (g.mo_no || '').toLowerCase() === k)) {
    return list
  }
  return list.filter((g) => {
    const head = [
      g.mo_no,
      g.pcba_code,
      g.pcba_name,
      g.source_so_no,
      g.customer_name,
      g.customer_code,
      g.external_po_no,
      ...g.docs.flatMap((doc) => [
        doc.doc_no,
        doc.mount_group_label,
        STATUS_LABEL[doc.status] || doc.status,
      ]),
    ]
    if (head.some((x) => String(x || '').toLowerCase().includes(k))) return true
    return g.docs.some((doc) => {
      if ((doc.material_codes || []).some((c) => String(c || '').toLowerCase().includes(k))) return true
      return (doc.lines || []).some((ln) =>
        [ln.material_code, ln.material_name, ln.spec, ln.position].some((x) =>
          String(x || '').toLowerCase().includes(k),
        ),
      )
    })
  })
})

async function onSearch() {
  await syncRouteFromInput()
  await load()
}

async function onClearSearch() {
  q.value = ''
  await syncRouteFromInput()
  await load()
}

function materialFetchParams(extra: { ensure?: boolean } = {}) {
  const moId = Number(route.query.mo_id || 0)
  const soId = routeSoId.value
  // 带 so_id 时拉全量再按销售单聚合，避免多工单下达后 URL 里的 mo_id 把列表锁成一张
  const params: { mo_id?: number; ensure?: boolean; include_confirmed?: boolean } = {
    ...extra,
    include_confirmed: showConfirmed.value,
  }
  if (moId > 0 && !(soId > 0)) params.mo_id = moId
  return params
}

async function load(opts?: { quiet?: boolean; ensure?: boolean }) {
  await ensureInitialSeed()
  const quiet = !!opts?.quiet
  const doEnsure = !!opts?.ensure
  if (!quiet) loading.value = true
  try {
    // 默认只拉现有单据；点「刷新」带 ensure，全库补齐缺失的 SMT/DIP 发料草稿
    const docsPromise = fetchMaterialDocs(materialFetchParams({ ensure: doEnsure })).then((r) => {
      rows.value = r.items || []
    })
    await Promise.all([docsPromise, quiet ? Promise.resolve() : loadBeatAlert()])
    pruneExpanded()
    if (doEnsure && !quiet) ElMessage.success('已刷新，并补齐可建的 SMT/DIP 发料计划')
    // 软提醒：今日优先且仍有待审/待发，不自动过账
    if (!quiet) {
      const openToday = rows.value.filter(
        (d) =>
          Number(d.pmc_beat_plan_today || 0) > 0 &&
          ['draft', 'audited', 'received'].includes(String(d.status || '')),
      ).length
      if (openToday > 0) {
        ElMessage.info(`指挥台今日优先：还有 ${openToday} 张待审/待发，请优先处理`)
      }
    }
  } catch (e) {
    if (!quiet) ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function openDoc(row: MaterialDoc) {
  try {
    current.value = await fetchMaterialDoc(row.id)
    drawerOpen.value = true
    if (route.query.id !== String(row.id)) {
      await router.replace({ query: { ...route.query, id: String(row.id) } })
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '打开失败')
  }
}

function exportDoc() {
  const doc = current.value
  const lines = doc?.lines || []
  if (!doc || !lines.length) {
    ElMessage.warning('没有明细可导出')
    return
  }
  downloadExcel(
    `调拨发料_${doc.doc_no}`,
    ['序号', '销售单', '客户', '成品', '料号', '名称', '规格', '位号', '单位', '计划数', '实发数'],
    lines.map((l, i) => [
      i + 1,
      doc.source_so_no || '',
      doc.customer_name || '',
      doc.pcba_code || '',
      l.material_code,
      l.material_name,
      l.spec || '',
      l.position || '',
      l.unit || '',
      l.qty,
      l.received_qty ?? l.qty,
    ]),
  )
}

async function onAudit(row: MaterialDoc) {
  try {
    const dest = row.line_wh_name || lineWhByGroup(row) || '对应线边仓'
    await ElMessageBox.confirm(
      `审核调拨发料单 ${row.doc_no}？审核后不扣库存。下一步扫码发出，物料调拨至${dest}。`,
      '发料审核',
      { type: 'warning', confirmButtonText: '审核', cancelButtonText: '取消' },
    )
    const doc = await approveMaterialDoc(row.id)
    ElMessage.success('已审核')
    if (current.value?.id === row.id) current.value = doc
    await load()
    const g = (doc.mount_group || groupFromLabel(doc) || 'SMT').toUpperCase()
    const group = g.includes('DIP') ? 'DIP' : g.includes('ASSY') || g.includes('组装') ? 'ASSY' : 'SMT'
    await offerNextStep(
      router,
      NextStepPresets.afterMaterialAudit({
        doc_id: doc.id,
        doc_no: doc.doc_no,
        group,
      }),
    )
  } catch (e) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  }
}

async function onPost(row: MaterialDoc) {
  try {
    await ElMessageBox.confirm(
      `按实发调入线边仓 ${row.doc_no}？仓库发出、对应线边仓增加。齐套已锁料则仓库不二次扣库。`,
      '确认入线边',
      { type: 'warning', confirmButtonText: '确认', cancelButtonText: '取消' },
    )
    const doc = await postMaterialDoc(row.id)
    ElMessage.success(doc.line_wh_name ? `已调入${doc.line_wh_name}` : '已调入线边仓')
    if (current.value?.id === row.id) current.value = doc
    await load()
  } catch (e) {
    if (e === 'cancel' || e === 'close') return
    const msg = e instanceof Error ? e.message : '扣账失败'
    if (msg.includes('库存不足') || msg.includes('缺料')) {
      try {
        await ElMessageBox.confirm(msg + '\n\n去处理缺料？', '无法发料', {
          confirmButtonText: '采购计划',
          distinguishCancelAndClose: true,
          cancelButtonText: '物料入库',
          type: 'error',
        })
        goPurchasePlan()
      } catch (e2) {
        if (e2 === 'cancel') goMaterialInbound()
      }
      return
    }
    ElMessage.error(msg)
  }
}

async function onReverse(row: MaterialDoc) {
  try {
    await ElMessageBox.confirm(
      row.status === 'confirmed'
        ? `反审调拨 ${row.doc_no}？线边仓退回、仓库回库，单回到已审核。`
        : row.status === 'received'
          ? `取消发出 ${row.doc_no}？单回到已审核，可再改实发数。`
          : `反审发料 ${row.doc_no}？单回到草稿。`,
      '反审',
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    const doc = await reverseMaterialDoc(row.id)
    ElMessage.success('已反审')
    if (current.value?.id === row.id) current.value = doc
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

async function onVoid(row: MaterialDoc) {
  try {
    await ElMessageBox.confirm(
      `删除发料单 ${row.doc_no}？删除后列表不再显示（作废）。已入线边的单请先反审。`,
      '删除发料单',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await voidMaterialDoc(row.id)
    ElMessage.success('已删除')
    if (current.value?.id === row.id) {
      drawerOpen.value = false
      current.value = null
    }
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  }
}

watch(
  () => [route.query.q, route.query.so_id, route.query.mo_id, route.query.id],
  async ([, , , id]) => {
    if (isSyncingFromInput()) return
    await seedFromRoute()
    await load()
    const n = Number(id || 0)
    if (n > 0) {
      try {
        if (current.value?.id !== n) {
          current.value = await fetchMaterialDoc(n)
          drawerOpen.value = true
        }
      } catch {
        /* ignore */
      }
      return
    }
    const moId = Number(route.query.mo_id || 0)
    if (moId > 0) {
      const draft = rows.value.find(
        (r) => Number(r.mo_id || 0) === moId && (r.status === 'draft' || r.status === 'confirmed'),
      )
      if (draft) await openDoc(draft)
    }
  },
)

usePageReload(load)
</script>

<style scoped>
:deep(.row-beat-today > td) {
  background: #fef2f2;
}
:deep(.row-beat-planned > td) {
  background: #f0fdf4;
}
.mat-beat-alert {
  margin: 0 0 8px;
}
.hint {
  font-size: 12px;
  color: var(--erp-text-muted);
  margin-right: 8px;
}
.mat-expand {
  padding: 8px 12px 12px 40px;
  background: #fafafa;
}
.mat-order-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 18px;
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.mat-order-bar span {
  white-space: nowrap;
}
.mat-expand-title {
  margin-bottom: 8px;
  font-size: 12px;
  display: flex;
  gap: 8px;
  align-items: center;
}
.muted {
  color: var(--erp-text-muted);
}
.seg-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.one-click-sum {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 16px;
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.one-click-sum .warn,
.warn {
  color: #b88230;
}
</style>
