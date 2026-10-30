<template>
  <KgwListPage :loading="loading" :total="items.length" :show-search="false" @refresh="load">
    <template #filters>
      <el-input
        v-model="soNo"
        clearable
        size="small"
        placeholder="销售单号"
        style="width: 180px"
        @keyup.enter="checkReady"
      />
      <el-button size="small" :loading="readyLoading" @click="checkReady">检查汇合</el-button>
      <el-button size="small" type="primary" :loading="creating" :disabled="!readiness?.ready" @click="createPlan">
        从订单生成
      </el-button>
      <el-button size="small" type="primary" plain @click="load">查询</el-button>
    </template>

    <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
    <div v-if="readiness" class="ready-bar">
      <el-tag :type="readiness.ready ? 'success' : 'warning'" size="small">
        {{ readiness.inbound_hub_label || (readiness.ready ? '可生成' : '未就绪') }}
      </el-tag>
      <span>{{ readiness.so_no }} · {{ readiness.customer_name || '—' }} · {{ readiness.message }}</span>
    </div>

    <el-table v-loading="loading" :data="items" border stripe size="small" max-height="400" highlight-current-row>
      <el-table-column type="index" label="#" width="48" />
      <el-table-column prop="plan_no" label="计划号" width="150" />
      <el-table-column prop="so_no" label="销售订单" width="140" />
      <el-table-column prop="customer_name" label="客户" width="120" show-overflow-tooltip />
      <el-table-column prop="status_label" label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="statusTag(row.status)" size="small" effect="plain">{{ row.status_label }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="inbound_hub_label" label="入库汇合" width="110" />
      <el-table-column label="行数/数量" width="110">
        <template #default="{ row }">{{ row.line_count ?? '—' }} / {{ row.total_qty ?? '—' }}</template>
      </el-table-column>
      <el-table-column prop="created_by" label="创建人" width="100" />
      <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip />
      <el-table-column label="操作" width="160" fixed="right">
        <template #default="{ row }">
          <el-button v-if="row.status === 'draft'" link type="primary" size="small" @click="confirmPlan(row)">
            确认
          </el-button>
          <el-button link type="info" size="small" @click="expand = expand === row.id ? null : row.id">
            {{ expand === row.id ? '收起' : '明细' }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <DetailExportBar v-if="expanded" @export="exportDetail">明细 {{ expanded.plan_no }}</DetailExportBar>
    <el-table v-if="expanded" :data="expanded.lines || []" border size="small" max-height="200">
      <el-table-column prop="material_code" label="料号" width="160" />
      <el-table-column prop="material_name" label="品名" min-width="160" />
      <el-table-column prop="qty" label="数量" width="100" />
      <el-table-column prop="unit" label="单位" width="80" />
      <el-table-column prop="due_date" label="交期" width="120" />
    </el-table>
  </KgwListPage>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import DetailExportBar from '@/components/kgw/DetailExportBar.vue'
import { downloadExcel } from '@/utils/exportExcel'
import { fetchSalesOrder } from '@/api/sales'
import {
  createPreProductionFromSo,
  fetchPreProductionPlans,
  fetchPreProductionReadiness,
  setPreProductionStatus,
  type PreProductionPlan,
  type PreProductionReadiness } from '@/api/preProduction'

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const loading = ref(false)
const readyLoading = ref(false)
const creating = ref(false)
const soNo = ref(String(route.query.q || ''))
const readiness = ref<PreProductionReadiness | null>(null)
const items = ref<PreProductionPlan[]>([])
const expand = ref<number | null>(null)
const expanded = computed(() => items.value.find((x) => x.id === expand.value) || null)

function statusTag(st: string) {
  if (st === 'confirmed' || st === 'released') return 'success'
  if (st === 'void') return 'info'
  return 'warning'
}

let offeredCreateFromReady = false

async function maybeOfferCreateFromReady() {
  if (offeredCreateFromReady) return
  if (Number(route.query.id || 0) > 0) return
  if (!readiness.value?.ready) return
  if (items.value.some((p) => p.status !== 'void')) return
  offeredCreateFromReady = true
  try {
    await ElMessageBox.confirm('物料汇合已就绪。是否生成预生产计划？', '生成预生产', {
      type: 'info',
      confirmButtonText: '生成',
      cancelButtonText: '稍后',
    })
    await createPlan()
  } catch {
    /* 稍后 */
  }
}

async function checkReady() {
  if (!soNo.value.trim()) {
    ElMessage.warning('请输入销售单号')
    return
  }
  readyLoading.value = true
  try {
    readiness.value = await fetchPreProductionReadiness(soNo.value.trim())
    await maybeOfferCreateFromReady()
  } catch (e) {
    readiness.value = null
    ElMessage.error(e instanceof Error ? e.message : '检查失败')
  } finally {
    readyLoading.value = false
  }
}

async function load() {
  loading.value = true
  try {
    const res = await fetchPreProductionPlans({ so_no: soNo.value.trim() || undefined })
    items.value = res.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function goProductionPlan(row?: PreProductionPlan) {
  const sid = row?.so_id || routeSoId.value || readiness.value?.so_id
  const qv = row?.so_no || soNo.value.trim()
  const parts = [
    sid ? `so_id=${sid}` : '',
    qv ? `q=${encodeURIComponent(qv)}` : '',
  ].filter(Boolean)
  await router.push(parts.length ? `/planning/production-plan?${parts.join('&')}` : '/planning/production-plan')
}

async function goMcKitting(row?: PreProductionPlan) {
  const sid = row?.so_id || routeSoId.value || readiness.value?.so_id
  const qv = row?.so_no || soNo.value.trim()
  const parts = [
    sid ? `so_id=${sid}` : '',
    qv ? `q=${encodeURIComponent(qv)}` : '',
  ].filter(Boolean)
  const kitParts = [...parts, 'open=kit']
  await router.push(`/orders?${kitParts.join('&')}`)
}

async function createPlan() {
  creating.value = true
  try {
    const plan = await createPreProductionFromSo({
      so_no: soNo.value.trim(),
      so_id: routeSoId.value,
    })
    ElMessage.success(`已生成 ${plan.plan_no}`)
    expand.value = plan.id
    await load()
    await checkReady()
    try {
      await ElMessageBox.confirm('预生产计划已生成。下一步：确认后下推生产计划。', '下一步', {
        type: 'success',
        confirmButtonText: '确认本单',
        cancelButtonText: '稍后',
      })
      await confirmPlan(plan)
    } catch {
      /* 稍后：已展开明细 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '生成失败')
  } finally {
    creating.value = false
  }
}

async function confirmPlan(row: PreProductionPlan) {
  try {
    await setPreProductionStatus(row.id, 'confirmed')
    ElMessage.success(`${row.plan_no} 已确认`)
    await load()
    try {
      await ElMessageBox.confirm('预生产已确认。下一步：物料齐套锁料，再下推加工单。', '下一步', {
        type: 'success',
        confirmButtonText: '去齐套',
        cancelButtonText: '去生产计划',
        distinguishCancelAndClose: true,
      })
      await goMcKitting(row)
    } catch (e) {
      if (e === 'cancel') await goProductionPlan(row)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '确认失败')
  }
}

function exportDetail() {
  const row = expanded.value
  const lines = row?.lines || []
  if (!row || !lines.length) {
    ElMessage.warning('没有明细可导出')
    return
  }
  downloadExcel(
    `预生产计划明细_${row.plan_no}`,
    ['料号', '品名', '数量', '单位', '交期'],
    lines.map((l) => [l.material_code, l.material_name, l.qty, l.unit, l.due_date]),
  )
}

function focusPlanFromQuery() {
  const id = Number(route.query.id || 0)
  if (id > 0) expand.value = id
}

async function bootstrapFromRoute() {
  if (routeSoId.value && !soNo.value.trim()) {
    try {
      const so = await fetchSalesOrder(routeSoId.value)
      const no = (so.external_po_no || so.so_no || '').trim()
      if (no) soNo.value = no
    } catch {
      /* ignore */
    }
  }
  await load()
  focusPlanFromQuery()
  if (soNo.value.trim()) await checkReady()
}

watch(
  () => [route.query.so_id, route.query.q, route.query.id],
  async ([sid, qv]) => {
    offeredCreateFromReady = false
    if (qv != null && String(qv)) soNo.value = String(qv)
    if (sid && !soNo.value.trim()) {
      try {
        const so = await fetchSalesOrder(Number(sid))
        const no = (so.external_po_no || so.so_no || '').trim()
        if (no) soNo.value = no
      } catch {
        /* ignore */
      }
    }
    await load()
    focusPlanFromQuery()
    if (soNo.value.trim()) await checkReady()
  },
)

usePageReload(load)
onMounted(() => {
  void bootstrapFromRoute()
})
</script>

<style scoped>
.ready-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin: 8px 10px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
</style>
