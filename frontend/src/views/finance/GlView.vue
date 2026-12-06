<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">总账 / 月末</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            开账 → 业务自动凭证审核过账 → 成本/折旧 → 损益结转 → 关账
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap">
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button @click="load">刷新</el-button>
          <el-button type="primary" @click="onBoot">开账/种子</el-button>
          <el-button @click="onCost">成本结转</el-button>
          <el-button v-if="canAdd" @click="onAsset">登记固资</el-button>
          <el-button @click="onFx">调汇</el-button>
          <el-button type="warning" @click="onPnl">损益结转</el-button>
          <el-button type="danger" @click="onClose">月末关账</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-table :data="periods" border size="small" style="margin-bottom: 12px" max-height="120">
          <el-table-column prop="period" label="期间" width="100" />
          <el-table-column prop="status" label="状态" width="100" />
        </el-table>
        <el-table :data="accounts" border size="small" style="margin-bottom: 16px" max-height="220">
          <el-table-column prop="code" label="科目" width="90" />
          <el-table-column prop="name" label="名称" width="140" />
          <el-table-column prop="category" label="类别" width="90" />
          <el-table-column prop="balance" label="余额" width="120" />
        </el-table>
        <el-table v-loading="loading" :data="vouchers" border stripe size="small" max-height="360">
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="colSizeProps(col.key, col.width)"
            :fixed="colFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          />
          <el-table-column v-if="canOps" label="操作" width="280" fixed="right">
            <template #default="{ row }">
              <el-button v-if="(row.status === 'draft') && canAudit" link type="primary" @click="onReview(row)">审核</el-button>
              <el-button v-if="row.status === 'reviewed'" link type="success" @click="onPost(row)">过账</el-button>
              <el-button v-if="(row.status === 'reviewed') && canUnaudit" link type="warning" @click="onUnreview(row)">反审核</el-button>
              <el-button v-if="(row.status === 'posted') && canUnaudit" link type="danger" @click="onReverse(row)">反审过账</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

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
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useTableLayout } from '@/composables/useTableLayout'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import {
    closePeriod,
  closePnl,
  createCostAccrual,
  createFixedAsset,
  depreciateAsset,
  fetchAssets,
  fetchGlAccounts,
  fetchGlPeriods,
  fetchGlVouchers,
  fxAdjust,
  glBootstrap,
  postGlVoucher,
  reverseGlVoucher,
  reviewGlVoucher,
  unreviewGlVoucher,
  type GlAccount,
  type GlPeriod,
  type GlVoucher,
} from '@/api/gl'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('fin-order-confirm')

type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'voucher_no', label: '凭证号', prop: 'voucher_no', width: 140 },
  { key: 'period', label: '期间', prop: 'period', width: 80 },
  { key: 'source_type', label: '来源', prop: 'source_type', width: 120 },
  { key: 'summary', label: '摘要', prop: 'summary', width: 160 },
  { key: 'total_debit', label: '借方', prop: 'total_debit', width: 100 },
  { key: 'status', label: '状态', prop: 'status', width: 90 },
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
  tableKey: 'finance.gl',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
  flexKeys: ['voucher_no', 'summary'],
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const loading = ref(false)
const accounts = ref<GlAccount[]>([])
const periods = ref<GlPeriod[]>([])
const vouchers = ref<GlVoucher[]>([])

async function load() {
  loading.value = true
  try {
    const [a, p, v] = await Promise.all([fetchGlAccounts(), fetchGlPeriods(), fetchGlVouchers()])
    accounts.value = a.items || []
    periods.value = p.items || []
    vouchers.value = v.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function onBoot() {
  try {
    const r = await glBootstrap()
    ElMessage.success(`已开账期间 ${r.period}`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReview(row: GlVoucher) {
  try {
    await reviewGlVoucher(row.id)
    ElMessage.success('已审核')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onUnreview(row: GlVoucher) {
  try {
    await unreviewGlVoucher(row.id)
    ElMessage.success('已反审核，回草稿')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onPost(row: GlVoucher) {
  try {
    await postGlVoucher(row.id)
    ElMessage.success('已过账')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReverse(row: GlVoucher) {
  try {
    await ElMessageBox.confirm(`反审凭证 ${row.voucher_no || row.id}？将回滚科目余额，凭证回已审核。`, '反审过账', {
      type: 'warning',
      confirmButtonText: '确认反审',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await reverseGlVoucher(row.id)
    ElMessage.success('已反审过账')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

async function onCost() {
  try {
    const { value } = await ElMessageBox.prompt('生产成本结转金额', '成本结转', { inputValue: '100' })
    const v = await createCostAccrual(Number(value) || 0)
    ElMessage.success(`已建凭证 ${v.voucher_no}`)
    await load()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onAsset() {
  try {
    const asset = (await createFixedAsset({ name: '演示设备', original_value: 12000, months: 36 })) as {
      id: number
      asset_no: string
    }
    await depreciateAsset(asset.id)
    ElMessage.success(`固资 ${asset.asset_no} + 折旧凭证`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onFx() {
  try {
    const r = await fxAdjust()
    ElMessage.info(r.skipped ? r.reason : '调汇完成')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onPnl() {
  try {
    const v = await closePnl()
    ElMessage.success(`损益结转 ${v.voucher_no}`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onClose() {
  try {
    await ElMessageBox.confirm('确认关账？未过账凭证将阻止关账。', '月末关账')
    const p = await closePeriod()
    ElMessage.success(`期间 ${p.period} 已关账`)
    await load()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

onMounted(async () => {
  try {
    await glBootstrap()
  } catch {
    /* ignore */
  }
  await load()
  void fetchAssets
})
</script>
