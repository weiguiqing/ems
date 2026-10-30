<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">销售退货 / 不良回流</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            出库/发货下推 → 确认回库 → 判定内部/来料不良 → 返工生产 或 IQC 复检（亦可补发/补货）
          </p>
        </div>
        <div style="display: flex; gap: 8px">
          <el-button @click="load">刷新</el-button>
          <el-button type="primary" @click="fromOpen = true">从出库单退货</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
        <el-table
          v-loading="loading"
          :data="displayRows"
          border
          stripe
          size="small"
          highlight-current-row
          :row-class-name="rowClassName"
        >
          <el-table-column prop="return_no" label="退货单号" width="140" />
          <el-table-column prop="so_no" label="销售订单" width="130" />
          <el-table-column prop="issue_no" label="出库单" width="130" />
          <el-table-column prop="status" label="状态" width="90" />
          <el-table-column label="不良判定" width="100">
            <template #default="{ row }">{{ row.defect_kind_label || row.defect_kind || '—' }}</template>
          </el-table-column>
          <el-table-column prop="branch" label="分支" width="90" />
          <el-table-column prop="flow_doc_no" label="回流单据" width="140" />
          <el-table-column label="行摘要" min-width="140">
            <template #default="{ row }">
              {{ (row.lines || []).map((l) => `${l.material_code}×${l.qty}`).join('；') }}
            </template>
          </el-table-column>
          <el-table-column label="操作" width="360" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.status === 'draft'" link type="success" @click="onConfirm(row)">确认退货</el-button>
              <el-button
                v-if="row.status === 'confirmed' && row.branch === 'none' && !row.defect_kind"
                link
                @click="onDefect(row, 'internal')"
              >
                判内部不良
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' && row.branch === 'none' && !row.defect_kind"
                link
                @click="onDefect(row, 'incoming')"
              >
                判来料不良
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' && row.branch === 'none' && row.defect_kind === 'internal'"
                link
                type="danger"
                @click="onRework(row)"
              >
                回流返工
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' && row.branch === 'none' && row.defect_kind === 'incoming'"
                link
                type="warning"
                @click="onIqc(row)"
              >
                回流IQC
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' && row.branch === 'none'"
                link
                type="warning"
                @click="onReissue(row)"
              >
                补发
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' && row.branch === 'none'"
                link
                type="primary"
                @click="onReplenish(row)"
              >
                补货生产
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
    <el-dialog v-model="fromOpen" title="从销售出库单退货" width="400px" destroy-on-close>
      <el-form label-width="100px">
        <el-form-item label="出库单ID"><el-input-number v-model="issueId" :min="1" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="fromOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onFromIssue">下推</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import FlowBacklink from '@/components/FlowBacklink.vue'
import {
  confirmSalesReturn,
  createReturnFromIssue,
  fetchSalesReturns,
  iqcReturn,
  reissueReturn,
  replenishReturn,
  reworkReturn,
  setReturnDefect,
  type SalesReturn } from '@/api/aftersales'

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const loading = ref(false)
const saving = ref(false)
const fromOpen = ref(false)
const issueId = ref(1)
const rows = ref<SalesReturn[]>([])
const focusId = computed(() => Number(route.query.id || 0) || 0)
const focusQ = computed(() => String(route.query.q || '').trim().toLowerCase())

const displayRows = computed(() => {
  const id = focusId.value
  const q = focusQ.value
  const sid = routeSoId.value
  let list = rows.value
  if (sid) {
    const hit = list.filter((r) => Number(r.so_id || 0) === sid)
    if (hit.length) list = hit
  }
  if (!id && !q) return list
  const hit = list.filter(
    (r) =>
      (id > 0 && r.id === id) ||
      (q &&
        ((r.return_no || '').toLowerCase().includes(q) ||
          (r.so_no || '').toLowerCase().includes(q) ||
          (r.issue_no || '').toLowerCase().includes(q))),
  )
  return hit.length ? hit : list
})

function rowClassName({ row }: { row: SalesReturn }) {
  return focusId.value > 0 && row.id === focusId.value ? 'is-focus-doc' : ''
}

async function offerReturnHandoff(
  row: SalesReturn,
  r: SalesReturn,
  kind: 'rework' | 'iqc' | 'reissue' | 'replenish',
) {
  const soId = r.so_id || row.so_id || routeSoId.value
  const soNo = r.so_no || row.so_no || ''
  try {
    if (kind === 'rework' || kind === 'replenish') {
      await ElMessageBox.confirm(
        kind === 'rework' ? '已回流返工。下一步：打开加工单。' : '补货生产单已建。下一步：打开加工单。',
        '下一步',
        { type: 'success', confirmButtonText: '去加工单', cancelButtonText: '稍后' },
      )
      const moId = r.replenish_mo_id || r.flow_doc_id
      const parts = [
        moId ? `mo_id=${moId}` : '',
        r.flow_doc_no || soNo ? `q=${encodeURIComponent(r.flow_doc_no || soNo)}` : '',
        soId ? `so_id=${soId}` : '',
      ].filter(Boolean)
      await router.push(parts.length ? `/production/orders?${parts.join('&')}` : '/production/orders')
    } else if (kind === 'iqc') {
      await ElMessageBox.confirm('已回流 IQC。下一步：打开送检判定。', '下一步', {
        type: 'success',
        confirmButtonText: '去送检',
        cancelButtonText: '稍后',
      })
      const parts = [
        r.flow_doc_id ? `id=${r.flow_doc_id}` : '',
        r.flow_doc_no ? `q=${encodeURIComponent(r.flow_doc_no)}` : '',
        soId ? `so_id=${soId}` : '',
      ].filter(Boolean)
      await router.push(parts.length ? `/purchase/inspect?${parts.join('&')}` : '/purchase/inspect')
    } else if (kind === 'reissue') {
      await ElMessageBox.confirm('补发出库已建。下一步：打开出库单。', '下一步', {
        type: 'success',
        confirmButtonText: '去出库',
        cancelButtonText: '稍后',
      })
      const parts = [
        r.reissue_issue_id ? `id=${r.reissue_issue_id}` : '',
        soNo ? `q=${encodeURIComponent(soNo)}` : '',
        soId ? `so_id=${soId}` : '',
      ].filter(Boolean)
      await router.push(parts.length ? `/shipping/issues?${parts.join('&')}` : '/shipping/issues')
    }
  } catch {
    /* 稍后 */
  }
}

async function load() {
  loading.value = true
  try {
    rows.value = (await fetchSalesReturns()).items || []
    await maybeBootstrapFromIssue()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

const autoFromIssue = ref(false)

async function maybeBootstrapFromIssue() {
  const want = String(route.query.create || '') === '1'
  const iid = Number(route.query.issue_id || 0)
  if (!want || autoFromIssue.value) return
  if (iid > 0) {
    autoFromIssue.value = true
    issueId.value = iid
    await onFromIssue()
    const next = { ...route.query }
    delete next.create
    await router.replace({ query: next })
    return
  }
  if (routeSoId.value && !displayRows.value.length) {
    autoFromIssue.value = true
    fromOpen.value = true
    const next = { ...route.query }
    delete next.create
    await router.replace({ query: next })
  }
}

async function onFromIssue() {
  saving.value = true
  try {
    const r = await createReturnFromIssue(issueId.value)
    ElMessage.success(`已建 ${r.return_no}`)
    fromOpen.value = false
    await load()
    const parts = [
      `id=${r.id}`,
      routeSoId.value ? `so_id=${routeSoId.value}` : '',
      r.return_no || r.so_no ? `q=${encodeURIComponent(r.return_no || r.so_no || '')}` : '',
    ].filter(Boolean)
    await router.replace(`/aftersales/returns?${parts.join('&')}`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  } finally {
    saving.value = false
  }
}

async function onConfirm(row: SalesReturn) {
  try {
    await confirmSalesReturn(row.id)
    ElMessage.success('退货已确认回库')
    await load()
    try {
      await ElMessageBox.confirm('退货已确认。下一步：判定缺陷并分流（返工/IQC/补发），或回订单流程。', '下一步', {
        type: 'success',
        confirmButtonText: '留在本页判定',
        cancelButtonText: routeSoId.value || row.so_id ? '订单流程' : '稍后',
        distinguishCancelAndClose: true,
      })
    } catch (e) {
      if (e === 'cancel') {
        const sid = routeSoId.value || row.so_id
        if (sid) await router.push(`/orders?so_id=${sid}`)
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onDefect(row: SalesReturn, kind: 'internal' | 'incoming') {
  try {
    await setReturnDefect(row.id, kind)
    ElMessage.success(kind === 'internal' ? '已判定：内部不良' : '已判定：来料不良')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onRework(row: SalesReturn) {
  try {
    const r = await reworkReturn(row.id)
    ElMessage.success(`已回流返工 ${r.flow_doc_no || r.replenish_mo_id}`)
    await load()
    await offerReturnHandoff(row, r, 'rework')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onIqc(row: SalesReturn) {
  try {
    const r = await iqcReturn(row.id)
    ElMessage.success(`已回流 IQC ${r.flow_doc_no}`)
    await load()
    await offerReturnHandoff(row, r, 'iqc')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReissue(row: SalesReturn) {
  try {
    const r = await reissueReturn(row.id)
    ElMessage.success(`已补发 出库#${r.reissue_issue_id} 发货#${r.reissue_delivery_id}`)
    await load()
    await offerReturnHandoff(row, r, 'reissue')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function onReplenish(row: SalesReturn) {
  try {
    const r = await replenishReturn(row.id)
    ElMessage.success(`已建补货生产单 #${r.replenish_mo_id}`)
    await load()
    await offerReturnHandoff(row, r, 'replenish')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

usePageReload(load)

watch(
  () => [route.query.so_id, route.query.q, route.query.id, route.query.create, route.query.issue_id],
  () => {
    const iid = Number(route.query.issue_id || 0)
    if (iid > 0) issueId.value = iid
    if (String(route.query.create || '') === '1') autoFromIssue.value = false
    void load()
  },
)
</script>
