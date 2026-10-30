<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">物料入库</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            先选客户再扫码入库；库存按客户分库。已审核的单据不能修改，要改先反审核。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-select
            v-model="filterOwner"
            clearable
            filterable
            placeholder="全部客户"
            style="width: 140px"
            @change="load"
          >
            <el-option v-for="c in customers" :key="c.id" :label="c.name" :value="c.id" />
          </el-select>
          <el-input v-model="q" clearable placeholder="料号/单号" style="width: 160px" @keyup.enter="load" />
          <el-button :loading="loading" @click="load">刷新</el-button>
          <el-button v-if="hub?.hub_status === 'ready'" type="success" @click="goPreProduction">
            预生产
          </el-button>
          <el-button @click="openEntry(false)">导入</el-button>
          <el-button @click="openEntry(true)">手动入库</el-button>
          <el-button type="primary" @click="openScan">扫码入库</el-button>
          <el-button type="success" plain @click="openPdaInbound">PDA入库</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <div v-if="hub" class="summary">
          <el-tag :type="hubTag(hub.hub_status)" size="large">{{ hub.hub_status_label }}</el-tag>
          <el-tag>合计 {{ hub.summary.total_lines }} 笔</el-tag>
          <el-tag type="success">采购 {{ hub.summary.purchase_lines }} / {{ hub.summary.purchase_qty }}</el-tag>
          <el-tag type="warning">
            客供 {{ hub.summary.customer_supply_lines }} / {{ hub.summary.customer_supply_qty }}
          </el-tag>
          <el-tag>总量 {{ hub.summary.total_qty }}</el-tag>
        </div>

        <el-table v-loading="loading" :data="docs" row-key="doc_no" border stripe size="small" max-height="calc(100vh - 320px)">
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="doc-edit">
                <div class="doc-edit-bar">
                  <span>货主/客户</span>
                  <el-tag size="small">{{ row.customer_name || row.customer_id || '—' }}</el-tag>
                  <span class="line-count">{{ draftOf(row.doc_no).lines.length }} 行</span>
                  <span v-if="!canEditDoc(row) && hub?.can_edit_owner" class="lock-hint">已审核不能修改，请先反审核</span>
                  <el-button size="small" @click="exportDocLines(row)">导出</el-button>
                  <el-button
                    v-if="row.has_approved"
                    size="small"
                    type="success"
                    plain
                    @click="printDocLabels(row)"
                  >
                    批量打印标签
                  </el-button>
                  <el-button
                    v-if="canEditDoc(row)"
                    type="primary"
                    size="small"
                    :loading="saving === row.doc_no"
                    @click="saveDoc(row.doc_no)"
                  >
                    保存本单
                  </el-button>
                </div>
                <div v-if="!draftOf(row.doc_no).lines.length" class="empty-lines">这张单没有明细</div>
                <table v-else class="line-table">
                  <thead>
                    <tr>
                      <th>料号</th>
                      <th>品名</th>
                      <th>条码号</th>
                      <th class="num">入库数</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="line in draftOf(row.doc_no).lines" :key="line.record_id">
                      <td>
                        <el-input v-model="line.material_code" :disabled="!canEditDoc(row)" size="small" />
                      </td>
                      <td>
                        <el-input v-model="line.material_name" :disabled="!canEditDoc(row)" size="small" />
                      </td>
                      <td>
                        <span class="cell-muted">{{ line.min_pack_no || '—' }}</span>
                      </td>
                      <td class="num">
                        <el-input-number
                          v-model="line.qty"
                          :disabled="!canEditDoc(row)"
                          :min="0.0001"
                          :controls="false"
                          size="small"
                          style="width: 110px"
                        />
                      </td>
                      <td>
                        <el-button
                          v-if="lineApproved(row, line.record_id)"
                          link
                          type="success"
                          size="small"
                          @click="printLineLabel(line.record_id)"
                        >
                          打印标签
                        </el-button>
                        <el-button
                          v-if="canEditDoc(row)"
                          link
                          type="danger"
                          size="small"
                          :loading="deleting === line.record_id"
                          @click="onDeleteLine(row.doc_no, line)"
                        >
                          删除
                        </el-button>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="created_at" label="时间" width="160">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column prop="source_label" label="来源" width="120" />
          <el-table-column prop="doc_no" label="单据号" width="170" />
          <el-table-column label="货主/客户" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.customer_name || row.customer_id || '—' }}</template>
          </el-table-column>
          <el-table-column prop="line_count" label="行数" width="70" />
          <el-table-column prop="qty" label="入库合计" width="100" />
          <el-table-column prop="operator" label="操作人" width="100" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 'approved' ? 'success' : row.status === 'pending' ? 'warning' : 'info'" size="small">
                {{ row.status_label }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="220" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="hub?.can_approve && row.has_pending"
                link
                type="primary"
                size="small"
                :loading="approving === row.doc_no"
                @click="onApprove(row.doc_no)"
              >
                审核
              </el-button>
              <el-button
                v-if="row.has_approved"
                link
                type="success"
                size="small"
                @click="printDocLabels(row)"
              >
                打印标签
              </el-button>
              <el-button
                v-if="hub?.can_approve && row.has_approved"
                link
                type="warning"
                size="small"
                :loading="reversing === row.doc_no"
                @click="onReverse(row.doc_no)"
              >
                反审核
              </el-button>
              <el-button
                v-if="hub?.can_edit_owner"
                link
                type="danger"
                size="small"
                :loading="deletingDoc === row.doc_no"
                @click="onDeleteDoc(row)"
              >
                删除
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
import FlowBacklink from '@/components/FlowBacklink.vue'
import {
  fetchMaterialInbounds,
  approveMaterialInbound,
  reverseMaterialInbound,
  updateMaterialInboundLines,
  deleteMaterialInbounds,
  openMaterialLabelPrint,
  type MaterialInboundHub,
  type MaterialInboundItem } from '@/api/materialInbound'
import { fetchWarehouseCustomers } from '@/api/warehouse'
import { fetchSalesOrder } from '@/api/sales'
import { downloadExcel } from '@/utils/exportExcel'
import { useTabsStore } from '@/stores/tabs'
import type { WarehouseCustomer } from '@/types/warehouse'

type DraftLine = {
  record_id: number
  material_code: string
  material_name: string
  qty: number
  min_pack_no: string
}
type Draft = { customer_id: string; lines: DraftLine[] }
type DocRow = {
  doc_no: string
  created_at: string
  source_label: string
  customer_id: string
  customer_name: string
  operator: string
  line_count: number
  qty: number
  status: string
  status_label: string
  has_pending: boolean
  has_approved: boolean
  lines: MaterialInboundItem[]
}

const loading = ref(false)
const approving = ref('')
const reversing = ref('')
const saving = ref('')
const deleting = ref(0)
const deletingDoc = ref('')
const router = useRouter()
const route = useRoute()
const tabs = useTabsStore()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const q = ref(String(route.query.q || ''))
const soNoFromRoute = ref('')
const filterOwner = ref(String(route.params.ownerCode || '').trim().toUpperCase())
const customers = ref<WarehouseCustomer[]>([])
const hub = ref<MaterialInboundHub | null>(null)
const routeOwner = computed(() => String(route.params.ownerCode || '').trim().toUpperCase())
const drafts = ref<Record<string, Draft>>({})

function withSoQuery(path: string) {
  const parts = [
    routeSoId.value ? `so_id=${routeSoId.value}` : '',
    q.value.trim() ? `q=${encodeURIComponent(q.value.trim())}` : '',
  ].filter(Boolean)
  return parts.length ? `${path}?${parts.join('&')}` : path
}

function goPreProduction() {
  const path = withSoQuery('/planning/pre-production')
  tabs.openTab(path, '预生产计划')
  router.push(path)
}

async function resolveSoNo() {
  if (!routeSoId.value) {
    soNoFromRoute.value = ''
    return
  }
  if (soNoFromRoute.value && q.value && soNoFromRoute.value === q.value.trim()) return
  try {
    const so = await fetchSalesOrder(routeSoId.value)
    soNoFromRoute.value = (so.external_po_no || so.so_no || '').trim()
    if (!q.value.trim() && soNoFromRoute.value) q.value = soNoFromRoute.value
  } catch {
    soNoFromRoute.value = q.value.trim()
  }
}

const docs = computed<DocRow[]>(() => {
  const map = new Map<string, DocRow>()
  for (const item of hub.value?.items || []) {
    const key = item.doc_no || `行${item.record_id}`
    let doc = map.get(key)
    if (!doc) {
      doc = {
        doc_no: key,
        created_at: item.created_at,
        source_label: item.source_label,
        customer_id: item.customer_id,
        customer_name: item.customer_name,
        operator: item.operator,
        line_count: 0,
        qty: 0,
        status: item.status,
        status_label: item.status_label,
        has_pending: false,
        has_approved: false,
        lines: [] }
      map.set(key, doc)
    }
    doc.lines.push(item)
    doc.line_count += 1
    doc.qty = Math.round((doc.qty + Number(item.qty || 0)) * 10000) / 10000
    if (item.status === 'pending') doc.has_pending = true
    if (item.status === 'approved') doc.has_approved = true
    if (!doc.customer_name && item.customer_name) doc.customer_name = item.customer_name
  }
  for (const doc of map.values()) {
    if (doc.has_pending && doc.has_approved) {
      doc.status = 'partial'
      doc.status_label = '部分审核'
    } else if (doc.has_approved) {
      doc.status = 'approved'
      doc.status_label = '已审核'
    } else {
      doc.status = 'pending'
      doc.status_label = '待审核'
    }
  }
  return [...map.values()]
})

function canEditDoc(row: DocRow) {
  return !!hub.value?.can_edit_owner && row.status === 'pending'
}

function lineApproved(row: DocRow, recordId: number) {
  const ln = row.lines.find((x) => x.record_id === recordId)
  return (ln?.status || '') === 'approved'
}

function printLineLabel(recordId: number) {
  try {
    openMaterialLabelPrint({ recordIds: [recordId] })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '无法打开打印')
  }
}

function printDocLabels(row: DocRow) {
  const ids = row.lines.filter((ln) => ln.status === 'approved').map((ln) => ln.record_id)
  if (!ids.length) {
    ElMessage.warning('本单没有已审核行，请先审核')
    return
  }
  try {
    openMaterialLabelPrint({ recordIds: ids, receiptNo: row.doc_no })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '无法打开打印')
  }
}

function draftOf(docNo: string): Draft {
  if (!drafts.value[docNo]) {
    const doc = docs.value.find((d) => d.doc_no === docNo)
    drafts.value[docNo] = {
      customer_id: doc?.customer_id || '',
      lines: (doc?.lines || []).map((ln) => ({
        record_id: ln.record_id,
        material_code: ln.material_code,
        material_name: ln.material_name,
        qty: ln.qty,
        min_pack_no: ln.min_pack_no || '',
      })) }
  }
  return drafts.value[docNo]
}

function rebuildDrafts() {
  const next: Record<string, Draft> = {}
  for (const doc of docs.value) {
    next[doc.doc_no] = {
      customer_id: doc.customer_id || '',
      lines: doc.lines.map((ln) => ({
        record_id: ln.record_id,
        material_code: ln.material_code,
        material_name: ln.material_name,
        qty: ln.qty,
        min_pack_no: ln.min_pack_no || '',
      })) }
  }
  drafts.value = next
}

function openEntry(manual: boolean) {
  const base = manual ? '/warehouse/material-inbounds/manual' : '/warehouse/material-inbounds/import'
  const path = withSoQuery(base)
  const title = manual ? '手动入库' : '导入入库'
  tabs.openTab(path, title)
  router.push(path)
}

function openScan() {
  const base = '/warehouse/material-inbounds/scan'
  const path = withSoQuery(base)
  tabs.openTab(path, '扫码入库')
  router.push(path)
}

function openPdaInbound() {
  // PDA Chrome 对新窗口/弹窗支持差，易白屏；同页跳转更稳
  const path = `${window.location.origin}/pda/inbound`
  ElMessage.info(`请在 PDA Chrome 打开：${path}`)
  void router.push('/pda/inbound')
}

async function load() {
  loading.value = true
  try {
    if (!customers.value.length) {
      customers.value = await fetchWarehouseCustomers()
    }
    await resolveSoNo()
    const owner = (filterOwner.value || routeOwner.value || '').trim()
    hub.value = await fetchMaterialInbounds({
      so_no: soNoFromRoute.value || undefined,
      q: q.value || undefined,
      customer_id: owner || undefined,
      source: undefined,
    })
    rebuildDrafts()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

watch(
  () => routeOwner.value,
  (code) => {
    if (code) filterOwner.value = code
    void load()
  },
)

watch(
  () => [route.query.q, route.query.so_id],
  ([qv]) => {
    if (qv != null) q.value = String(qv)
    void load()
  },
)

usePageReload(load)

async function saveDoc(docNo: string) {
  const draft = draftOf(docNo)
  if (!draft.customer_id) {
    ElMessage.warning('请选择货主')
    return
  }
  saving.value = docNo
  try {
    const res = await updateMaterialInboundLines(
      draft.lines.map((ln) => ({
        record_id: ln.record_id,
        customer_id: draft.customer_id,
        material_code: ln.material_code,
        material_name: ln.material_name,
        qty: Number(ln.qty || 0) })),
    )
    ElMessage.success(`${docNo} 已保存，${res.line_count} 行`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = ''
  }
}

function exportDocLines(row: DocRow) {
  const lines = draftOf(row.doc_no).lines
  if (!lines.length) {
    ElMessage.warning('没有明细可导出')
    return
  }
  downloadExcel(
    `物料入库_${row.doc_no}`,
    ['料号', '品名', '条码号', '入库数'],
    lines.map((ln) => [ln.material_code, ln.material_name, ln.min_pack_no, ln.qty]),
  )
}

async function onApprove(docNo: string) {
  if (!docNo) return
  approving.value = docNo
  try {
    const res = await approveMaterialInbound(docNo)
    ElMessage.success(`${res.receipt_no} 已审核，${res.line_count} 行已入库存`)
    await load()
    try {
      await ElMessageBox.confirm(
        `已审核 ${res.line_count} 行。是否打印物料标签（50×30mm）？`,
        '打印标签',
        {
          type: 'success',
          confirmButtonText: '打印标签',
          cancelButtonText: '稍后',
          distinguishCancelAndClose: true,
        },
      )
      openMaterialLabelPrint({ receiptNo: res.receipt_no || docNo })
    } catch {
      /* 稍后打印 */
    }
    if (hub.value?.hub_status === 'ready') {
      try {
        await ElMessageBox.confirm('物料入库已汇合。下一步：生成预生产计划。', '下一步', {
          type: 'success',
          confirmButtonText: '去预生产',
          cancelButtonText: routeSoId.value ? '订单流程' : '稍后',
          distinguishCancelAndClose: true,
        })
        goPreProduction()
      } catch (e) {
        if (e === 'cancel' && routeSoId.value) {
          const path = `/orders?so_id=${routeSoId.value}`
          tabs.openTab(path, '流程')
          router.push(path)
        }
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  } finally {
    approving.value = ''
  }
}

async function onReverse(docNo: string) {
  if (!docNo) return
  try {
    await ElMessageBox.confirm(`反审核 ${docNo} 后，这张单回到待审核，库存会扣回。料如果已经领走，会失败。`, '反审核', {
      type: 'warning' })
  } catch {
    return
  }
  reversing.value = docNo
  try {
    const res = await reverseMaterialInbound(docNo)
    ElMessage.success(`${res.receipt_no} 已反审核`)
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审核失败')
  } finally {
    reversing.value = ''
  }
}

async function onDeleteLine(docNo: string, line: DraftLine) {
  try {
    await ElMessageBox.confirm(`删除料号 ${line.material_code}？已审核的会扣回库存。`, '删除入库行', { type: 'warning' })
  } catch {
    return
  }
  deleting.value = line.record_id
  try {
    await deleteMaterialInbounds([line.record_id])
    ElMessage.success('已删除')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  } finally {
    deleting.value = 0
  }
}

async function onDeleteDoc(row: DocRow) {
  const ids = row.lines.map((ln) => ln.record_id).filter((id) => id > 0)
  if (!ids.length) return
  try {
    await ElMessageBox.confirm(`删除整张单据 ${row.doc_no}（${ids.length} 行）？已审核的会扣回库存。`, '删除入库单', {
      type: 'warning' })
  } catch {
    return
  }
  deletingDoc.value = row.doc_no
  try {
    await deleteMaterialInbounds(ids)
    ElMessage.success('已删除')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  } finally {
    deletingDoc.value = ''
  }
}

function hubTag(st: string) {
  if (st === 'ready') return 'success'
  if (st === 'partial') return 'warning'
  return 'info'
}

function formatTime(iso: string) {
  if (!iso) return '—'
  return iso.replace('T', ' ').slice(0, 19)
}
</script>

<style scoped>
.summary {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.doc-edit {
  padding: 8px 12px 12px 42px;
  max-height: 420px;
  overflow: auto;
}
.doc-edit-bar {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
  font-size: 13px;
  position: sticky;
  top: 0;
  background: var(--erp-bg, #fff);
  z-index: 1;
}
.line-count,
.lock-hint,
.cell-muted {
  color: var(--erp-text-muted);
}
.empty-lines {
  color: var(--erp-text-muted);
  font-size: 13px;
}
.line-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.line-table th,
.line-table td {
  border: 1px solid var(--el-border-color, #ebeef5);
  padding: 4px 8px;
  text-align: left;
}
.line-table th {
  background: var(--el-fill-color-light, #f5f7fa);
}
.line-table .num {
  width: 130px;
  text-align: right;
}
</style>
