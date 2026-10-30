<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">{{ isReturn ? '采购退货' : '采购入库 / 验收' }}</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            {{
              isReturn
                ? '不合格确认退货（不入 RAW 原料仓）'
                : '仅合格数量过账入 RAW 原料仓；过账生成应付挂钩点'
            }}
          </p>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-button @click="load">刷新</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-table
          v-if="!isReturn"
          v-loading="loading"
          :data="displayReceipts"
          border
          stripe
          size="small"
          highlight-current-row
          :row-class-name="rowClassName"
        >
          <el-table-column prop="receipt_no" label="入库单号" width="150" />
          <el-table-column prop="po_no" label="采购单" width="140" />
          <el-table-column prop="warehouse_code" label="仓库" width="90" />
          <el-table-column prop="status" label="状态" width="90" />
          <el-table-column label="行摘要" min-width="180">
            <template #default="{ row }">
              {{ (row.lines || []).map((l) => `${l.material_code}×${l.qty}`).join('；') }}
            </template>
          </el-table-column>
          <el-table-column label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.status === 'draft'" link type="success" :loading="acting === row.id" @click="onPost(row)">
                过账入库
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-table
          v-else
          v-loading="loading"
          :data="displayReturns"
          border
          stripe
          size="small"
          highlight-current-row
          :row-class-name="rowClassName"
        >
          <el-table-column prop="return_no" label="退货单号" width="150" />
          <el-table-column prop="po_no" label="采购单" width="140" />
          <el-table-column prop="warehouse_code" label="仓" width="90" />
          <el-table-column prop="status" label="状态" width="90" />
          <el-table-column label="行摘要" min-width="180">
            <template #default="{ row }">
              {{ (row.lines || []).map((l) => `${l.material_code}×${l.qty}`).join('；') }}
            </template>
          </el-table-column>
          <el-table-column label="操作" width="120" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.status === 'draft'" link type="danger" :loading="acting === row.id" @click="onConfirm(row)">
                确认退货
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  confirmReturn,
  fetchReceipts,
  fetchReturns,
  postReceipt,
  type ReceiptDoc,
  type ReturnDoc } from '@/api/purchase'
import { fetchSalesOrder } from '@/api/sales'
import FlowBacklink from '@/components/FlowBacklink.vue'

const route = useRoute()
const router = useRouter()
const isReturn = computed(() => route.meta.purchaseKind === 'return')
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
const loading = ref(false)
const acting = ref<number | ''>('')
const receipts = ref<ReceiptDoc[]>([])
const returns = ref<ReturnDoc[]>([])
const focusId = computed(() => Number(route.query.id || 0) || 0)
const focusQ = computed(() => String(route.query.q || '').trim().toLowerCase())

const displayReceipts = computed(() => {
  const id = focusId.value
  const q = focusQ.value
  if (!id && !q) return receipts.value
  const hit = receipts.value.filter(
    (r) => (id > 0 && r.id === id) || (q && (r.receipt_no || '').toLowerCase().includes(q)),
  )
  return hit.length ? hit : receipts.value
})

const displayReturns = computed(() => {
  const id = focusId.value
  const q = focusQ.value
  if (!id && !q) return returns.value
  const hit = returns.value.filter(
    (r) => (id > 0 && r.id === id) || (q && (r.return_no || '').toLowerCase().includes(q)),
  )
  return hit.length ? hit : returns.value
})

function rowClassName({ row }: { row: { id: number } }) {
  return focusId.value > 0 && row.id === focusId.value ? 'is-focus-doc' : ''
}

async function load() {
  loading.value = true
  try {
    if (isReturn.value) returns.value = (await fetchReturns()).items || []
    else receipts.value = (await fetchReceipts()).items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function onPost(row: ReceiptDoc) {
  acting.value = row.id
  try {
    await postReceipt(row.id)
    ElMessage.success('已过账入 RAW 原料仓')
    await load()
    try {
      await ElMessageBox.confirm('采购已入 RAW。下一步：到物料入库汇合核对，再进预生产。', '下一步', {
        type: 'success',
        confirmButtonText: '去物料入库',
        cancelButtonText: '稍后',
      })
      const parts = [routeSoId.value ? `so_id=${routeSoId.value}` : ''].filter(Boolean)
      // 汇合按 so_id 种子 external_po||so_no；无 so_id 时用入库单号（勿用 po_no）
      if (routeSoId.value) {
        try {
          const so = await fetchSalesOrder(routeSoId.value)
          const seed = (so.external_po_no || so.so_no || '').trim()
          if (seed) parts.push(`q=${encodeURIComponent(seed)}`)
        } catch {
          if (row.receipt_no) parts.push(`q=${encodeURIComponent(row.receipt_no)}`)
        }
      } else if (row.receipt_no) {
        parts.push(`q=${encodeURIComponent(row.receipt_no)}`)
      }
      await router.push(
        parts.length ? `/warehouse/material-inbounds?${parts.join('&')}` : '/warehouse/material-inbounds',
      )
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '过账失败')
  } finally {
    acting.value = ''
  }
}

async function onConfirm(row: ReturnDoc) {
  acting.value = row.id
  try {
    await confirmReturn(row.id)
    ElMessage.success('退货已确认')
    await load()
    try {
      await ElMessageBox.confirm('退货已确认。可回采购单继续跟其它到货，或回订单流程。', '下一步', {
        type: 'success',
        confirmButtonText: routeSoId.value ? '订单流程' : '去采购单',
        cancelButtonText: '稍后',
        distinguishCancelAndClose: true,
      })
      if (routeSoId.value) {
        await router.push(`/orders?so_id=${routeSoId.value}`)
      } else {
        const parts = [
          row.po_no ? `q=${encodeURIComponent(row.po_no)}` : '',
        ].filter(Boolean)
        await router.push(parts.length ? `/purchase/orders?${parts.join('&')}` : '/purchase/orders')
      }
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    acting.value = ''
  }
}

usePageReload(load)
watch(isReturn, load)
watch(
  () => [route.query.so_id, route.query.id, route.query.q],
  () => {
    void load()
  },
)
</script>

<style scoped>
:deep(tr.is-focus-doc > td.el-table__cell) {
  background: #eff6ff !important;
}
</style>
