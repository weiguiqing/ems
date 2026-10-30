<template>
  <ShipFlowShell
    :title="pageKindLabel"
    subtitle="生产完工合格 → 生成入库单 → 审核入成品仓 → 再出库发货"
    step="inbound"
    :loading="loading"
    :so-id="routeSoId"
    ready-title="可入库"
    :ready-count="readyShown.length"
    list-title="入库单"
    :list-count="filtered.length"
    :stats="stats"
  >
    <template #toolbar>
      <el-input
        v-model="q"
        clearable
        size="small"
        placeholder="入库单号/加工单/料号"
        style="width: 200px"
        @keyup.enter="load"
      />
      <el-button size="small" :loading="loading" @click="load">刷新</el-button>
    </template>

    <template v-if="readyShown.length" #ready>
      <el-table :data="readyShown" border size="small" max-height="200">
        <el-table-column prop="mo_no" label="加工单" width="150" />
        <el-table-column prop="so_no" label="订单" width="140" />
        <el-table-column prop="material_code" label="料号" min-width="120" show-overflow-tooltip />
        <el-table-column prop="last_label" label="最后一道" width="90" />
        <el-table-column prop="ready_qty" label="合格" width="70" align="right" />
        <el-table-column prop="posted_qty" label="已入" width="70" align="right" />
        <el-table-column prop="can_qty" label="可入" width="70" align="right" />
        <el-table-column label="操作" width="160">
          <template #default="{ row }">
            <el-button link type="primary" @click="onCreate(row)">生成入库单</el-button>
            <el-button link @click="openFusion(row.mo_id, row.mo_no)">链路</el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <el-table
      :data="filtered"
      border
      stripe
      size="small"
      :height="mainTableHeight"
      highlight-current-row
      @row-click="openDoc"
    >
      <el-table-column prop="receipt_no" label="入库单号" width="150" />
      <el-table-column prop="mo_no" label="加工单" width="140" />
      <el-table-column prop="material_code" label="料号" min-width="120" show-overflow-tooltip />
      <el-table-column prop="qty" label="数量" width="90" align="right" />
      <el-table-column label="直接出库" width="88" align="center">
        <template #default="{ row }">{{ row.direct_outbound ? '是' : '否' }}</template>
      </el-table-column>
      <el-table-column prop="status" label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="docAuditTagType(row.status)" size="small" effect="plain">
            {{ docAuditLabel(row.status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="72">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click.stop="openDoc(row)">打开</el-button>
        </template>
      </el-table-column>
    </el-table>

    <template #extra>
      <el-drawer v-model="drawerOpen" :title="drawerTitle" size="720px" destroy-on-close>
        <template v-if="current">
          <el-descriptions :column="2" size="small" border>
            <el-descriptions-item label="入库单号">{{ current.receipt_no }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              <el-tag :type="docAuditTagType(current.status)" size="small">
                {{ docAuditLabel(current.status) }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="加工单">{{ current.mo_no || '—' }}</el-descriptions-item>
            <el-descriptions-item label="料号">{{ current.material_code || '—' }}</el-descriptions-item>
            <el-descriptions-item label="数量">{{ current.qty }}</el-descriptions-item>
            <el-descriptions-item label="直接出库">
              {{ current.direct_outbound ? '是' : '否' }}
            </el-descriptions-item>
          </el-descriptions>
          <div class="drawer-actions">
            <el-button @click="exportDoc">导出</el-button>
            <el-button v-if="current.mo_id" @click="openFusion(current.mo_id, current.mo_no)">
              全链路
            </el-button>
            <el-button v-if="current.status === 'draft'" type="success" @click="onApprove(current)">
              审核
            </el-button>
            <el-button v-if="current.status === 'posted'" type="warning" @click="onReverse(current)">
              反审
            </el-button>
            <el-button v-if="current.status === 'posted'" type="primary" @click="onShip(current)">
              去出库
            </el-button>
          </div>
        </template>
      </el-drawer>
      <MoFusionDrawer v-model="fusionOpen" :mo-id="fusionMoId" :title="fusionTitle" />
    </template>
  </ShipFlowShell>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import MoFusionDrawer from '@/components/production/MoFusionDrawer.vue'
import ShipFlowShell from '@/components/shipping/ShipFlowShell.vue'
import { docAuditLabel, docAuditTagType } from '@/utils/docAudit'
import { downloadExcel } from '@/utils/exportExcel'
import {
  approveFg,
  createFgFromScan,
  fetchFgReady,
  fetchFgReceipt,
  fetchFgReceipts,
  reverseFg,
  type FgDoc,
} from '@/api/production'
import { createIssueFromFg, fetchSalesIssues, type SalesIssue } from '@/api/shipping'

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const routeCategory = computed(() => {
  const c = String(route.query.category || '').trim().toLowerCase()
  if (c === 'board' || c === 'pcba') return 'board'
  if (c === 'finished' || c === 'fg') return 'finished'
  return ''
})
const pageKindLabel = computed(() => {
  if (routeCategory.value === 'board') return 'PCBA入库'
  if (routeCategory.value === 'finished') return '成品入库'
  return '生产入库'
})
const loading = ref(false)
const q = ref(String(route.query.q || ''))
const rows = ref<FgDoc[]>([])
const drawerOpen = ref(false)
const current = ref<FgDoc | null>(null)
const drawerTitle = computed(() =>
  current.value ? `${pageKindLabel.value} ${current.value.receipt_no}` : pageKindLabel.value,
)
const fusionOpen = ref(false)
const fusionMoId = ref(0)
const fusionTitle = ref('全链路')
const mainTableHeight = ref(360)
const ready = ref<
  Array<{
    mo_id: number
    mo_no: string
    source_so_id?: number | null
    so_no: string
    order_category?: string
    material_code: string
    last_label: string
    ready_qty: number
    posted_qty: number
    can_qty: number
  }>
>([])

function syncTableHeight() {
  mainTableHeight.value = Math.max(260, window.innerHeight - (readyShown.value.length ? 420 : 320))
}

function matchCategory(cat: string | undefined | null) {
  const want = routeCategory.value
  if (!want) return true
  const c = String(cat || 'board').trim().toLowerCase()
  if (want === 'board') return c === 'board' || c === 'pcba' || !c
  if (want === 'finished') return c === 'finished' || c === 'self_purchase'
  return true
}

const filtered = computed(() => {
  const sid = routeSoId.value
  const k = q.value.trim().toLowerCase()
  let list = rows.value.filter((r) => matchCategory(r.order_category))
  if (sid) {
    const hit = list.filter((r) => Number(r.source_so_id || 0) === sid)
    if (hit.length) list = hit
  }
  if (!k) return list
  return list.filter((r) =>
    [r.receipt_no, r.mo_no, r.material_code, r.status].some((x) =>
      String(x || '').toLowerCase().includes(k),
    ),
  )
})

const readyShown = computed(() => {
  const sid = routeSoId.value
  const k = q.value.trim().toLowerCase()
  let list = ready.value.filter((r) => matchCategory(r.order_category))
  if (sid) {
    const byId = list.filter((r) => Number(r.source_so_id || 0) === sid)
    if (byId.length || list.some((r) => r.source_so_id != null && Number(r.source_so_id) > 0)) {
      list = byId
    } else if (k) {
      list = list.filter((r) => (r.so_no || '').toLowerCase().includes(k))
    }
  } else if (k) {
    list = list.filter((r) =>
      [r.mo_no, r.so_no, r.material_code].some((x) => String(x || '').toLowerCase().includes(k)),
    )
  }
  return list
})

const stats = computed(() => {
  const draft = filtered.value.filter((r) => r.status === 'draft').length
  const posted = filtered.value.filter((r) => r.status === 'posted').length
  return [
    { label: '可入库', value: readyShown.value.length, hot: readyShown.value.length > 0 },
    { label: '草稿', value: draft },
    { label: '已入库', value: posted },
  ]
})

function openFusion(moId: number, moNo?: string) {
  if (!moId) return
  fusionMoId.value = moId
  fusionTitle.value = `全链路 · ${moNo || moId}`
  fusionOpen.value = true
}

let offeredCreateFromReady = false

async function maybeOfferCreateFromReady() {
  if (offeredCreateFromReady || !routeSoId.value) return
  if (Number(route.query.id || 0) > 0) return
  const readyForSo = readyShown.value
  if (!readyForSo.length) return
  const hasDraft = filtered.value.some((r) => r.status === 'draft')
  if (hasDraft) return
  offeredCreateFromReady = true
  const wantCreate = String(route.query.create || '') === '1'
  try {
    if (!wantCreate) {
      await ElMessageBox.confirm(`本单可生成${pageKindLabel.value}。是否一键建单？`, '生成入库', {
        type: 'info',
        confirmButtonText: '生成',
        cancelButtonText: '稍后',
      })
    }
    await onCreate(readyForSo[0])
  } catch {
    /* 稍后 */
  }
}

async function load() {
  loading.value = true
  try {
    const [fg, wait] = await Promise.all([fetchFgReceipts(), fetchFgReady()])
    rows.value = fg.items || []
    ready.value = wait.items || []
    syncTableHeight()
    await maybeOfferCreateFromReady()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function onCreate(row: { mo_id: number }) {
  try {
    const fg = await createFgFromScan(row.mo_id)
    ElMessage.success('已生成入库单，请过账')
    await load()
    try {
      await ElMessageBox.confirm('入库单已生成。下一步：打开并过账。', '下一步', {
        type: 'success',
        confirmButtonText: '打开入库单',
        cancelButtonText: '稍后',
      })
      await openDoc(fg)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '失败')
  }
}

async function pushIssueDoc(issue: SalesIssue, row: FgDoc) {
  const qq = encodeURIComponent(row.mo_no || issue.so_no || q.value || '')
  const parts = [`id=${issue.id}`]
  if (qq) parts.push(`q=${qq}`)
  const sid = issue.so_id || routeSoId.value
  if (sid) parts.push(`so_id=${sid}`)
  await router.push(`/shipping/issues?${parts.join('&')}`)
}

async function onShip(row: FgDoc) {
  try {
    const issue = await createIssueFromFg(row.id)
    ElMessage.success(`已建出库单 ${issue.issue_no}`)
    await pushIssueDoc(issue, row)
  } catch (e) {
    const msg = e instanceof Error ? e.message : '失败'
    const m = msg.match(/已有出库单\s*(\S+)/)
    if (m) {
      try {
        const { items } = await fetchSalesIssues({ q: m[1] })
        const hit = (items || []).find((x) => x.status !== 'void')
        if (hit) {
          await pushIssueDoc(hit, row)
          return
        }
      } catch {
        /* fall through */
      }
    }
    ElMessage.error(msg)
  }
}

async function openDoc(row: FgDoc) {
  try {
    current.value = await fetchFgReceipt(row.id)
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
  if (!doc) return
  downloadExcel(`${pageKindLabel.value}_${doc.receipt_no}`, ['加工单', '成品编码', '数量', '直接出库'], [
    [doc.mo_no, doc.material_code, doc.qty, doc.direct_outbound ? '是' : '否'],
  ])
}

async function onApprove(row: FgDoc) {
  try {
    const doc = await approveFg(row.id)
    ElMessage.success('已审核入库')
    if (current.value?.id === row.id) current.value = doc
    await load()
    try {
      await ElMessageBox.confirm('入库已过账。下一步：建/打开销售出库单。', '下一步', {
        type: 'success',
        confirmButtonText: '去销售出库',
        cancelButtonText: '稍后',
      })
      await onShip(doc)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  }
}

async function onReverse(row: FgDoc) {
  try {
    await ElMessageBox.confirm(`反审入库单 ${row.receipt_no}？`, '反审', { type: 'warning' })
  } catch {
    return
  }
  try {
    const doc = await reverseFg(row.id)
    ElMessage.success('已反审')
    if (current.value?.id === row.id) current.value = doc
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  }
}

onMounted(() => {
  syncTableHeight()
  window.addEventListener('resize', syncTableHeight)
})
onUnmounted(() => window.removeEventListener('resize', syncTableHeight))
usePageReload(load)
watch(
  () => [route.query.q, route.query.so_id, route.query.create, route.query.category],
  ([qv]) => {
    if (qv != null) q.value = String(qv)
    offeredCreateFromReady = false
    void load()
  },
)
watch(
  () => route.query.id,
  async (id) => {
    const n = Number(id || 0)
    if (n > 0 && current.value?.id !== n) {
      try {
        current.value = await fetchFgReceipt(n)
        drawerOpen.value = true
      } catch {
        /* ignore */
      }
    }
  },
  { immediate: true },
)
watch(readyShown, () => syncTableHeight())
</script>

<style scoped>
.drawer-actions {
  margin-top: 16px;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
</style>
