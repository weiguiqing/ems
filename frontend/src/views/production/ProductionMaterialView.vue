<template>
  <KgwListPage
    v-model:keyword="q"
    :loading="loading"
    :total="filteredDocs.length"
    search-placeholder="单号/工单/PCBA/料号/名称"
    :show-search="true"
    @refresh="load"
    @search="noop"
  >
    <template #extra-actions>
      <span class="hint">审核后由仓库按工艺段调拨至 SMT/DIP/组装线边仓；扫码记实发，确认后入对应线边仓。也可在「订单进度」点 SMT/DIP/组装列。</span>
      <el-button size="small" @click="goScan()">扫码发出</el-button>
      <el-button size="small" @click="goLineSide">线边仓</el-button>
      <el-button size="small" @click="goMaterialInbound">物料入库</el-button>
      <el-button size="small" @click="goPurchasePlan">采购计划</el-button>
    </template>

    <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
    <el-table
      v-loading="loading"
      :data="filteredDocs"
      border
      stripe
      size="small"
      height="100%"
      highlight-current-row
      row-key="id"
      :expand-row-keys="expandedKeys"
      @expand-change="onExpandChange"
    >
      <el-table-column type="expand" width="46">
        <template #default="{ row }">
          <div class="mat-expand">
            <div class="mat-order-bar">
              <span>销售单 {{ row.source_so_no || '—' }}</span>
              <span>客户 {{ row.customer_name || row.customer_code || '—' }}</span>
              <span v-if="row.external_po_no">客户PO {{ row.external_po_no }}</span>
              <span>成品 {{ row.pcba_code || '—' }} {{ row.pcba_name || '' }}</span>
              <span>工单数 {{ row.mo_qty ?? '—' }} {{ row.mo_unit || '' }}</span>
              <span v-if="row.delivery_date || row.mo_due_date">交期 {{ row.delivery_date || row.mo_due_date }}</span>
            </div>
            <div class="mat-expand-title">
              发料物料明细 · {{ row.doc_no }}
              <span class="muted">共 {{ (row.lines || []).length }} 行 · {{ row.mount_group_label || '整BOM' }}</span>
            </div>
            <el-table :data="row.lines || []" border size="small" max-height="420">
              <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" />
              <el-table-column prop="material_code" label="物料编码" width="140" show-overflow-tooltip />
              <el-table-column prop="material_name" label="名称" min-width="120" show-overflow-tooltip />
              <el-table-column prop="spec" label="规格" min-width="140" show-overflow-tooltip>
                <template #default="{ row: ln }">{{ ln.spec || '—' }}</template>
              </el-table-column>
              <el-table-column prop="position" label="位号" min-width="100" show-overflow-tooltip />
              <el-table-column prop="qty_per" label="单机用量" width="88" align="right">
                <template #default="{ row: ln }">{{ ln.qty_per != null ? ln.qty_per : '—' }}</template>
              </el-table-column>
              <el-table-column prop="unit" label="单位" width="56" />
              <el-table-column prop="qty" label="计划数" width="84" align="right" />
              <el-table-column prop="received_qty" label="实发数" width="84" align="right">
                <template #default="{ row: ln }">{{ ln.received_qty ?? 0 }}</template>
              </el-table-column>
              <el-table-column label="超发" width="68" align="right">
                <template #default="{ row: ln }">
                  <span v-if="overIssue(ln) > 0" style="color: #b88230">{{ overIssue(ln) }}</span>
                  <span v-else class="muted">—</span>
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-if="!(row.lines || []).length" description="无明细行" :image-size="48" />
          </div>
        </template>
      </el-table-column>
      <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" />
      <el-table-column prop="source_so_no" label="销售单号" width="130" show-overflow-tooltip>
        <template #default="{ row }">{{ row.source_so_no || '—' }}</template>
      </el-table-column>
      <el-table-column prop="customer_name" label="客户" width="120" show-overflow-tooltip>
        <template #default="{ row }">{{ row.customer_name || row.customer_code || '—' }}</template>
      </el-table-column>
      <el-table-column prop="external_po_no" label="客户PO" width="120" show-overflow-tooltip>
        <template #default="{ row }">{{ row.external_po_no || '—' }}</template>
      </el-table-column>
      <el-table-column prop="pcba_code" label="成品/PCBA" width="140" show-overflow-tooltip />
      <el-table-column prop="pcba_name" label="成品名称" min-width="140" show-overflow-tooltip>
        <template #default="{ row }">{{ row.pcba_name || '—' }}</template>
      </el-table-column>
      <el-table-column label="工单数" width="88" align="right">
        <template #default="{ row }">{{ row.mo_qty != null ? row.mo_qty : '—' }}</template>
      </el-table-column>
      <el-table-column prop="mo_no" label="工单号" width="140" show-overflow-tooltip />
      <el-table-column prop="doc_no" label="发料单号" width="140" show-overflow-tooltip />
      <el-table-column label="工艺段" width="88">
        <template #default="{ row }">{{ row.mount_group_label || '整BOM' }}</template>
      </el-table-column>
      <el-table-column label="目标线边仓" width="110" show-overflow-tooltip>
        <template #default="{ row }">{{ row.line_wh_name || lineWhByGroup(row) || '—' }}</template>
      </el-table-column>
      <el-table-column label="物料行" width="72" align="right">
        <template #default="{ row }">{{ (row.lines || []).length }}</template>
      </el-table-column>
      <el-table-column label="类型" width="88">
        <template #default="{ row }">{{ KIND_LABEL[row.kind] || row.kind }}</template>
      </el-table-column>
      <el-table-column label="状态" width="130">
        <template #default="{ row }">
          <el-tag :type="statusTag(row)" size="small">{{ statusText(row) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="320" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openDoc(row)">打开</el-button>
          <el-button v-if="row.status === 'draft' && can('prd-pick', 'audit')" link type="success" size="small" @click="onAudit(row)">
            审核
          </el-button>
          <el-button v-if="row.status === 'audited' && canReceive" link type="primary" size="small" @click="goScan(row)">
            {{ issueBtn(row) }}发出
          </el-button>
          <el-button v-if="row.status === 'received' && can('prd-pick', 'audit')" link type="warning" size="small" @click="onPost(row)">
            确认入线边
          </el-button>
          <el-button
            v-if="row.status === 'confirmed' && !(row.dept_received || row.dept_received_at)"
            link
            type="success"
            size="small"
            @click="goDeptReceive(row)"
          >
            线边领料
          </el-button>
          <el-button v-if="canReverse(row) && can('prd-pick', 'unaudit')" link type="info" size="small" @click="onReverse(row)">
            反审
          </el-button>
          <el-button v-if="canVoid(row) && can('prd-pick', 'delete')" link type="danger" size="small" @click="onVoid(row)">
            删除
          </el-button>
          <el-button
            v-if="row.next_path"
            link
            type="primary"
            size="small"
            @click="router.push(mergeSoPath(row.next_path, row.source_so_id || routeSoId))"
          >
            去{{ row.next_label || '工序' }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-empty
      v-if="!loading && !filteredDocs.length"
      description="暂无调拨发料单。请先到 PMC → 生产计划：审核后再点下达。已下达的加工单打开本页会按 SMT/DIP/组装自动补生成发料草稿。"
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
          <el-descriptions-item label="类型">{{ KIND_LABEL[current.kind] || current.kind }}</el-descriptions-item>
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
          <el-button v-if="current.status === 'received' && can('prd-pick', 'audit')" type="warning" @click="onPost(current)">确认入线边</el-button>
          <el-button v-if="canReverse(current) && can('prd-pick', 'unaudit')" @click="onReverse(current)">反审</el-button>
          <el-button v-if="canVoid(current) && can('prd-pick', 'delete')" type="danger" plain @click="onVoid(current)">删除</el-button>
        </div>
      </template>
    </el-drawer>
  </KgwListPage>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import { downloadExcel } from '@/utils/exportExcel'
import {
  approveMaterialDoc,
  fetchMaterialDoc,
  fetchMaterialDocs,
  postMaterialDoc,
  reverseMaterialDoc,
  voidMaterialDoc,
  type MaterialDoc,
} from '@/api/production'
import { fetchSalesOrder } from '@/api/sales'
import { usePerms } from '@/composables/usePerms'
import { useAuthStore } from '@/stores/auth'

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

function statusText(row: MaterialDoc) {
  if (row.status === 'confirmed') {
    return row.dept_received || row.dept_received_at ? '已领出' : '待领出'
  }
  return STATUS_LABEL[row.status] || row.status
}

function statusTag(row: MaterialDoc | string): 'success' | 'warning' | 'info' | 'primary' | 'danger' {
  const st = typeof row === 'string' ? row : row.status
  if (st === 'draft') return 'warning'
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
const loading = ref(false)
const q = ref(String(route.query.q || ''))
const rows = ref<MaterialDoc[]>([])
const drawerOpen = ref(false)
const current = ref<MaterialDoc | null>(null)
const expandedKeys = ref<number[]>([])
const drawerTitle = computed(() => (current.value ? `发料单 ${current.value.doc_no}` : '发料单'))

function onExpandChange(_row: MaterialDoc, expanded: MaterialDoc[]) {
  expandedKeys.value = expanded.map((r) => r.id)
}

/** 列表刷新后只丢掉已不存在的展开行，避免自动收起。 */
function pruneExpanded() {
  const idSet = new Set(rows.value.map((r) => r.id))
  const next = expandedKeys.value.filter((id) => idSet.has(id))
  if (next.length !== expandedKeys.value.length) expandedKeys.value = next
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

function goDeptReceive(row: MaterialDoc) {
  const g = (row.mount_group || groupFromLabel(row) || 'SMT').toUpperCase()
  const bin = g.includes('DIP') ? 'LS-DIP' : g.includes('ASSY') || g.includes('组装') ? 'LS-ASSY' : 'LS-SMT'
  void router.push(`/warehouse/line-side?tab=receive&bin=${bin}&doc_id=${row.id}`)
}

function goScan(row?: MaterialDoc) {
  const doc = row || current.value
  const g = (doc?.mount_group || groupFromLabel(doc) || 'SMT').toUpperCase()
  const group = g.includes('DIP') ? 'DIP' : g.includes('ASSY') || g.includes('组装') ? 'ASSY' : 'SMT'
  if (doc?.id && doc.status === 'audited') {
    void router.push(`/scan/warehouse/pick?doc_id=${doc.id}&group=${group}`)
    return
  }
  const mo = Number(doc?.mo_id || route.query.mo_id || 0)
  const q = mo > 0 ? `mo_id=${mo}&group=${group}` : `group=${group}`
  void router.push(`/scan/warehouse/pick?${q}`)
}

function groupFromLabel(doc?: MaterialDoc | null) {
  return doc?.mount_group_label || ''
}

const KIND_LABEL: Record<string, string> = { issue: '调拨发料', supplement: '补料调拨', return: '线边退仓' }
const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  audited: '已审核待发',
  received: '已发出待入线边',
  confirmed: '已调入线边仓',
  void: '作废',
}

/** 一单=一工艺段调拨；按料号搜索时仍能命中含该料的单据 */
const filteredDocs = computed(() => {
  const sid = routeSoId.value
  const k = q.value.trim().toLowerCase()
  let list = rows.value
  if (sid) {
    const hit = list.filter((doc) => Number(doc.source_so_id || 0) === sid)
    if (hit.length) list = hit
  }
  if (!k) return list
  return list.filter((doc) => {
    const head = [
      doc.doc_no,
      doc.mo_no,
      doc.pcba_code,
      doc.pcba_name,
      doc.source_so_no,
      doc.customer_name,
      doc.customer_code,
      doc.external_po_no,
      doc.kind,
      STATUS_LABEL[doc.status] || doc.status,
    ]
    if (head.some((x) => String(x || '').toLowerCase().includes(k))) return true
    return (doc.lines || []).some((ln) =>
      [ln.material_code, ln.material_name, ln.spec, ln.position].some((x) =>
        String(x || '').toLowerCase().includes(k),
      ),
    )
  })
})

function noop() {}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    const moId = Number(route.query.mo_id || 0)
    rows.value = (await fetchMaterialDocs(moId > 0 ? { mo_id: moId } : {})).items || []
    pruneExpanded()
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
    ElMessage.success('已审核，请去扫码发出')
    if (current.value?.id === row.id) current.value = doc
    await load()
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
  async ([qv, , , id]) => {
    if (qv != null) q.value = String(qv)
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
</style>
