<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">BOM 导入</h2>
          <p class="sub">
            先选类型。系统扫描整本 Excel 找物料表，预览列对应；不对就改一次，确认后记住这个客户。没有物料表时请下载模板填写后再导入。
          </p>
        </div>
        <div class="toolbar-actions">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-button size="small" @click="downloadTemplate('board')">下载单板模板</el-button>
          <el-button size="small" @click="downloadTemplate('assembly')">下载组装模板</el-button>
          <el-button size="small" @click="$router.push('/master/boms')">查看 BOM 清单</el-button>
        </div>
      </div>

      <div class="erp-page-body bom-import-body">
        <el-form label-width="110px" size="small" style="max-width: 860px">
          <el-form-item label="BOM 类型" required>
            <el-radio-group v-model="form.bom_kind" @change="onKindChange">
              <el-radio label="board">单板 BOM</el-radio>
              <el-radio label="assembly">组装 BOM</el-radio>
            </el-radio-group>
            <div class="file-name">
              {{ form.bom_kind === 'assembly' ? '导入后进入成品订单' : form.bom_kind === 'board' ? '导入后进入单板订单' : '请先选择类型，系统按类型分配到对应订单' }}
            </div>
          </el-form-item>
          <el-form-item label="Excel 文件" required>
            <input ref="fileInput" type="file" accept=".xlsx,.xlsm,.xls" @change="onFileChange" />
            <div v-if="fileName" class="file-name">已选：{{ fileName }}</div>
          </el-form-item>
          <el-form-item label="成品编码">
            <el-input v-model="form.model_code" clearable placeholder="可空：优先用文件里的成品编码" />
          </el-form-item>
          <el-form-item label="成品名称">
            <el-input v-model="form.model_name" clearable placeholder="可空" />
          </el-form-item>
          <el-form-item label="BOM 编号">
            <el-input v-model="form.purchase_no" clearable placeholder="可空；关联销售单时默认用PCBA订单号" />
          </el-form-item>
          <el-form-item label="客户名称">
            <el-input v-model="form.customer_name" clearable placeholder="填写后，同一客户下次表头会自动套用" />
          </el-form-item>
          <el-form-item label="关联销售单">
            <el-select
              v-model="form.so_id"
              clearable
              filterable
              remote
              reserve-keyword
              placeholder="输入单号/客户/料号搜索；点开可看最近订单"
              :remote-method="searchSo"
              :loading="soLoading"
              style="width: 100%"
              @visible-change="onSoDropdown"
              @change="onSoChange"
            >
              <el-option
                v-for="s in soOptions"
                :key="s.id"
                :label="`${s.so_no} · ${s.customer_name || ''} · ${s.order_category_name || s.order_category || ''}`"
                :value="s.id"
              />
            </el-select>
            <div class="file-name">有 BOM 权限即可搜单；搜不到会自动放宽单板/成品类别</div>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :loading="previewing" :disabled="!file || !form.bom_kind" @click="onPreview(false)">
              识别预览
            </el-button>
            <el-button type="success" :loading="uploading" :disabled="!canConfirm" @click="onImport">确认导入</el-button>
            <el-button @click="reset">清空</el-button>
          </el-form-item>
        </el-form>

        <el-alert
          v-if="preview && !preview.found"
          :title="preview.message || '没有找到物料明细'"
          type="warning"
          show-icon
          :closable="false"
          style="max-width: 860px; margin-top: 8px"
        />

        <div v-if="showMapPanel" class="preview-box">
          <div class="preview-head">
            <template v-if="preview?.found">识别到 {{ preview.line_count }} 行</template>
            <template v-else>请选择物料编码列和用量列后，再点「识别预览」</template>
            <span v-if="preview?.sheet"> · 工作表 {{ preview.sheet }}</span>
            <span v-if="preview?.mapping_source === 'saved'"> · 已记住这个客户的列对应，请核对后确认</span>
          </div>
          <div class="map-row">
            <label v-for="f in mapFields" :key="f.key">
              {{ f.label }}
              <el-select v-model="mapping[f.key]" size="small" style="width: 140px" @change="onMapChange">
                <el-option v-if="!f.required" :value="-1" label="不使用" />
                <el-option v-for="c in preview?.columns || []" :key="c.index" :value="c.index" :label="c.name" />
              </el-select>
            </label>
          </div>
          <el-table v-if="preview?.found" :data="preview.preview" size="small" border style="margin-top: 8px">
            <el-table-column prop="material_code" label="物料编码" min-width="140" />
            <el-table-column prop="material_name" label="物料名称" min-width="140" />
            <el-table-column prop="spec" label="规格" min-width="140" />
            <el-table-column prop="qty_per" label="用量" width="80" />
            <el-table-column prop="position" label="位号" min-width="120" />
          </el-table>
        </div>

        <el-alert
          v-if="result"
          :title="result.message || '导入完成'"
          :type="result.status === 'success' ? 'success' : 'error'"
          show-icon
          :closable="false"
          style="max-width: 860px; margin-top: 8px"
        >
          <div v-if="result.status === 'success'" class="result-meta">
            BOM ID {{ result.bom_model_id }} · 成品 {{ result.model_code }} · 行数 {{ result.lines }}
            <span v-if="result.so_no"> · 已绑 {{ result.so_no }}</span>
          </div>
        </el-alert>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import FlowBacklink from '@/components/FlowBacklink.vue'
import { apiFetch } from '@/api/http'
import { fetchSalesOrder, type SalesOrder } from '@/api/sales'

type Preview = {
  found: boolean
  need_template?: boolean
  allow_manual?: boolean
  message?: string
  sheet?: string
  header_index?: number
  header_span?: number
  columns: { index: number; name: string }[]
  mapping: Record<string, number>
  mapping_source?: string
  line_count: number
  preview: {
    material_code: string
    material_name: string
    spec: string
    qty_per: number
    position: string
  }[]
  model_code?: string
  model_name?: string
  customer_name?: string
}

const mapFields = [
  { key: 'code', label: '物料编码', required: true },
  { key: 'name', label: '物料名称', required: false },
  { key: 'spec', label: '规格', required: false },
  { key: 'qty', label: '用量', required: true },
  { key: 'position', label: '位号', required: false },
]

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
const fileInput = ref<HTMLInputElement | null>(null)
const file = ref<File | null>(null)
const fileName = ref('')
const uploading = ref(false)
const previewing = ref(false)
const syncingMap = ref(false)
const soLoading = ref(false)
const soOptions = ref<SalesOrder[]>([])
const preview = ref<Preview | null>(null)
const mapping = reactive<Record<string, number>>({
  code: -1,
  name: -1,
  spec: -1,
  qty: -1,
  position: -1,
})
const result = ref<{
  status: string
  message?: string
  bom_model_id?: number
  model_code?: string
  lines?: number
  so_no?: string
} | null>(null)

const form = reactive({
  bom_kind: '' as '' | 'board' | 'assembly',
  model_code: '',
  model_name: '',
  purchase_no: '',
  customer_name: '',
  so_id: undefined as number | undefined,
})

const canConfirm = computed(() => !!file.value && !!form.bom_kind && !!preview.value?.found && (preview.value.line_count || 0) > 0)
const showMapPanel = computed(
  () => !!preview.value && ((preview.value.columns || []).length > 0 || !!preview.value.found || !!preview.value.allow_manual),
)

function authHeaders() {
  const token = localStorage.getItem('ems_auth_token') || ''
  return token ? { 'X-Auth-Token': token } : {}
}

function onFileChange(ev: Event) {
  const input = ev.target as HTMLInputElement
  const f = input.files?.[0] || null
  file.value = f
  fileName.value = f?.name || ''
  result.value = null
  preview.value = null
}

async function searchSo(q: string) {
  soLoading.value = true
  try {
    const u = new URLSearchParams()
    const kw = String(q || '').trim()
    if (kw) u.set('q', kw)
    if (form.bom_kind === 'assembly') u.set('order_category', 'finished')
    else if (form.bom_kind === 'board') u.set('order_category', 'board')
    u.set('page', '1')
    u.set('page_size', '50')
    // 走 BOM 权限接口，工程账号不再被销售模块 403 成「无数据」
    const res = await apiFetch<{ items: SalesOrder[]; total?: number }>(
      `/planning/boms/sales-orders?${u.toString()}`,
    )
    let items = res.items || []
    // 保留当前已选，避免下拉刷新后选项丢失
    const selectedId = Number(form.so_id || 0)
    if (selectedId > 0 && !items.some((s) => s.id === selectedId)) {
      const keep = soOptions.value.find((s) => s.id === selectedId)
      if (keep) items = [keep, ...items]
    }
    soOptions.value = items
    if (kw && !items.length) {
      ElMessage.warning(`未找到销售单「${kw}」，请核对单号或先选 BOM 类型`)
    }
  } catch (e) {
    soOptions.value = []
    ElMessage.error(e instanceof Error ? e.message : '销售单搜索失败')
  } finally {
    soLoading.value = false
  }
}

function onSoDropdown(open: boolean) {
  if (!open) return
  if (!soOptions.value.length || !form.so_id) void searchSo('')
}

function onKindChange() {
  form.so_id = undefined
  void searchSo('')
}

function onSoChange(id?: number) {
  const hit = soOptions.value.find((s) => s.id === id)
  if (!hit) return
  if (!form.purchase_no) form.purchase_no = hit.so_no || ''
  if (!form.customer_name) form.customer_name = hit.customer_name || ''
  const line = hit.lines?.[0]
  if (line && !form.model_code) form.model_code = line.material_code || ''
  if (line && !form.model_name) form.model_name = line.material_name || ''
}

function reset() {
  file.value = null
  fileName.value = ''
  result.value = null
  preview.value = null
  form.bom_kind = ''
  form.model_code = ''
  form.model_name = ''
  form.purchase_no = ''
  form.customer_name = ''
  form.so_id = undefined
  if (fileInput.value) fileInput.value.value = ''
}

function applyPreview(data: Preview) {
  syncingMap.value = true
  preview.value = data
  for (const f of mapFields) {
    const idx = data.mapping?.[f.key]
    mapping[f.key] = typeof idx === 'number' ? idx : -1
  }
  if (!form.model_code && data.model_code) form.model_code = data.model_code
  if (!form.model_name && data.model_name) form.model_name = data.model_name
  if (!form.customer_name && data.customer_name) form.customer_name = data.customer_name
  void nextTick(() => {
    syncingMap.value = false
  })
}

function columnMapPayload() {
  if (!preview.value) return ''
  const map: Record<string, number> = {}
  for (const f of mapFields) {
    const idx = mapping[f.key]
    if (typeof idx === 'number' && idx >= 0) map[f.key] = idx
  }
  if (map.code == null || map.qty == null) return ''
  return JSON.stringify({
    sheet: preview.value.sheet || '',
    header_index: preview.value.header_index || 0,
    header_span: preview.value.header_span || 1,
    mapping: map,
  })
}

async function onPreview(useMap: boolean) {
  if (!form.bom_kind) {
    ElMessage.warning('请先选择 BOM 类型')
    return
  }
  if (!file.value) {
    ElMessage.warning('请先选择 Excel 文件')
    return
  }
  previewing.value = true
  result.value = null
  try {
    const fd = new FormData()
    fd.append('file', file.value)
    if (form.customer_name) fd.append('customer_name', form.customer_name)
    if (useMap) fd.append('column_map', columnMapPayload())
    const res = await fetch('/api/planning/boms/import-excel/preview', {
      method: 'POST',
      headers: authHeaders(),
      body: fd,
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) {
      const detail = data?.detail
      const msg = typeof detail === 'string' ? detail : detail?.[0]?.msg || `识别失败(${res.status})`
      throw new Error(msg)
    }
    applyPreview(data as Preview)
    if (!data.found) ElMessage.warning(data.message || '没有找到物料明细，请下载模板')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '识别失败')
  } finally {
    previewing.value = false
  }
}

function onMapChange() {
  if (syncingMap.value || !preview.value) return
  if (mapping.code < 0 || mapping.qty < 0) return
  void onPreview(true)
}

async function downloadTemplate(kind: 'board' | 'assembly') {
  try {
    const res = await fetch(`/api/planning/boms/import-template?kind=${kind}`, { headers: authHeaders() })
    if (!res.ok) throw new Error('模板下载失败')
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = kind === 'assembly' ? '组装BOM导入模板.xlsx' : '单板BOM导入模板.xlsx'
    a.click()
    URL.revokeObjectURL(url)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '模板下载失败')
  }
}

async function onImport() {
  if (!canConfirm.value || !file.value) {
    ElMessage.warning('请先识别预览，确认物料明细后再导入')
    return
  }
  uploading.value = true
  result.value = null
  try {
    const fd = new FormData()
    fd.append('file', file.value)
    fd.append('bom_kind', form.bom_kind)
    fd.append('column_map', columnMapPayload())
    if (form.model_code) fd.append('model_code', form.model_code)
    if (form.model_name) fd.append('model_name', form.model_name)
    if (form.purchase_no) fd.append('purchase_no', form.purchase_no)
    if (form.customer_name) fd.append('customer_name', form.customer_name)
    if (form.so_id) fd.append('so_id', String(form.so_id))

    const res = await fetch('/api/planning/boms/import-excel', {
      method: 'POST',
      headers: authHeaders(),
      body: fd,
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) {
      const detail = data?.detail
      const msg = typeof detail === 'string' ? detail : detail?.[0]?.msg || data?.message || `导入失败(${res.status})`
      throw new Error(msg)
    }
    result.value = data
    ElMessage.success(data.message || '导入成功')
    if (data.bom_model_id) {
      await router.push(`/master/boms/${data.bom_model_id}`)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导入失败')
  } finally {
    uploading.value = false
  }
}

onMounted(async () => {
  soOptions.value = []
  void searchSo('')
  const sid = routeSoId.value
  if (!(sid > 0)) return
  try {
    let so: SalesOrder | null = null
    try {
      so = await fetchSalesOrder(sid)
    } catch {
      // 工程账号可能无销售查看权：从 BOM 搜单接口按 id 兜底
      const res = await apiFetch<{ items: SalesOrder[] }>(
        `/planning/boms/sales-orders?q=${encodeURIComponent(String(sid))}&page=1&page_size=50`,
      )
      so = (res.items || []).find((s) => s.id === sid) || null
      if (!so) {
        // q 按单号更稳：再试空类别拉最近单不够，直接用工程待核详情
        const { fetchEngPendingOrder } = await import('@/api/engOrders')
        so = (await fetchEngPendingOrder(sid)) as SalesOrder
      }
    }
    if (!so) return
    const cat = (so.order_category || 'board').trim()
    form.bom_kind = cat === 'finished' ? 'assembly' : 'board'
    await searchSo((so.external_po_no || so.so_no || '').trim())
    if (!soOptions.value.some((s) => s.id === sid)) {
      soOptions.value = [so, ...soOptions.value]
    }
    form.so_id = sid
    onSoChange(sid)
  } catch {
    /* 忽略：仍可手工选单 */
  }
})
</script>

<style scoped>
.sub {
  margin: 4px 0 0;
  color: var(--erp-text-muted);
  font-size: 13px;
}
.toolbar-actions {
  display: flex;
  gap: 8px;
}
.bom-import-body {
  padding-top: 8px;
}
.file-name {
  margin-top: 6px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.result-meta {
  margin-top: 4px;
}
.preview-box {
  max-width: 860px;
  margin-top: 12px;
}
.preview-head {
  font-size: 13px;
  margin-bottom: 8px;
}
.map-row {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
}
.map-row label {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
</style>
