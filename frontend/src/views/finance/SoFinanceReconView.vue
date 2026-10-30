<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">核算对账</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            按销售订单勾稽出货、应收、退货与收款，核销后关账
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <el-input v-model="soNo" clearable placeholder="销售单号" style="width: 180px" @keyup.enter="load" />
          <el-button :loading="loading" type="primary" @click="load">查询</el-button>
          <el-button
            :loading="settling"
            :disabled="!hub || hub.hub_status === 'closed' || (hub.summary?.ar_open || 0) <= 0"
            @click="onSettle"
          >
            一键收款核销
          </el-button>
          <el-button
            type="success"
            :loading="closing"
            :disabled="!hub || hub.hub_status !== 'ready'"
            @click="onClose"
          >
            对账关账
          </el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <FlowBacklink v-if="routeSoId || hub?.so_id" :so-id="routeSoId || hub?.so_id" :so-no="soNo || hub?.so_no" />
        <div v-if="readyShown.length" style="margin-bottom: 12px">
          <div style="margin-bottom: 6px; font-size: 13px">待对账 {{ readyShown.length }}</div>
          <el-table :data="readyShown" border size="small" max-height="220">
            <el-table-column prop="so_no" label="订单" width="150" />
            <el-table-column prop="customer_name" label="客户" min-width="140" />
            <el-table-column prop="delivery_no" label="发货单" width="150" />
            <el-table-column prop="ar_amount" label="应收" width="90" />
            <el-table-column prop="ar_open" label="未收" width="90" />
            <el-table-column prop="hub_status_label" label="状态" width="100" />
            <el-table-column label="操作" width="80">
              <template #default="{ row }">
                <el-button link type="primary" @click="openSo(row.so_no)">打开</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
        <div v-if="hub" class="summary">
          <el-tag :type="hubTag(hub.hub_status)" size="large">{{ hub.hub_status_label }}</el-tag>
          <el-tag>{{ hub.so_no }} · {{ hub.customer_name || '—' }} · SO={{ hub.so_status }}</el-tag>
          <el-tag>订单额 {{ hub.summary.order_amount }}</el-tag>
          <el-tag type="warning">应收 {{ hub.summary.ar_amount }} / 已收 {{ hub.summary.ar_settled }} / 未收 {{ hub.summary.ar_open }}</el-tag>
          <el-tag>发货 {{ hub.summary.delivery_count }} · 退货 {{ hub.summary.return_count }} · 收款单 {{ hub.summary.receipt_count }}</el-tag>
          <el-tag v-if="hub.recon?.recon_no" type="success">对账单 {{ hub.recon.recon_no }}</el-tag>
        </div>

        <h4 v-if="hub" style="margin: 16px 0 8px">应收明细</h4>
        <el-table v-if="hub" :data="hub.ar_items" border size="small" max-height="220">
          <el-table-column label="来源单号" width="150">
            <template #default="{ row }">
              <el-button v-if="row.source_no" link type="primary" @click="goIssueByNo(row.source_no)">
                {{ row.source_no }}
              </el-button>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="amount" label="应收" width="100" />
          <el-table-column prop="settled_amount" label="已收" width="100" />
          <el-table-column prop="open_amount" label="未收" width="100" />
          <el-table-column prop="status" label="状态" width="100" />
        </el-table>

        <h4 v-if="hub" style="margin: 16px 0 8px">发货 / 退货</h4>
        <el-table v-if="hub" :data="hub.deliveries" border size="small" max-height="180" style="margin-bottom: 12px">
          <el-table-column label="发货单" width="150">
            <template #default="{ row }">
              <el-button link type="primary" @click="goDelivery(row)">{{ row.delivery_no }}</el-button>
            </template>
          </el-table-column>
          <el-table-column label="出库单" width="150">
            <template #default="{ row }">
              <el-button v-if="row.issue_no" link type="primary" @click="goIssueByNo(row.issue_no)">
                {{ row.issue_no }}
              </el-button>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="100" />
        </el-table>
        <el-table v-if="hub" :data="hub.returns" border size="small" max-height="180">
          <el-table-column label="退货单" width="150">
            <template #default="{ row }">
              <el-button link type="primary" @click="goReturn(row)">{{ row.return_no }}</el-button>
            </template>
          </el-table-column>
          <el-table-column prop="defect_kind" label="不良" width="100" />
          <el-table-column prop="branch" label="回流分支" width="100" />
          <el-table-column prop="flow_doc_no" label="回流单据" width="150" />
          <el-table-column prop="status" label="状态" width="100" />
        </el-table>

        <el-empty
          v-if="!loading && !hub && !readyShown.length"
          description="暂无待对账订单。发货确认后会出现在此；也可输入销售单号查询。"
          :image-size="72"
        />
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
import { closeSoRecon, fetchReconReady, fetchSoRecon, settleSoRecon, type SoFinanceHub } from '@/api/soFinanceRecon'

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const loading = ref(false)
const settling = ref(false)
const closing = ref(false)
const soNo = ref(String(route.query.so_no || ''))
const hub = ref<SoFinanceHub | null>(null)
/** 防止每次刷新都弹关账确认 */
let offeredCloseFor = ''
const ready = ref<Array<{
  so_id: number
  so_no: string
  customer_name: string
  hub_status_label: string
  delivery_no: string
  ar_amount: number
  ar_open: number
}>>([])
const readyShown = computed(() => {
  const sid = routeSoId.value
  const no = soNo.value.trim().toLowerCase()
  let list = ready.value
  if (sid) {
    const hit = list.filter((r) => Number(r.so_id || 0) === sid)
    if (hit.length) list = hit
  } else if (no) {
    const hit = list.filter((r) => (r.so_no || '').toLowerCase().includes(no))
    if (hit.length) list = hit
  }
  return list
})

function hubTag(st: string) {
  if (st === 'closed' || st === 'ready') return 'success'
  return 'warning'
}

async function loadReady() {
  try {
    ready.value = (await fetchReconReady()).items || []
  } catch {
    ready.value = []
  }
}

function openSo(no: string) {
  soNo.value = no
  void load()
}

function reconSoTail() {
  const sid = hub.value?.so_id || routeSoId.value
  return sid ? `so_id=${sid}` : ''
}

function goDelivery(row: { id: number; delivery_no: string }) {
  const parts = [
    row.id ? `id=${row.id}` : '',
    row.delivery_no ? `q=${encodeURIComponent(row.delivery_no)}` : '',
    reconSoTail(),
  ].filter(Boolean)
  void router.push(parts.length ? `/shipping/deliveries?${parts.join('&')}` : '/shipping/deliveries')
}

function goIssueByNo(no: string) {
  const parts = [
    no ? `q=${encodeURIComponent(no)}` : '',
    reconSoTail(),
  ].filter(Boolean)
  void router.push(parts.length ? `/shipping/issues?${parts.join('&')}` : '/shipping/issues')
}

function goReturn(row: { id: number; return_no: string }) {
  const parts = [
    row.id ? `id=${row.id}` : '',
    row.return_no ? `q=${encodeURIComponent(row.return_no)}` : '',
    reconSoTail(),
  ].filter(Boolean)
  void router.push(parts.length ? `/aftersales/returns?${parts.join('&')}` : '/aftersales/returns')
}

async function load() {
  await loadReady()
  const no = soNo.value.trim()
  const sid = routeSoId.value
  if (!no && !sid) {
    hub.value = null
    const scoped = readyShown.value
    if (scoped.length === 1) {
      soNo.value = scoped[0].so_no
      await load()
      return
    }
    return
  }
  loading.value = true
  try {
    hub.value = await fetchSoRecon({ so_no: no || undefined, so_id: sid })
    if (hub.value?.so_no && !soNo.value.trim()) soNo.value = hub.value.so_no
    const closeKey = String(hub.value?.so_id || sid || soNo.value || '')
    if (hub.value?.hub_status === 'ready' && closeKey && offeredCloseFor !== closeKey) {
      offeredCloseFor = closeKey
      try {
        await ElMessageBox.confirm('本单已可对账关账。是否立即关账闭环？', '下一步', {
          type: 'success',
          confirmButtonText: '去关账',
          cancelButtonText: '稍后',
        })
        await onClose()
      } catch {
        /* 稍后 */
      }
    }
  } catch (e) {
    hub.value = null
    ElMessage.error(e instanceof Error ? e.message : '查询失败')
  } finally {
    loading.value = false
  }
}

async function onSettle() {
  settling.value = true
  try {
    const r = await settleSoRecon(soNo.value.trim())
    ElMessage.success(`已收款 ${r.receipt_no} 金额 ${r.amount}`)
    hub.value = r.hub
    await loadReady()
    if (r.hub?.hub_status === 'ready') {
      try {
        await ElMessageBox.confirm('收款已核销，本单可对账关账。下一步：关账闭环。', '下一步', {
          type: 'success',
          confirmButtonText: '去关账',
          cancelButtonText: '稍后',
        })
        await onClose()
      } catch {
        /* 稍后 */
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '核销失败')
  } finally {
    settling.value = false
  }
}

async function onClose() {
  closing.value = true
  try {
    const r = await closeSoRecon(soNo.value.trim())
    ElMessage.success(`对账关账 ${(r.recon as { recon_no?: string }).recon_no || ''}`)
    hub.value = r.hub
    await loadReady()
    try {
      await ElMessageBox.confirm('本单已闭环。下一步：回订单流程，或打开全链路跟踪。', '完成', {
        type: 'success',
        confirmButtonText: '订单流程',
        cancelButtonText: '全链路跟踪',
        distinguishCancelAndClose: true,
      })
      const sid = hub.value?.so_id || routeSoId.value
      await router.push(sid ? `/orders?so_id=${sid}&open=flow` : '/orders?open=flow')
    } catch (e) {
      if (e === 'cancel') {
        const sid = hub.value?.so_id || routeSoId.value
        const parts = [
          soNo.value.trim() ? `q=${encodeURIComponent(soNo.value.trim())}` : '',
          sid ? `so_id=${sid}` : '',
          sid ? `highlight=${sid}` : '',
        ].filter(Boolean)
        await router.push(parts.length ? `/orders?${parts.join('&')}` : '/orders')
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '关账失败')
  } finally {
    closing.value = false
  }
}

watch(
  () => [route.query.so_no, route.query.so_id],
  ([no]) => {
    if (no) soNo.value = String(no)
    void load()
  },
)

usePageReload(load)
</script>

<style scoped>
.summary {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}
</style>
