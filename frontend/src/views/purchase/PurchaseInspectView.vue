<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">采购入库送检</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            IQC 判定合格/不合格 → 合格生成入库单，不合格生成退货单
          </p>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-button @click="load">刷新</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-table
          v-loading="loading"
          :data="displayRows"
          border
          stripe
          size="small"
          highlight-current-row
          :row-class-name="rowClassName"
        >
          <el-table-column prop="inspect_no" label="送检单号" width="150" />
          <el-table-column prop="po_no" label="采购单" width="140" />
          <el-table-column prop="status" label="状态" width="90" />
          <el-table-column prop="result" label="结果" width="90" />
          <el-table-column label="行摘要" min-width="200">
            <template #default="{ row }">
              {{ (row.lines || []).map((l) => `${l.material_code} 送${l.qty}/合${l.pass_qty}/不${l.fail_qty}`).join('；') }}
            </template>
          </el-table-column>
          <el-table-column label="操作" width="280" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.status === 'draft'" link type="primary" @click="openJudge(row)">IQC判定</el-button>
              <el-button
                v-if="row.status === 'judged' && (row.result === 'pass' || row.result === 'partial')"
                link
                type="success"
                @click="onReceipt(row)"
              >
                生成入库
              </el-button>
              <el-button
                v-if="row.status === 'judged' && (row.result === 'fail' || row.result === 'partial')"
                link
                type="danger"
                @click="onReturn(row)"
              >
                生成退货
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <el-dialog v-model="judgeOpen" title="IQC 判定" width="640px" destroy-on-close>
      <el-table :data="judgeLines" border size="small">
        <el-table-column prop="material_code" label="料号" width="120" />
        <el-table-column prop="qty" label="送检量" width="90" />
        <el-table-column label="合格" width="120">
          <template #default="{ row }"><el-input-number v-model="row.pass_qty" :min="0" :max="row.qty" size="small" /></template>
        </el-table-column>
        <el-table-column label="不合格" width="120">
          <template #default="{ row }"><el-input-number v-model="row.fail_qty" :min="0" :max="row.qty" size="small" /></template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="judgeOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onJudge">提交判定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createReceiptFromInspect,
  createReturnFromInspect,
  fetchInspects,
  judgeInspect,
  type InspectDoc } from '@/api/purchase'
import FlowBacklink from '@/components/FlowBacklink.vue'

const router = useRouter()
const route = useRoute()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
const loading = ref(false)
const saving = ref(false)
const rows = ref<InspectDoc[]>([])
const judgeOpen = ref(false)
const currentId = ref(0)
const judgeLines = ref<Array<{ line_id: number; material_code: string; qty: number; pass_qty: number; fail_qty: number }>>([])
const focusQ = computed(() => String(route.query.q || '').trim().toLowerCase())
const focusId = computed(() => Number(route.query.id || 0) || 0)

const displayRows = computed(() => {
  const q = focusQ.value
  const id = focusId.value
  let list = rows.value
  if (q) {
    const hit = list.filter(
      (r) =>
        (r.inspect_no || '').toLowerCase().includes(q) ||
        (r.po_no || '').toLowerCase().includes(q),
    )
    if (hit.length) list = hit
  }
  if (id > 0) {
    const hit = list.filter((r) => r.id === id)
    if (hit.length) list = hit
  }
  return list
})

function rowClassName({ row }: { row: InspectDoc }) {
  return focusId.value > 0 && row.id === focusId.value ? 'is-focus-doc' : ''
}

async function load() {
  loading.value = true
  try {
    rows.value = (await fetchInspects()).items || []
    await focusFromQuery()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function openJudge(row: InspectDoc) {
  currentId.value = row.id
  judgeLines.value = (row.lines || []).map((l) => ({
    line_id: l.id,
    material_code: l.material_code,
    qty: l.qty,
    pass_qty: l.qty,
    fail_qty: 0 }))
  judgeOpen.value = true
}

async function onJudge() {
  saving.value = true
  const id = currentId.value
  const passSum = judgeLines.value.reduce((s, l) => s + Number(l.pass_qty || 0), 0)
  const failSum = judgeLines.value.reduce((s, l) => s + Number(l.fail_qty || 0), 0)
  try {
    await judgeInspect(
      id,
      judgeLines.value.map((l) => ({ line_id: l.line_id, pass_qty: l.pass_qty, fail_qty: l.fail_qty })),
    )
    ElMessage.success('已判定')
    judgeOpen.value = false
    await load()
    const row = rows.value.find((r) => r.id === id)
    if (!row) return
    if (passSum > 0) {
      try {
        await ElMessageBox.confirm('判定完成。下一步：合格生成入库单并过账。', '下一步', {
          type: 'success',
          confirmButtonText: '生成入库',
          cancelButtonText: failSum > 0 ? '先建退货' : '稍后',
          distinguishCancelAndClose: true,
        })
        await onReceipt(row)
      } catch (e) {
        if (e === 'cancel' && failSum > 0) await onReturn(row)
      }
    } else if (failSum > 0) {
      try {
        await ElMessageBox.confirm('判定全部不合格。下一步：生成退货单。', '下一步', {
          type: 'warning',
          confirmButtonText: '生成退货',
          cancelButtonText: '稍后',
        })
        await onReturn(row)
      } catch {
        /* 稍后 */
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '判定失败')
  } finally {
    saving.value = false
  }
}

async function onReceipt(row: InspectDoc) {
  try {
    const r = await createReceiptFromInspect(row.id)
    ElMessage.success(`已建入库单 ${r.receipt_no}`)
    try {
      await ElMessageBox.confirm('入库单已生成。下一步：过账入 RAW。', '下一步', {
        type: 'success',
        confirmButtonText: '打开入库单',
        cancelButtonText: '稍后',
      })
    } catch {
      /* 稍后仍跳转定位 */
    }
    const parts = [
      `id=${r.id}`,
      routeSoId.value ? `so_id=${routeSoId.value}` : '',
      r.receipt_no || row.po_no ? `q=${encodeURIComponent(r.receipt_no || row.po_no || '')}` : '',
    ].filter(Boolean)
    await router.push(`/purchase/receipt?${parts.join('&')}`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReturn(row: InspectDoc) {
  try {
    const r = await createReturnFromInspect(row.id)
    ElMessage.success(`已建退货单 ${r.return_no}`)
    try {
      await ElMessageBox.confirm('退货单已生成。下一步：确认退货。', '下一步', {
        type: 'success',
        confirmButtonText: '打开退货单',
        cancelButtonText: '稍后',
      })
    } catch {
      /* 稍后仍跳转定位 */
    }
    const parts = [
      `id=${r.id}`,
      routeSoId.value ? `so_id=${routeSoId.value}` : '',
      r.return_no || row.po_no ? `q=${encodeURIComponent(r.return_no || row.po_no || '')}` : '',
    ].filter(Boolean)
    await router.push(`/purchase/return?${parts.join('&')}`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function focusFromQuery() {
  const id = Number(route.query.id || 0)
  if (!id) return
  const hit = rows.value.find((r) => r.id === id)
  if (!hit) return
  if (hit.status === 'draft') openJudge(hit)
}

watch(
  () => [route.query.so_id, route.query.q, route.query.id],
  () => {
    void load()
  },
)

usePageReload(async () => {
  await load()
  await focusFromQuery()
})
</script>

<style scoped>
:deep(tr.is-focus-doc > td.el-table__cell) {
  background: #eff6ff !important;
}
</style>
