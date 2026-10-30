<template>
  <KgwListPage :loading="loading" :total="displayItems.length" :show-search="false" @refresh="load">
    <template #filters>
      <el-input v-model="planNo" clearable size="small" placeholder="生产计划号" style="width: 160px" />
      <el-input v-model="workLine" clearable size="small" placeholder="线体" style="width: 110px" />
      <el-input v-model="workTeam" clearable size="small" placeholder="班组" style="width: 100px" />
      <el-button size="small" type="primary" :loading="creating" :disabled="!planNo.trim()" @click="createFromPlan">
        从计划派工
      </el-button>
      <el-button size="small" type="primary" plain @click="load">查询</el-button>
    </template>

    <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
    <el-table v-loading="loading" :data="displayItems" border stripe size="small" max-height="420" highlight-current-row>
      <el-table-column type="index" label="#" width="48" />
      <el-table-column prop="dispatch_no" label="派工单号" width="150" />
      <el-table-column prop="plan_no" label="生产计划" width="140" />
      <el-table-column prop="so_no" label="销售订单" width="140" />
      <el-table-column prop="work_line" label="线体" width="100" />
      <el-table-column prop="work_team" label="班组" width="90" />
      <el-table-column prop="status_label" label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="row.status === 'confirmed' ? 'success' : 'warning'" size="small" effect="plain">
            {{ row.status_label }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="行/数量/MO" width="130">
        <template #default="{ row }">
          {{ row.line_count ?? '—' }} / {{ row.total_qty ?? '—' }} / {{ row.mo_count ?? 0 }}
        </template>
      </el-table-column>
      <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip />
      <el-table-column label="操作" width="160" fixed="right">
        <template #default="{ row }">
          <el-button v-if="row.status === 'draft'" link type="primary" size="small" @click="doConfirm(row)">
            确认派工
          </el-button>
          <el-button
            v-if="row.status === 'confirmed' && (row.mo_count || 0) > 0"
            link
            type="success"
            size="small"
            @click="goMo(row)"
          >
            去加工单
          </el-button>
          <el-button link type="info" size="small" @click="expand = expand === row.id ? null : row.id">
            {{ expand === row.id ? '收起' : '明细' }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <DetailExportBar v-if="expanded" @export="exportDetail">明细 {{ expanded.dispatch_no }}</DetailExportBar>
    <el-table v-if="expanded" :data="expanded.lines || []" border size="small" max-height="220">
      <el-table-column prop="material_code" label="料号" width="140" />
      <el-table-column prop="material_name" label="品名" min-width="140" />
      <el-table-column prop="qty" label="数量" width="90" />
      <el-table-column prop="work_line" label="线体" width="100" />
      <el-table-column prop="work_team" label="班组" width="90" />
      <el-table-column prop="mo_no" label="生产单" width="140" />
    </el-table>
  </KgwListPage>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { usePageReload } from '@/composables/usePageReload'
import { ElMessage, ElMessageBox } from 'element-plus'
import FlowBacklink from '@/components/FlowBacklink.vue'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import DetailExportBar from '@/components/kgw/DetailExportBar.vue'
import { downloadExcel } from '@/utils/exportExcel'
import {
  confirmDispatch,
  createDispatchFromPlan,
  fetchDispatches,
  type ProductionDispatch } from '@/api/dispatch'

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return n > 0 ? n : undefined
})
const focusQ = computed(() => String(route.query.q || '').trim().toLowerCase())
const loading = ref(false)
const creating = ref(false)
const planNo = ref(String(route.query.plan_no || ''))
const workLine = ref('')
const workTeam = ref('')
const items = ref<ProductionDispatch[]>([])
const expand = ref<number | null>(null)
const expanded = computed(() => items.value.find((x) => x.id === expand.value) || null)
const displayItems = computed(() => {
  const sid = routeSoId.value
  const q = focusQ.value
  let list = items.value
  if (sid) {
    const hit = list.filter((r) => Number(r.so_id || 0) === sid)
    if (hit.length) list = hit
  }
  if (!q) return list
  return list.filter(
    (r) =>
      (r.dispatch_no || '').toLowerCase().includes(q) ||
      (r.plan_no || '').toLowerCase().includes(q) ||
      (r.so_no || '').toLowerCase().includes(q),
  )
})

async function load() {
  loading.value = true
  try {
    const res = await fetchDispatches({
      so_no: focusQ.value || undefined,
      plan_no: planNo.value.trim() || undefined,
    })
    items.value = res.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function goMo(row: ProductionDispatch) {
  const moLine = (row.lines || []).find((l) => l.mo_id || l.mo_no)
  const parts = [
    moLine?.mo_id ? `mo_id=${moLine.mo_id}` : '',
    moLine?.mo_no
      ? `q=${encodeURIComponent(moLine.mo_no)}`
      : row.so_no
        ? `q=${encodeURIComponent(row.so_no)}`
        : '',
    row.so_id || routeSoId.value ? `so_id=${row.so_id || routeSoId.value}` : '',
  ].filter(Boolean)
  await router.push(parts.length ? `/production/orders?${parts.join('&')}` : '/production/orders')
}

async function createFromPlan() {
  creating.value = true
  try {
    const row = await createDispatchFromPlan({
      plan_no: planNo.value.trim(),
      work_line: workLine.value.trim(),
      work_team: workTeam.value.trim() || '甲班' })
    ElMessage.success(`已生成 ${row.dispatch_no}`)
    expand.value = row.id
    await load()
    try {
      await ElMessageBox.confirm('派工单已生成。下一步：确认派工生成加工单。', '下一步', {
        type: 'success',
        confirmButtonText: '确认派工',
        cancelButtonText: '稍后',
      })
      await doConfirm(row)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '派工失败')
  } finally {
    creating.value = false
  }
}

async function doConfirm(row: ProductionDispatch) {
  try {
    const r = await confirmDispatch(row.id)
    ElMessage.success(`${r.dispatch_no} 已派工，生成生产单 ${r.mo_count} 张`)
    expand.value = r.id
    await load()
    try {
      await ElMessageBox.confirm('加工单已生成。下一步：去加工单领料。', '下一步', {
        type: 'success',
        confirmButtonText: '去加工单',
        cancelButtonText: '稍后',
      })
      await goMo(r)
    } catch {
      /* 稍后 */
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
    `派工明细_${row.dispatch_no}`,
    ['料号', '品名', '数量', '线体', '班组', '生产单'],
    lines.map((l) => [l.material_code, l.material_name, l.qty, l.work_line, l.work_team, l.mo_no]),
  )
}

watch(
  () => [route.query.so_id, route.query.plan_no, route.query.q],
  ([, pn]) => {
    if (pn != null && String(pn) !== planNo.value) planNo.value = String(pn)
    void load()
  },
)

usePageReload(load)
</script>
