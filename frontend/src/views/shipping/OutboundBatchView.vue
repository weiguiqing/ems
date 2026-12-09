<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div class="title-block">
          <h2>出库批次</h2>
          <p class="sub">批次号 → 箱号 → 板码；PDA 扫箱入批后，在本页审核出库。</p>
        </div>
        <div class="actions">
          <el-input
            v-model="keyword"
            clearable
            size="small"
            style="width: 300px"
            placeholder="批次 SH- / 箱号 JL- / 订单 / 板码"
            @keyup.enter="load"
            @clear="load"
          />
          <el-select v-model="status" size="small" style="width: 120px" @change="load">
            <el-option label="全部状态" value="" />
            <el-option label="待审核" value="pending" />
            <el-option label="已出库" value="approved" />
          </el-select>
          <el-button size="small" type="primary" :loading="loading" @click="load">查询</el-button>
          <el-button
            v-if="canApproveShip"
            size="small"
            type="success"
            :disabled="!selectedPending.length"
            :loading="acting"
            @click="onApproveSelected"
          >
            审核出库{{ selectedPending.length ? `（${selectedPending.length}）` : '' }}
          </el-button>
          <el-button size="small" @click="goPda">PDA 扫箱出库</el-button>
        </div>
      </div>

      <el-alert v-if="hint" :title="hint" type="info" show-icon class="hint" closable @close="hint = ''" />
      <el-alert
        v-if="canApproveShip"
        class="hint"
        type="success"
        show-icon
        :closable="false"
        title="待审核批次可勾选后点「审核出库」；同客户多笔会合并送货单。明细里也可单笔审核/反审。"
      />

      <el-table
        v-loading="loading"
        :data="rows"
        border
        stripe
        size="small"
        height="100%"
        highlight-current-row
        empty-text="暂无出库批次"
        row-key="id"
        @selection-change="onSelectionChange"
        @row-click="openDetail"
      >
        <el-table-column
          v-if="canApproveShip"
          type="selection"
          width="42"
          fixed
          :selectable="rowSelectable"
        />
        <el-table-column type="index" label="#" width="48" align="center" />
        <el-table-column prop="shipment_no" label="批次号" min-width="150" show-overflow-tooltip />
        <el-table-column prop="purchase_no" label="订单号" min-width="130" show-overflow-tooltip />
        <el-table-column prop="product_goods_no" label="料号" min-width="120" show-overflow-tooltip />
        <el-table-column prop="customer_name" label="客户" min-width="110" show-overflow-tooltip />
        <el-table-column prop="box_count" label="箱数" width="64" align="right" />
        <el-table-column prop="qty" label="数量" width="72" align="right" />
        <el-table-column prop="status_label" label="状态" width="80" align="center" />
        <el-table-column prop="operator" label="出库人" width="90" show-overflow-tooltip />
        <el-table-column prop="created_at" label="出库时间" width="160" show-overflow-tooltip />
        <el-table-column label="操作" width="220" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click.stop="openDetail(row)">明细</el-button>
            <el-button
              v-if="canApproveShip && row.approval_status === 'pending'"
              link
              type="success"
              size="small"
              :loading="actingId === row.id"
              @click.stop="onApproveOne(row)"
            >
              审核
            </el-button>
            <el-button
              v-if="row.approval_status === 'approved'"
              link
              type="primary"
              size="small"
              @click.stop="onPrint(row)"
            >
              打印送货单
            </el-button>
            <el-button
              v-if="canApproveShip && row.approval_status === 'approved'"
              link
              type="warning"
              size="small"
              :loading="actingId === row.id"
              @click.stop="onReverseOne(row)"
            >
              反审
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-drawer v-model="drawerOpen" :title="drawerTitle" size="760px" destroy-on-close>
      <div v-loading="detailLoading">
        <div v-if="detail" class="drawer-actions">
          <el-button
            v-if="canApproveShip && detail.approval_status === 'pending'"
            type="success"
            :loading="actingId === detail.id"
            @click="onApproveOne(detail)"
          >
            审核出库
          </el-button>
          <el-button
            v-if="detail.approval_status === 'approved'"
            type="primary"
            @click="onPrint(detail)"
          >
            打印送货单
          </el-button>
          <el-button
            v-if="canApproveShip && detail.approval_status === 'approved'"
            type="warning"
            plain
            :loading="actingId === detail.id"
            @click="onReverseOne(detail)"
          >
            反审
          </el-button>
        </div>

        <el-descriptions v-if="detail" :column="2" border size="small" class="meta">
          <el-descriptions-item label="批次号">{{ detail.shipment_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">{{ detail.status_label }}</el-descriptions-item>
          <el-descriptions-item label="订单号">{{ detail.purchase_no }}</el-descriptions-item>
          <el-descriptions-item label="料号">{{ detail.product_goods_no || '—' }}</el-descriptions-item>
          <el-descriptions-item label="出库人">{{ detail.operator || '—' }}</el-descriptions-item>
          <el-descriptions-item label="出库时间">{{ detail.created_at || '—' }}</el-descriptions-item>
          <el-descriptions-item label="审核人">{{ detail.approved_by || '—' }}</el-descriptions-item>
          <el-descriptions-item label="审核时间">{{ detail.approved_at || '—' }}</el-descriptions-item>
          <el-descriptions-item label="箱数">{{ detail.box_count }}</el-descriptions-item>
          <el-descriptions-item label="板码数">{{ detail.barcode_total ?? detail.qty }}</el-descriptions-item>
        </el-descriptions>

        <h4 class="sec">箱号（{{ detail?.boxes?.length || 0 }}）</h4>
        <el-collapse v-if="detail?.boxes?.length">
          <el-collapse-item v-for="box in detail.boxes" :key="box.box_id" :name="box.box_no">
            <template #title>
              <span class="box-title">
                {{ box.box_no }}
                <em>{{ box.qty }} 片 · {{ box.status_label || box.status }}</em>
              </span>
            </template>
            <el-table :data="box.barcodes || []" border size="small" max-height="280">
              <el-table-column type="index" label="#" width="48" />
              <el-table-column prop="barcode" label="板码/编码" min-width="180" show-overflow-tooltip />
              <el-table-column prop="operator" label="入库人" width="90" show-overflow-tooltip />
              <el-table-column prop="scanned_at" label="入库时间" width="150" show-overflow-tooltip />
            </el-table>
          </el-collapse-item>
        </el-collapse>
        <el-empty v-else description="本批次暂无箱号" :image-size="64" />
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  approveMergeShipments,
  approveShipment,
  fetchOutboundBatchDetail,
  fetchShipmentRecords,
  reverseApproveShipment,
  type OutboundBatchBox,
  type ShipmentRecordRow,
} from '@/api/packing'
import { isShipApprover } from '@/auth/access'
import { usePageReload } from '@/composables/usePageReload'
import { useAuthStore } from '@/stores/auth'

type Detail = ShipmentRecordRow & {
  boxes?: OutboundBatchBox[]
  box_nos?: string[]
  barcode_total?: number
}

const auth = useAuthStore()
const canApproveShip = computed(() => isShipApprover(auth.user))

const loading = ref(false)
const detailLoading = ref(false)
const acting = ref(false)
const actingId = ref<number | null>(null)
const keyword = ref('')
const status = ref('')
const hint = ref('')
const rows = ref<ShipmentRecordRow[]>([])
const selected = ref<ShipmentRecordRow[]>([])
const drawerOpen = ref(false)
const detail = ref<Detail | null>(null)

const drawerTitle = computed(() =>
  detail.value ? `出库批次 ${detail.value.shipment_no}` : '出库批次明细',
)
const selectedPending = computed(() =>
  selected.value.filter((r) => (r.approval_status || '') === 'pending'),
)

function rowSelectable(row: ShipmentRecordRow) {
  return (row.approval_status || '') === 'pending'
}

function onSelectionChange(list: ShipmentRecordRow[]) {
  selected.value = list
}

async function load() {
  loading.value = true
  try {
    const data = await fetchShipmentRecords({
      keyword: keyword.value.trim(),
      status: status.value,
      limit: 200,
    })
    rows.value = data.items || []
    hint.value = data.barcode_hint || ''
    selected.value = []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function openDetail(row: ShipmentRecordRow) {
  if (!row?.id) return
  drawerOpen.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await fetchOutboundBatchDetail(row.id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '打开明细失败')
  } finally {
    detailLoading.value = false
  }
}

async function refreshDetailIfOpen(id: number) {
  if (drawerOpen.value && detail.value?.id === id) {
    detail.value = await fetchOutboundBatchDetail(id)
  }
}

function onPrint(row: ShipmentRecordRow) {
  if (!row?.id) return
  if ((row.approval_status || '') !== 'approved') {
    ElMessage.warning('请先审核出库批次，再打印送货单')
    return
  }
  const qs = row.slip_id
    ? `slip_id=${encodeURIComponent(String(row.slip_id))}`
    : `id=${encodeURIComponent(String(row.id))}`
  window.open(`/static/ship_print.html?${qs}`, '_blank')
}

async function onApproveOne(row: ShipmentRecordRow) {
  if (!row?.id || !canApproveShip.value) return
  try {
    await ElMessageBox.confirm(
      `确认审核出库批次 ${row.shipment_no}？（${row.box_count || 0} 箱 / ${row.qty || 0} 片）审核后自动生成送货单号，可打印送货单。`,
      '审核出库',
      { type: 'warning', confirmButtonText: '确认出库', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  actingId.value = row.id
  try {
    const res = await approveShipment({ shipment_id: row.id })
    ElMessage.success(res.message || '已审核出库')
    await load()
    await refreshDetailIfOpen(row.id)
    try {
      await ElMessageBox.confirm('是否立即打印送货单？', '打印', {
        confirmButtonText: '打印',
        cancelButtonText: '稍后',
        type: 'success',
      })
      const sid = res.slip_id || row.slip_id
      const qs = sid
        ? `slip_id=${encodeURIComponent(String(sid))}`
        : `id=${encodeURIComponent(String(row.id))}`
      window.open(`/static/ship_print.html?${qs}`, '_blank')
    } catch {
      /* 稍后打印 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  } finally {
    actingId.value = null
  }
}

async function onApproveSelected() {
  const ids = selectedPending.value.map((r) => r.id).filter(Boolean)
  if (!ids.length || !canApproveShip.value) return
  const cust = new Set(selectedPending.value.map((r) => (r.customer_name || '').trim()))
  try {
    await ElMessageBox.confirm(
      cust.size > 1
        ? `已选 ${ids.length} 笔待审，但客户不一致，将逐笔审核（不合并送货单）。继续？`
        : `确认审核选中的 ${ids.length} 笔待审批次？同客户将合并送货单。`,
      '审核出库',
      { type: 'warning', confirmButtonText: '确认出库', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  acting.value = true
  try {
    if (cust.size === 1 && ids.length > 1) {
      const res = await approveMergeShipments(ids)
      ElMessage.success(res.message || '已合并审核')
    } else if (ids.length === 1) {
      const res = await approveShipment({ shipment_id: ids[0] })
      ElMessage.success(res.message || '已审核出库')
    } else {
      for (const id of ids) {
        await approveShipment({ shipment_id: id })
      }
      ElMessage.success(`已逐笔审核 ${ids.length} 批`)
    }
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  } finally {
    acting.value = false
  }
}

async function onReverseOne(row: ShipmentRecordRow) {
  if (!row?.id || !canApproveShip.value) return
  try {
    await ElMessageBox.confirm(
      `反审 ${row.shipment_no}？将回到待审核，不再计入已发货。`,
      '反审',
      { type: 'warning', confirmButtonText: '确认反审', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  actingId.value = row.id
  try {
    const res = await reverseApproveShipment({ shipment_id: row.id })
    ElMessage.success(res.message || '已反审')
    await load()
    await refreshDetailIfOpen(row.id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  } finally {
    actingId.value = null
  }
}

function goPda() {
  window.open('/pda/outbound-batch', '_blank')
}

usePageReload(load)
onMounted(() => {
  void load()
})
</script>

<style scoped>
.erp-page-toolbar {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  align-items: flex-start;
  margin-bottom: 12px;
}
.title-block h2 {
  margin: 0;
  font-size: 18px;
}
.sub {
  margin: 4px 0 0;
  color: #64748b;
  font-size: 13px;
}
.actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.hint {
  margin-bottom: 10px;
}
.drawer-actions {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
}
.meta {
  margin-bottom: 16px;
}
.sec {
  margin: 12px 0 8px;
  font-size: 14px;
}
.box-title {
  display: inline-flex;
  gap: 10px;
  align-items: baseline;
}
.box-title em {
  font-style: normal;
  color: #64748b;
  font-size: 12px;
}
.erp-page-card {
  display: flex;
  flex-direction: column;
  min-height: calc(100vh - 120px);
}
</style>
