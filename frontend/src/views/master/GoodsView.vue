<template>
  <KgwListPage
    :loading="loading"
    :total="total"
    :show-search="false"
    show-add
    @add="openEdit()"
    @refresh="load"
  >
    <template #filters>
      <div class="stock-policy">
        自购通用料归「自购」；客供/专料按客户代码分账；成品按单出货用订单号追溯。
        筛客户代码可只看该客户结存；已领完结存可为 0，仍会出现在该客户下。
      </div>
      <el-input
        v-model="q"
        clearable
        size="small"
        placeholder="编码/名称/规格"
        style="width: 220px"
        @keyup.enter="onSearch"
      />
      <el-select v-model="owner" clearable filterable size="small" placeholder="客户" style="width: 180px" @change="onSearch">
        <el-option label="全部客户" value="" />
        <el-option
          v-for="o in ownerOptions"
          :key="o.owner"
          :label="ownerOptionLabel(o)"
          :value="o.owner"
        />
      </el-select>
      <el-checkbox v-model="hasStockOnly" @change="onSearch">仅有库存</el-checkbox>
      <el-button size="small" type="primary" plain @click="onSearch">查询</el-button>
    </template>
    <template #extra-actions>
      <el-button size="small" :loading="exporting" @click="exportDetail">导出明细</el-button>
    </template>
    <template #pager>
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[20, 50, 100, 200]"
        layout="total, sizes, prev, pager, next, jumper"
        small
        background
        @current-change="load"
        @size-change="onPageSizeChange"
      />
    </template>

    <el-table
      v-loading="loading"
      :data="rows"
      border
      stripe
      size="small"
      height="100%"
      highlight-current-row
      @ems-filter="onEmsFilter"
      @row-dblclick="(row) => openEdit(row)"
    >
      <el-table-column type="index" label="#" width="56" :index="(i: number) => (page - 1) * pageSize + i + 1" />
      <el-table-column prop="material_code" label="料号" width="150" show-overflow-tooltip />
      <el-table-column prop="material_name" label="品名" min-width="150" show-overflow-tooltip />
      <el-table-column prop="spec" label="规格型号" min-width="160" show-overflow-tooltip />
      <el-table-column prop="unit" label="单位" width="64" align="center" />
      <el-table-column label="客户" min-width="120" show-overflow-tooltip>
        <template #default="{ row }">
          <template v-if="row.owners?.length">
            <span v-for="(o, i) in row.owners" :key="o.owner">
              {{ i ? '；' : '' }}{{ customerCode(o) }}
            </span>
          </template>
          <span v-else class="qty-zero">—</span>
        </template>
      </el-table-column>
      <el-table-column label="库存" width="96" align="right">
        <template #default="{ row }">
          <span :class="{ 'qty-zero': !(Number(row.stock_qty) > 0) }">{{ formatQty(row.stock_qty) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="可用" width="96" align="right">
        <template #default="{ row }">
          <span :class="{ 'qty-zero': !(Number(row.available_qty ?? row.stock_qty) > 0) }">
            {{ formatQty(row.available_qty ?? Number(row.stock_qty || 0) - Number(row.locked_qty || 0)) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="锁定" width="88" align="right">
        <template #default="{ row }">
          <span :class="{ 'qty-zero': !(Number(row.locked_qty) > 0) }">{{ formatQty(row.locked_qty) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="分客户数量" min-width="160" show-overflow-tooltip>
        <template #default="{ row }">
          <template v-if="row.owners?.length">
            <span v-for="(o, i) in row.owners" :key="o.owner">
              {{ i ? '；' : '' }}{{ customerCode(o) }}={{ formatQty(o.qty) }}
            </span>
          </template>
          <span v-else class="qty-zero">—</span>
        </template>
      </el-table-column>
      <el-table-column prop="safety_qty" label="安全库存" width="88" align="right" />
      <el-table-column prop="category" label="分类" width="100" show-overflow-tooltip />
      <el-table-column label="供料" width="72" align="center">
        <template #default="{ row }">{{ supplyLabel(row.supply_mode) }}</template>
      </el-table-column>
      <el-table-column label="制造" width="72" align="center">
        <template #default="{ row }">{{ makeLabel(row.make_mode) }}</template>
      </el-table-column>
      <el-table-column label="状态" width="70" align="center">
        <template #default="{ row }">
          <el-tag :type="row.is_active !== false ? 'success' : 'info'" size="small" effect="plain">
            {{ row.is_active !== false ? '启用' : '停用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="160" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openEdit(row)">修改</el-button>
          <el-button link type="warning" size="small" @click="openIssues(row)">领用记录</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="editOpen" :title="form.id ? '修改仓储' : '新增仓储'" width="520px" destroy-on-close>
      <el-form label-width="88px" size="small">
        <el-form-item label="仓储编码" required>
          <el-input v-model="form.material_code" :disabled="!!form.id" />
        </el-form-item>
        <el-form-item label="仓储名称" required>
          <el-input v-model="form.material_name" />
        </el-form-item>
        <el-form-item label="规格型号"><el-input v-model="form.spec" /></el-form-item>
        <el-form-item label="单位"><el-input v-model="form.unit" style="width: 120px" /></el-form-item>
        <el-form-item label="分类"><el-input v-model="form.category" /></el-form-item>
        <el-form-item label="供料方式(MC)">
          <el-select v-model="form.supply_mode" style="width: 100%">
            <el-option label="采购" value="purchase" />
            <el-option label="客供" value="customer" />
            <el-option label="不采购" value="none" />
          </el-select>
        </el-form-item>
        <el-form-item label="制造方式(PC)">
          <el-select v-model="form.make_mode" style="width: 100%">
            <el-option label="自制" value="make" />
            <el-option label="委外" value="outsource" />
          </el-select>
        </el-form-item>
        <el-form-item label="安全库存">
          <el-input-number v-model="form.safety_qty" :min="0" controls-position="right" />
        </el-form-item>
        <el-form-item label="启用"><el-switch v-model="form.is_active" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="issueOpen" size="92%" :title="`领用记录 · ${issueCode}`" destroy-on-close>
      <div style="margin-bottom: 12px; color: var(--erp-text-muted); font-size: 13px">
        共 {{ issueRows.length }} 条 · 当前库存合计：<b>{{ formatQty(issueStockQty) }}</b>
        <span v-if="issueOwners.length"> · 分客户
          <template v-for="(o, i) in issueOwners" :key="o.owner">
            {{ i ? '；' : '' }}{{ customerCode(o) }}={{ formatQty(o.qty) }}
          </template>
        </span>
      </div>
      <el-table
        v-loading="issueLoading"
        :data="issueRows"
        border
        stripe
        size="small"
        height="calc(100vh - 180px)"
        table-layout="fixed"
      >
        <el-table-column prop="doc_no" label="发料单号" width="140" fixed="left" show-overflow-tooltip />
        <el-table-column label="类型" width="72" align="center">
          <template #default="{ row }">{{ row.kind_label || row.kind || '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="80" align="center">
          <template #default="{ row }">{{ row.status_label || row.status || '—' }}</template>
        </el-table-column>
        <el-table-column prop="qty" label="数量" width="88" align="right">
          <template #default="{ row }">{{ formatQty(row.qty) }}</template>
        </el-table-column>
        <el-table-column prop="unit" label="单位" width="56" align="center" />
        <el-table-column label="客户" width="100" show-overflow-tooltip>
          <template #default="{ row }">{{ row.stock_owner || row.stock_owner_label || '—' }}</template>
        </el-table-column>
        <el-table-column prop="mo_no" label="加工单" width="140" show-overflow-tooltip />
        <el-table-column prop="so_no" label="销售单" width="120" show-overflow-tooltip />
        <el-table-column prop="pcba_code" label="成品料号" width="120" show-overflow-tooltip />
        <el-table-column prop="pcba_name" label="成品名称" min-width="120" show-overflow-tooltip />
        <el-table-column label="线体" width="140" show-overflow-tooltip>
          <template #default="{ row }">
            {{
              [row.work_line_smt, row.work_line_dip, row.work_line].filter(Boolean).join(' / ') || '—'
            }}
          </template>
        </el-table-column>
        <el-table-column prop="created_by" label="制单人" width="90" show-overflow-tooltip />
        <el-table-column prop="confirmed_by" label="确认人" width="90" show-overflow-tooltip />
        <el-table-column label="确认时间" width="160">
          <template #default="{ row }">{{ formatTime(row.confirmed_at) || '—' }}</template>
        </el-table-column>
        <el-table-column label="制单时间" width="160">
          <template #default="{ row }">{{ formatTime(row.created_at) || '—' }}</template>
        </el-table-column>
        <el-table-column prop="doc_remark" label="单据备注" min-width="120" show-overflow-tooltip />
        <el-table-column prop="remark" label="行备注" min-width="100" show-overflow-tooltip />
      </el-table>
    </el-drawer>
  </KgwListPage>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { ElMessage } from 'element-plus'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import { downloadExcel } from '@/utils/exportExcel'
import {
  fetchStockOwners,
  fetchStockProductIssues,
  fetchStockProducts,
  saveStockProduct,
  type StockOwnerBalance,
  type StockProduct,
  type StockProductIssueRow,
} from '@/api/master'

const loading = ref(false)
const saving = ref(false)
const exporting = ref(false)
const q = ref('')
/** 默认看全部货品；勾选「仅有库存」才过滤有数量的行（清库后库存多为 0，默认开会导致空白） */
const hasStockOnly = ref(false)
const owner = ref('')
const ownerOptions = ref<StockOwnerBalance[]>([])
const page = ref(1)
const pageSize = ref(50)
const rows = ref<StockProduct[]>([])
const total = ref(0)
const editOpen = ref(false)
const form = reactive({
  id: 0 as number | undefined,
  material_code: '',
  material_name: '',
  spec: '',
  unit: 'PCS',
  category: '',
  can_stock: true,
  safety_qty: 0,
  supply_mode: 'purchase',
  make_mode: 'make',
  remark: '',
  is_active: true })

const issueOpen = ref(false)
const issueLoading = ref(false)
const issueCode = ref('')
const issueStockQty = ref(0)
const issueOwners = ref<Array<{ owner: string; owner_label: string; qty: number }>>([])
const issueRows = ref<StockProductIssueRow[]>([])

function supplyLabel(v?: string) {
  const m: Record<string, string> = { purchase: '采购', customer: '客供', none: '不采' }
  return m[(v || 'purchase').trim()] || '采购'
}

function makeLabel(v?: string) {
  const m: Record<string, string> = { make: '自制', outsource: '委外' }
  return m[(v || 'make').trim()] || '自制'
}

/** 列表展示用：小数点后隐藏（截断），底层数值不改 */
function formatQty(v: unknown) {
  const n = Number(v || 0)
  if (!Number.isFinite(n)) return '0'
  return String(Math.trunc(n))
}

function customerCode(o: { owner?: string; owner_label?: string }) {
  const code = String(o.owner || '').trim()
  if (!code || code === 'internal') return '自购'
  return code
}

function ownerOptionLabel(o: StockOwnerBalance) {
  const label = customerCode(o)
  const qty = Number(o.qty || 0)
  const lines = Number((o as { line_count?: number }).line_count || 0)
  if (qty > 0) return `${label} (${formatQty(qty)})`
  if (lines > 0) return `${label} (结存0 · ${lines}料)`
  return `${label} (结存0)`
}

function formatTime(v: unknown) {
  if (!v) return '—'
  const s = String(v)
  return s.includes('T') ? s.replace('T', ' ').slice(0, 19) : s.slice(0, 19)
}

async function loadOwners() {
  try {
    // 含结存 0 的货主（如客供已领完），否则 A105 等会从下拉消失
    const res = await fetchStockOwners({ include_zero: true })
    ownerOptions.value = res.items || []
  } catch {
    ownerOptions.value = [{ owner: 'internal', owner_label: '自购', qty: 0 }]
  }
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet && rows.value.length > 0
  if (!quiet) loading.value = true
  try {
    const res = await fetchStockProducts({
      q: q.value || undefined,
      active_only: false,
      has_stock: hasStockOnly.value || undefined,
      owner: owner.value || undefined,
      page: page.value,
      page_size: pageSize.value })
    rows.value = res.items || []
    total.value = res.total ?? rows.value.length
  } catch (e: any) {
    ElMessage.error(e?.message || '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function onSearch() {
  page.value = 1
  load()
}

/** 表头漏斗：料号/品名/规格走服务端查询（与顶部框一致），避免只筛当前页 */
function onEmsFilter(payload: { prop: string; keyword: string }) {
  const prop = String(payload?.prop || '')
  if (!['material_code', 'material_name', 'spec'].includes(prop)) return false
  q.value = String(payload?.keyword || '').trim()
  onSearch()
  return true
}

function onPageSizeChange() {
  page.value = 1
  load()
}

function openEdit(row?: StockProduct) {
  if (row) {
    // 仅仓账有、未入产品主档时 id=0 → 按新增保存进主档
    Object.assign(form, {
      id: row.id || undefined,
      material_code: row.material_code,
      material_name: row.material_name,
      spec: row.spec || '',
      unit: row.unit || 'PCS',
      category: row.category || '',
      can_stock: row.can_stock !== false,
      safety_qty: row.safety_qty || 0,
      supply_mode: row.supply_mode || 'purchase',
      make_mode: row.make_mode || 'make',
      remark: row.remark || '',
      is_active: row.is_active !== false })
  } else {
    Object.assign(form, {
      id: undefined,
      material_code: '',
      material_name: '',
      spec: '',
      unit: 'PCS',
      category: '',
      can_stock: true,
      safety_qty: 0,
      supply_mode: 'purchase',
      make_mode: 'make',
      remark: '',
      is_active: true })
  }
  editOpen.value = true
}

async function openIssues(row: StockProduct) {
  issueCode.value = row.material_code
  issueStockQty.value = Number(row.stock_qty || 0)
  issueOwners.value = row.owners || []
  issueOpen.value = true
  issueLoading.value = true
  try {
    const res = await fetchStockProductIssues(row.material_code, 200)
    issueStockQty.value = Number(res.stock_qty || 0)
    issueOwners.value = (res as any).owners || row.owners || []
    issueRows.value = res.items || []
  } catch (e: any) {
    ElMessage.error(e?.message || '加载领用记录失败')
    issueRows.value = []
  } finally {
    issueLoading.value = false
  }
}

async function save() {
  if (!form.material_code.trim() || !form.material_name.trim()) {
    ElMessage.warning('请填写编码和名称')
    return
  }
  saving.value = true
  try {
    await saveStockProduct({ ...form, id: form.id || undefined } as any)
    ElMessage.success('已保存')
    editOpen.value = false
    await load()
    await loadOwners()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function reloadPage() {
  await loadOwners()
  await load()
}

function stamp() {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`
}

async function fetchAllForExport(): Promise<StockProduct[]> {
  const pageSize = 200
  let page = 1
  const all: StockProduct[] = []
  for (;;) {
    const res = await fetchStockProducts({
      q: q.value || undefined,
      active_only: false,
      has_stock: hasStockOnly.value || undefined,
      owner: owner.value || undefined,
      page,
      page_size: pageSize,
    })
    const items = res.items || []
    all.push(...items)
    const totalCount = Number(res.total ?? all.length)
    if (!items.length || all.length >= totalCount || items.length < pageSize) break
    page += 1
    if (page > 500) break
  }
  return all
}

function toDetailRows(list: StockProduct[]) {
  const out: (string | number)[][] = []
  for (const r of list) {
    const owners = r.owners?.length
      ? r.owners
      : [{ owner: '', owner_label: '', qty: Number(r.stock_qty || 0), locked_qty: Number(r.locked_qty || 0) }]
    for (const o of owners as Array<StockOwnerBalance & { locked_qty?: number }>) {
      const qty = Number(o.qty || 0)
      const locked = Number(o.locked_qty ?? 0)
      const avail = Math.round((qty - locked) * 10000) / 10000
      out.push([
        r.material_code || '',
        r.material_name || '',
        r.spec || '',
        r.unit || 'PCS',
        customerCode(o),
        qty,
        locked,
        avail,
        Number(r.safety_qty || 0),
        r.category || '',
        supplyLabel(r.supply_mode),
        makeLabel(r.make_mode),
        r.is_active !== false ? '启用' : '停用',
      ])
    }
  }
  return out
}

async function exportDetail() {
  exporting.value = true
  try {
    const list = await fetchAllForExport()
    const detail = toDetailRows(list)
    if (!detail.length) {
      ElMessage.warning('没有可导出的库存明细')
      return
    }
    const ownerHint = owner.value ? customerCode({ owner: owner.value }) : '全部客户'
    downloadExcel(
      `货品库存明细_${ownerHint}_${stamp()}`,
      ['料号', '品名', '规格型号', '单位', '客户', '结存', '锁定', '可用', '安全库存', '分类', '供料', '制造', '状态'],
      detail,
      '库存明细',
    )
    ElMessage.success(`已导出 ${detail.length} 行明细（${list.length} 个料号）`)
  } catch (e: any) {
    ElMessage.error(e?.message || '导出失败')
  } finally {
    exporting.value = false
  }
}

usePageReload(reloadPage)
</script>

<style scoped>
.qty-zero {
  color: var(--el-text-color-placeholder);
}
.stock-policy {
  width: 100%;
  margin-bottom: 6px;
  color: var(--erp-text-muted);
  font-size: 12px;
  line-height: 1.5;
}
</style>
