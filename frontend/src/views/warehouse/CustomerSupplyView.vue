<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">订单物料核实</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            对照本单物料与客户货主库存是否齐料。料往往早已物料入库；齐料后走齐套/领料。未齐请先入客户货主。
          </p>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-input
            v-model="q"
            clearable
            placeholder="核实单 / SO / 客户"
            style="width: 200px"
            @keyup.enter="load"
          />
          <el-button type="primary" :loading="loading" @click="load">刷新</el-button>
          <el-button
            v-if="routeSoId"
            type="warning"
            :loading="creatingFromSo"
            @click="onCreateFromSo"
          >
            一键按单建核实
          </el-button>
          <el-button type="success" @click="openCreate">新建核实</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-alert
          v-if="routeSoId && !loading && !rows.length"
          type="warning"
          :closable="false"
          show-icon
          style="margin-bottom: 12px"
          title="本单尚无订单物料核实"
        >
          <div style="margin-top: 6px">
            可按采购计划/BOM 客供行一键预填新建。
            <el-button type="warning" size="small" style="margin-left: 8px" @click="onCreateFromSo">
              一键按单建核实
            </el-button>
            <el-button size="small" style="margin-left: 8px" @click="openCreate">手工预填</el-button>
          </div>
        </el-alert>
        <el-table
          v-loading="loading"
          :data="displayRows"
          border
          stripe
          size="small"
          highlight-current-row
          :row-class-name="rowClassName"
        >
          <el-table-column prop="cs_no" label="核实单号" width="150" />
          <el-table-column prop="so_no" label="销售单" width="140" />
          <el-table-column prop="customer_name" label="客户" width="140" show-overflow-tooltip />
          <el-table-column prop="customer_code" label="货主" width="110" />
          <el-table-column prop="status" label="状态" width="90" />
          <el-table-column label="明细" width="120">
            <template #default="{ row }">
              <span class="line-count">{{ (row.lines || []).length }} 行</span>
              <el-button
                link
                type="primary"
                :disabled="!(row.lines || []).length"
                @click="openLines(row)"
              >
                展开
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="360" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.status === 'draft'"
                link
                type="primary"
                :loading="acting === `${row.id}:confirm`"
                @click="onConfirm(row)"
              >
                确认
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' || row.status === 'judged' || row.status === 'closed'"
                link
                type="success"
                :loading="acting === `${row.id}:post`"
                @click="onPost(row)"
              >
                入仓
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' || row.status === 'judged'"
                link
                type="warning"
                @click="openJudge(row)"
              >
                登记不合格
              </el-button>
              <el-button
                v-if="row.status === 'confirmed' || row.status === 'judged' || row.status === 'closed'"
                link
                type="danger"
                :loading="acting === `${row.id}:return`"
                @click="onReturn(row)"
              >
                退客户
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <el-dialog v-model="createOpen" title="新建订单物料核实" width="720px" destroy-on-close>
      <el-form label-width="100px" size="small">
        <el-form-item label="客户编码" required>
          <el-input v-model="createForm.customer_code" placeholder="货主，必填真实客户编码" />
        </el-form-item>
        <el-form-item label="客户名称">
          <el-input v-model="createForm.customer_name" />
        </el-form-item>
        <el-form-item label="销售单号">
          <el-input v-model="createForm.so_no" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="createForm.remark" />
        </el-form-item>
      </el-form>
      <el-table :data="createForm.lines" border size="small">
        <el-table-column label="料号" min-width="140">
          <template #default="{ row }">
            <el-input v-model="row.material_code" size="small" />
          </template>
        </el-table-column>
        <el-table-column label="名称" min-width="120">
          <template #default="{ row }">
            <el-input v-model="row.material_name" size="small" />
          </template>
        </el-table-column>
        <el-table-column label="数量" width="120">
          <template #default="{ row }">
            <el-input-number v-model="row.qty" :min="0" size="small" />
          </template>
        </el-table-column>
        <el-table-column label="" width="70">
          <template #default="{ $index }">
            <el-button
              link
              type="danger"
              @click="createForm.lines.splice($index, 1)"
              :disabled="createForm.lines.length <= 1"
            >
              删
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-button
        size="small"
        style="margin-top: 8px"
        @click="createForm.lines.push({ material_code: '', material_name: '', qty: 1 })"
      >
        加行
      </el-button>
      <template #footer>
        <el-button @click="createOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onCreate">保存草稿</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="linesOpen"
      :title="linesTitle"
      width="780px"
      destroy-on-close
    >
      <el-table :data="linesRows" border size="small" max-height="420">
        <el-table-column prop="material_code" label="料号" min-width="140" show-overflow-tooltip />
        <el-table-column prop="material_name" label="名称" min-width="140" show-overflow-tooltip />
        <el-table-column prop="qty" label="需求" width="90" />
        <el-table-column prop="pass_qty" label="已核" width="90" />
        <el-table-column prop="fail_qty" label="退客户" width="90" />
        <el-table-column prop="posted_qty" label="已过账" width="90" />
        <el-table-column prop="returned_qty" label="已退" width="80" />
      </el-table>
      <template #footer>
        <el-button type="primary" @click="linesOpen = false">关闭</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="judgeOpen" title="登记不合格数量（可选）" width="640px" destroy-on-close>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
        title="默认按需求量核实库存是否齐料。仅异常需退客户时再改数量。"
      />
      <el-table :data="judgeLines" border size="small">
        <el-table-column prop="material_code" label="料号" width="140" />
        <el-table-column prop="qty" label="需求量" width="90" />
        <el-table-column label="需求数" width="120">
          <template #default="{ row }">
            <el-input-number v-model="row.pass_qty" :min="0" :max="row.qty" size="small" />
          </template>
        </el-table-column>
        <el-table-column label="退客户" width="120">
          <template #default="{ row }">
            <el-input-number v-model="row.fail_qty" :min="0" :max="row.qty" size="small" />
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="judgeOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onJudge">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createCustomerSupply,
  createCustomerSupplyFromSo,
  fetchCustomerSupplies,
  judgeCustomerSupply,
  postCustomerSupplyPass,
  previewCustomerSupplyFromSo,
  returnCustomerSupply,
  setCustomerSupplyStatus,
  type CustomerSupplyOrder,
} from '@/api/customerSupply'
import { fetchSalesOrder } from '@/api/sales'
import FlowBacklink from '@/components/FlowBacklink.vue'
import { usePageReload } from '@/composables/usePageReload'

const route = useRoute()
const router = useRouter()
const loading = ref(false)
const saving = ref(false)
const creatingFromSo = ref(false)
const acting = ref('')
const q = ref(String(route.query.q || ''))
const rows = ref<CustomerSupplyOrder[]>([])
const createOpen = ref(false)
const autoOpened = ref(false)
const focusOffered = ref(0)
const judgeOpen = ref(false)
const linesOpen = ref(false)
const linesTitle = ref('核实明细')
const linesRows = ref<
  Array<{
    material_code: string
    material_name?: string
    qty: number
    pass_qty: number
    fail_qty: number
    posted_qty: number
    returned_qty: number
  }>
>([])
const currentId = ref(0)
const judgeLines = ref<
  Array<{ line_id: number; material_code: string; qty: number; pass_qty: number; fail_qty: number }>
>([])
const createForm = reactive({
  so_id: 0 as number | null,
  so_no: '',
  customer_code: '',
  customer_name: '',
  remark: '',
  lines: [{ material_code: '', material_name: '', qty: 1 }] as Array<{
    material_code: string
    material_name: string
    qty: number
  }>,
})

const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
const focusId = computed(() => Number(route.query.id || 0) || 0)

const displayRows = computed(() => {
  const id = focusId.value
  if (!(id > 0)) return rows.value
  const hit = rows.value.filter((r) => r.id === id)
  return hit.length ? hit : rows.value
})

function rowClassName({ row }: { row: { id: number } }) {
  return focusId.value > 0 && row.id === focusId.value ? 'is-focus-doc' : ''
}

async function offerFocusHandoff(row: CustomerSupplyOrder) {
  if (focusOffered.value === row.id) return
  focusOffered.value = row.id
  try {
    if (row.status === 'draft') {
      await ElMessageBox.confirm('已打开核实单。下一步：确认后核实齐料。', '下一步', {
        type: 'success',
        confirmButtonText: '确认本单',
        cancelButtonText: '稍后',
      })
      await onConfirm(row)
    } else if (row.status === 'confirmed' || row.status === 'judged') {
      await ElMessageBox.confirm('核实单已确认。下一步：对照库存核实齐料。', '下一步', {
        type: 'success',
        confirmButtonText: '核实齐料',
        cancelButtonText: '稍后',
      })
      await onPost(row)
    } else if (row.status === 'closed') {
      await ElMessageBox.confirm('齐料已核实。可回订单流程继续齐套/领料发料。', '下一步', {
        type: 'success',
        confirmButtonText: '知道了',
        cancelButtonText: '关闭',
      })
    }
  } catch {
    /* 稍后 */
  }
}

async function load() {
  loading.value = true
  try {
    const res = await fetchCustomerSupplies({
      q: q.value || undefined,
      so_id: routeSoId.value || undefined,
    })
    rows.value = res.items || []
    const wantCreate = String(route.query.create || '') === '1'
    if (routeSoId.value && !rows.value.length && (wantCreate || !autoOpened.value)) {
      autoOpened.value = true
      if (wantCreate) await onCreateFromSo()
      else await openCreate()
    } else if (focusId.value > 0) {
      const hit = rows.value.find((r) => r.id === focusId.value)
      if (hit) void offerFocusHandoff(hit)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function onCreateFromSo() {
  if (!routeSoId.value) {
    ElMessage.warning('请先带销售单进入（so_id）')
    return
  }
  creatingFromSo.value = true
  try {
    const row = await createCustomerSupplyFromSo({ so_id: routeSoId.value })
    ElMessage.success(`已建/打开 ${row.cs_no}`)
    await load()
    const parts = [
      `id=${row.id}`,
      `so_id=${row.so_id || routeSoId.value}`,
      row.so_no || row.cs_no ? `q=${encodeURIComponent(row.so_no || row.cs_no)}` : '',
    ].filter(Boolean)
    await router.replace(`/warehouse/customer-supply?${parts.join('&')}`)
    if (row.status === 'draft') {
      try {
        await ElMessageBox.confirm('核实单已就绪。下一步：确认后核实齐料。', '下一步', {
          type: 'success',
          confirmButtonText: '确认本单',
          cancelButtonText: '稍后',
        })
        await onConfirm(row)
      } catch {
        /* 稍后 */
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '一键建单失败')
    await openCreate()
  } finally {
    creatingFromSo.value = false
  }
}

async function openCreate() {
  createForm.so_id = routeSoId.value || null
  createForm.so_no = String(route.query.q || '')
  createForm.customer_code = ''
  createForm.customer_name = ''
  createForm.remark = ''
  createForm.lines = [{ material_code: '', material_name: '', qty: 1 }]
  if (routeSoId.value) {
    try {
      const prev = await previewCustomerSupplyFromSo({ so_id: routeSoId.value })
      createForm.so_id = prev.so_id
      createForm.so_no = prev.so_no || createForm.so_no
      createForm.customer_code = prev.customer_code || ''
      createForm.customer_name = prev.customer_name || ''
      if (prev.existing_cs_id) {
        ElMessage.info(`本单已有核实单 ${prev.existing_cs_no}（${prev.existing_cs_status}），仍可再建`)
      }
      if (prev.items?.length) {
        createForm.lines = prev.items.map((x) => ({
          material_code: x.material_code,
          material_name: x.material_name || '',
          qty: Number(x.qty) || 0,
        }))
        if (prev.hint) ElMessage.success(prev.hint)
      } else {
        const so = await fetchSalesOrder(routeSoId.value)
        createForm.so_no = so.so_no || createForm.so_no
        createForm.customer_code = so.customer_code || createForm.customer_code
        createForm.customer_name = so.customer_name || createForm.customer_name
      }
    } catch {
      try {
        const so = await fetchSalesOrder(routeSoId.value)
        createForm.so_no = so.so_no || createForm.so_no
        createForm.customer_code = so.customer_code || ''
        createForm.customer_name = so.customer_name || ''
      } catch {
        /* ignore */
      }
    }
  }
  createOpen.value = true
}

async function onCreate() {
  if (!(createForm.customer_code || '').trim()) {
    ElMessage.warning('请填客户编码（货主）')
    return
  }
  const lines = createForm.lines.filter((l) => (l.material_code || '').trim() && Number(l.qty) > 0)
  if (!lines.length) {
    ElMessage.warning('至少一行有效到料')
    return
  }
  saving.value = true
  try {
    const row = await createCustomerSupply({
      so_id: createForm.so_id || undefined,
      so_no: createForm.so_no,
      customer_code: createForm.customer_code.trim(),
      customer_name: createForm.customer_name.trim(),
      remark: createForm.remark,
      lines,
    })
    ElMessage.success(`已建 ${row.cs_no}`)
    createOpen.value = false
    await load()
    const parts = [
      `id=${row.id}`,
      row.so_id ? `so_id=${row.so_id}` : routeSoId.value ? `so_id=${routeSoId.value}` : '',
      row.so_no || row.cs_no ? `q=${encodeURIComponent(row.so_no || row.cs_no)}` : '',
    ].filter(Boolean)
    await router.replace(`/warehouse/customer-supply?${parts.join('&')}`)
    try {
      await ElMessageBox.confirm('核实单已建。下一步：确认后核实齐料。', '下一步', {
        type: 'success',
        confirmButtonText: '确认本单',
        cancelButtonText: '稍后',
      })
      await onConfirm(row)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '创建失败')
  } finally {
    saving.value = false
  }
}

async function onConfirm(row: CustomerSupplyOrder) {
  acting.value = `${row.id}:confirm`
  try {
    const updated = await setCustomerSupplyStatus(row.id, 'confirmed')
    ElMessage.success('已确认，可核实齐料')
    await load()
    try {
      await ElMessageBox.confirm('核实单已确认。下一步：对照库存核实齐料。', '下一步', {
        type: 'success',
        confirmButtonText: '核实齐料',
        cancelButtonText: '稍后',
      })
      await onPost(updated || row)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '确认失败')
  } finally {
    acting.value = ''
  }
}

function openLines(row: CustomerSupplyOrder) {
  linesTitle.value = `核实明细 · ${row.cs_no || ''}（${(row.lines || []).length} 行）`
  linesRows.value = (row.lines || []).map((l) => ({
    material_code: l.material_code,
    material_name: l.material_name || '',
    qty: Number(l.qty || 0),
    pass_qty: Number(l.pass_qty || 0),
    fail_qty: Number(l.fail_qty || 0),
    posted_qty: Number(l.posted_qty || 0),
    returned_qty: Number(l.returned_qty || 0),
  }))
  linesOpen.value = true
}

function openJudge(row: CustomerSupplyOrder) {
  currentId.value = row.id
  judgeLines.value = (row.lines || []).map((l) => ({
    line_id: l.id,
    material_code: l.material_code,
    qty: Number(l.qty || 0),
    pass_qty: Number(l.pass_qty || l.qty || 0),
    fail_qty: Number(l.fail_qty || 0),
  }))
  judgeOpen.value = true
}

async function onJudge() {
  saving.value = true
  try {
    const judged = await judgeCustomerSupply(
      currentId.value,
      judgeLines.value.map((l) => ({
        line_id: l.line_id,
        pass_qty: l.pass_qty,
        fail_qty: l.fail_qty,
      })),
    )
    ElMessage.success('数量已保存')
    judgeOpen.value = false
    await load()
    try {
      await ElMessageBox.confirm('已登记。下一步：核实齐料或退客户。', '下一步', {
        type: 'success',
        confirmButtonText: '核实齐料',
        cancelButtonText: '稍后',
      })
      await onPost(judged)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onPost(row: CustomerSupplyOrder) {
  acting.value = `${row.id}:post`
  try {
    const r = await postCustomerSupplyPass(row.id)
    ElMessage.success(`齐料核实通过 ${r.cs_no}`)
    await load()
    try {
      await ElMessageBox.confirm('齐料已核实。下一步：回流程继续齐套/领料；若缺料请先物料入库。', '下一步', {
        type: 'success',
        confirmButtonText: '物料入库(补料)',
        cancelButtonText: '订单流程',
        distinguishCancelAndClose: true,
      })
      const sid = row.so_id || routeSoId.value
      const parts = [sid ? `so_id=${sid}` : ''].filter(Boolean)
      if (sid) {
        try {
          const so = await fetchSalesOrder(sid)
          const seed = (so.external_po_no || so.so_no || '').trim()
          if (seed) parts.push(`q=${encodeURIComponent(seed)}`)
        } catch {
          if (row.so_no) parts.push(`q=${encodeURIComponent(row.so_no)}`)
        }
      } else if (row.so_no) {
        parts.push(`q=${encodeURIComponent(row.so_no)}`)
      }
      await router.push(
        parts.length ? `/warehouse/material-inbounds?${parts.join('&')}` : '/warehouse/material-inbounds',
      )
    } catch (e) {
      if (e === 'cancel') {
        const sid = row.so_id || routeSoId.value
        if (sid) await router.push(`/orders?so_id=${sid}`)
      }
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '核实失败')
  } finally {
    acting.value = ''
  }
}

async function onReturn(row: CustomerSupplyOrder) {
  acting.value = `${row.id}:return`
  try {
    const r = await returnCustomerSupply(row.id)
    ElMessage.success(`已退客户 ${r.return_no} ×${r.total_qty}`)
    await load()
    try {
      await ElMessageBox.confirm('不合格已退客户。可继续跟其它核实单，或回订单流程。', '下一步', {
        type: 'success',
        confirmButtonText: '订单流程',
        cancelButtonText: '留在本页',
      })
      if (row.so_id) await router.push(`/orders?so_id=${row.so_id}`)
    } catch {
      /* 稍后 */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '退客户失败')
  } finally {
    acting.value = ''
  }
}

watch(
  () => [route.query.so_id, route.query.id, route.query.q, route.query.create],
  () => {
    q.value = String(route.query.q || '')
    focusOffered.value = 0
    autoOpened.value = false
    void load()
  },
)

onMounted(() => {
  void load()
})
usePageReload(() => {
  void load()
})
</script>

<style scoped>
:deep(.is-focus-doc) > td {
  background: var(--el-color-warning-light-9) !important;
}
.line-count {
  margin-right: 4px;
  color: var(--erp-text-muted);
  font-size: 12px;
}
</style>
