<template>
  <div class="erp-content bom-detail" v-loading="loading">
    <div class="erp-page-card">
      <div class="erp-page-toolbar bom-toolbar">
        <div class="title-row">
          <el-button text @click="goBack">← 返回</el-button>
          <h2 class="page-title">BOM 详情</h2>
          <el-tag v-if="form.is_active" type="success" size="small" effect="plain">生效</el-tag>
          <el-tag v-else type="info" size="small" effect="plain">停用</el-tag>
          <span v-if="versionLabel" class="ver-label">{{ versionLabel }}</span>
        </div>
        <div class="actions">
          <template v-if="editing">
            <el-button size="small" type="primary" :loading="saving" @click="onSave">保存</el-button>
            <el-button size="small" :disabled="saving" @click="onCancelEdit">取消</el-button>
          </template>
          <template v-else>
            <el-button size="small" type="primary" :disabled="!detail" @click="startEdit">修改</el-button>
            <el-button size="small" type="danger" :disabled="!detail" :loading="deleting" @click="onDelete">
              删除
            </el-button>
            <el-button size="small" type="success" :disabled="!detail" :loading="exporting" @click="onExport">
              导出清单
            </el-button>
            <el-button size="small" @click="goImport">继续导入</el-button>
            <el-button size="small" @click="load">刷新</el-button>
          </template>
        </div>
      </div>

      <div class="erp-page-body" v-if="detail">
        <el-form label-width="88px" size="small" class="head-form" @submit.prevent>
          <el-row :gutter="16">
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="成品编码">
                <el-input v-model="form.model_code" :readonly="!editing" />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="成品名称">
                <el-input v-model="form.model_name" :readonly="!editing" />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="规格">
                <el-input v-model="form.model_spec" :readonly="!editing" />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="版本">
                <el-input v-model="form.version" :readonly="!editing" placeholder="如 V00" />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="类型">
                <el-select v-model="form.bom_kind" :disabled="!editing" style="width: 100%">
                  <el-option label="单板 BOM" value="board" />
                  <el-option label="组装 BOM" value="assembly" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="负责人">
                <el-input v-model="form.owner" :readonly="!editing" />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="日产量">
                <el-input v-model="form.daily_output" :readonly="!editing" />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="附件">
                <el-input :model-value="form.attachment_name || '—'" readonly />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="BOM编号">
                <el-input v-model="form.purchase_no" :readonly="!editing" />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="PCBA订单号">
                <el-input :model-value="form.pcba_order_nos || form.so_nos || '—'" readonly />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="客户">
                <el-input v-model="form.customer_name" :readonly="!editing" />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :sm="12" :md="8">
              <el-form-item label="启用">
                <div class="switch-row">
                  <el-switch v-model="form.is_active" :disabled="!editing" />
                  <el-checkbox :model-value="!!form.is_default" disabled>默认BOM</el-checkbox>
                </div>
              </el-form-item>
            </el-col>
          </el-row>
        </el-form>

        <div class="lines-head">
          <span>物料明细</span>
          <span class="muted">共 {{ form.lines.length }} 行 · 工序决定领料拆 SMT/DIP/组装；未填则按品名规则兜底</span>
          <el-button v-if="editing" size="small" type="primary" link @click="addLine">+ 增行</el-button>
        </div>
        <el-table :data="form.lines" border stripe size="small" max-height="58vh">
          <el-table-column type="index" label="#" width="48" />
          <el-table-column label="物料编号" width="140">
            <template #default="{ row }">
              <el-input v-if="editing" v-model="row.material_code" size="small" />
              <span v-else>{{ row.material_code }}</span>
            </template>
          </el-table-column>
          <el-table-column label="物料名称" min-width="140">
            <template #default="{ row }">
              <el-input v-if="editing" v-model="row.material_name" size="small" />
              <span v-else>{{ row.material_name }}</span>
            </template>
          </el-table-column>
          <el-table-column label="工序" width="120" align="center">
            <template #default="{ row }">
              <el-select
                v-if="editing"
                v-model="row.process"
                size="small"
                clearable
                filterable
                allow-create
                default-first-option
                placeholder="选工序"
                style="width: 100%"
              >
                <el-option
                  v-for="opt in PROCESS_OPTIONS"
                  :key="opt.value"
                  :label="opt.label"
                  :value="opt.value"
                />
              </el-select>
              <el-tag v-else-if="row.process" size="small" :type="processTagType(row.process)" effect="plain">
                {{ processLabel(row.process) }}
              </el-tag>
              <span v-else class="muted">未填</span>
            </template>
          </el-table-column>
          <el-table-column label="规格" min-width="160">
            <template #default="{ row }">
              <el-input v-if="editing" v-model="row.spec" size="small" />
              <span v-else>{{ row.spec }}</span>
            </template>
          </el-table-column>
          <el-table-column label="单位" width="72" align="center">
            <template #default="{ row }">
              <el-input v-if="editing" v-model="row.unit" size="small" />
              <span v-else>{{ row.unit }}</span>
            </template>
          </el-table-column>
          <el-table-column label="用量" width="90" align="right">
            <template #default="{ row }">
              <el-input-number
                v-if="editing"
                v-model="row.qty_per"
                :min="0"
                :controls="false"
                size="small"
                style="width: 100%"
              />
              <span v-else>{{ row.qty_per }}</span>
            </template>
          </el-table-column>
          <el-table-column label="位号" width="120">
            <template #default="{ row }">
              <el-input v-if="editing" v-model="row.position" size="small" />
              <span v-else>{{ row.position }}</span>
            </template>
          </el-table-column>
          <el-table-column label="备注" min-width="100">
            <template #default="{ row }">
              <el-input v-if="editing" v-model="row.remark" size="small" />
              <span v-else>{{ row.remark }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="editing" label="操作" width="72" fixed="right">
            <template #default="{ $index }">
              <el-button link type="danger" size="small" @click="removeLine($index)">删</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { apiFetch } from '@/api/http'
import { exportBomModelBlob } from '@/api/sales'

/** BOM 行工序：领料按此拆 SMT/DIP/组装；空则退回品名规则 */
const PROCESS_OPTIONS = [
  { value: 'SMT', label: 'SMT' },
  { value: 'DIP', label: 'DIP' },
  { value: 'ASSY', label: '组装' },
  { value: 'N/A', label: '其他' },
] as const

type BomLine = {
  id?: number
  material_code: string
  material_name: string
  process: string
  spec: string
  unit: string
  qty_per: number
  position: string
  remark: string
}

type BomDetail = {
  id: number
  model_code?: string
  model_name?: string
  model_spec?: string
  product_model?: string
  purchase_no?: string
  so_nos?: string
  pcba_order_nos?: string
  customer_name?: string
  bom_kind?: string
  version?: string
  version_label?: string
  owner?: string
  daily_output?: string
  attachment_name?: string
  folder_name?: string
  remark?: string
  is_active?: boolean
  is_default?: boolean
  lines?: Array<Partial<BomLine> & { process?: string }>
}

const route = useRoute()
const router = useRouter()
const loading = ref(false)
const saving = ref(false)
const deleting = ref(false)
const exporting = ref(false)
const editing = ref(false)
const detail = ref<BomDetail | null>(null)

const form = reactive({
  model_code: '',
  model_name: '',
  model_spec: '',
  version: '',
  bom_kind: 'board',
  owner: '',
  daily_output: '',
  attachment_name: '',
  purchase_no: '',
  so_nos: '',
  pcba_order_nos: '',
  customer_name: '',
  folder_name: '',
  remark: '',
  is_active: true,
  is_default: true,
  lines: [] as BomLine[],
})

const versionLabel = computed(() => {
  const ver = (form.version || '').trim()
  if (!ver) return detail.value?.version_label || ''
  const v = ver.toUpperCase().startsWith('V') ? ver : `V${ver}`
  return `${form.model_code || ''}-${v}`
})

function goImport() {
  const sid = Number(route.query.so_id || 0)
  void router.push(sid > 0 ? `/engineering/docs?so_id=${sid}` : '/engineering/docs')
}

async function onExport() {
  const id = currentBomId() || Number(detail.value?.id || 0)
  if (!(id > 0)) {
    ElMessage.warning('没有可导出的 BOM')
    return
  }
  exporting.value = true
  try {
    const fallback = `${form.purchase_no || form.model_code || 'BOM'}清单.xlsx`
    const { blob, filename } = await exportBomModelBlob(id, fallback)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success('已导出 BOM 清单')
  } catch (e: any) {
    ElMessage.error(e?.message || '导出失败')
  } finally {
    exporting.value = false
  }
}

function goBack() {
  const from = String(route.query.from || '')
  const back = from.startsWith('/sales/') ? from : '/master/boms'
  if (editing.value) {
    void ElMessageBox.confirm('正在修改，确定放弃并返回？', '提示', { type: 'warning' })
      .then(() => {
        editing.value = false
        router.push(back)
      })
      .catch(() => undefined)
    return
  }
  router.push(back)
}

function currentBomId() {
  if (route.name !== 'master-bom-detail') return 0
  const id = Number(route.params.id)
  return Number.isFinite(id) && id > 0 ? id : 0
}

function normalizeProcess(raw: string | undefined | null): string {
  const t = (raw || '').trim()
  if (!t) return ''
  const up = t.toUpperCase()
  if (up === 'SMT' || t === '贴片') return 'SMT'
  if (up === 'DIP' || t === '插件' || up === 'THT') return 'DIP'
  if (up === 'ASSY' || t === '组装' || t === '装配') return 'ASSY'
  if (up === 'N/A' || up === 'NA' || up === 'OTHER' || t === '其他' || t === '非贴装') return 'N/A'
  return t
}

function processLabel(raw: string) {
  const p = normalizeProcess(raw)
  const hit = PROCESS_OPTIONS.find((o) => o.value === p)
  return hit?.label || raw || '—'
}

function processTagType(raw: string): 'success' | 'warning' | 'info' | 'danger' {
  const p = normalizeProcess(raw)
  if (p === 'SMT') return 'success'
  if (p === 'DIP') return 'warning'
  if (p === 'ASSY') return 'danger'
  return 'info'
}

function emptyLine(): BomLine {
  return {
    material_code: '',
    material_name: '',
    process: '',
    spec: '',
    unit: 'PCS',
    qty_per: 1,
    position: '',
    remark: '',
  }
}

function applyDetail(d: BomDetail) {
  form.model_code = d.model_code || ''
  form.model_name = d.model_name || ''
  form.model_spec = d.model_spec || d.product_model || ''
  form.version = d.version || ''
  form.bom_kind = d.bom_kind === 'assembly' ? 'assembly' : 'board'
  form.owner = d.owner || ''
  form.daily_output = d.daily_output || ''
  form.attachment_name = d.attachment_name || ''
  form.purchase_no = d.purchase_no || ''
  form.so_nos = d.so_nos || ''
  form.pcba_order_nos = d.pcba_order_nos || d.so_nos || ''
  form.customer_name = d.customer_name || ''
  form.folder_name = d.folder_name || ''
  form.remark = d.remark || ''
  form.is_active = !!d.is_active
  form.is_default = d.is_default !== false
  form.lines = (d.lines || []).map((ln) => ({
    id: ln.id,
    material_code: ln.material_code || '',
    material_name: ln.material_name || '',
    process: normalizeProcess(ln.process || ln.category || ''),
    spec: ln.spec || '',
    unit: ln.unit || 'PCS',
    qty_per: Number(ln.qty_per || 0),
    position: ln.position || '',
    remark: ln.remark || '',
  }))
}

function startEdit() {
  if (!detail.value) return
  applyDetail(detail.value)
  editing.value = true
}

function onCancelEdit() {
  if (detail.value) applyDetail(detail.value)
  editing.value = false
}

function addLine() {
  form.lines.push(emptyLine())
}

function removeLine(idx: number) {
  form.lines.splice(idx, 1)
}

function patchMetaPipe(raw: string, key: string, value: string): string {
  const parts = (raw || '')
    .split('|')
    .map((p) => p.trim())
    .filter(Boolean)
    .filter((p) => !p.startsWith(`${key}:`))
  const v = (value || '').trim()
  if (v) parts.push(`${key}:${v}`)
  return parts.join('|')
}

function buildRemark(): string {
  let remark = form.remark || ''
  // 清掉旧的元数据键，再写入
  const keep: string[] = []
  for (const part of remark.split('|')) {
    const p = part.trim()
    if (!p) continue
    if (p.startsWith('版本:') || p.startsWith('负责人:') || p.startsWith('日产量:')) continue
    keep.push(p)
  }
  remark = keep.join('|')
  remark = patchMetaPipe(remark, '版本', form.version)
  remark = patchMetaPipe(remark, '负责人', form.owner)
  remark = patchMetaPipe(remark, '日产量', form.daily_output)
  return remark
}

function buildFolderName(): string {
  let folder = form.folder_name || ''
  if (!folder && form.version) {
    return patchMetaPipe('', '版本', form.version)
  }
  if (folder) {
    folder = patchMetaPipe(folder, '版本', form.version)
  }
  return folder
}

async function onSave() {
  const id = currentBomId()
  if (!id) return
  const code = form.model_code.trim()
  if (!code) {
    ElMessage.warning('成品编码必填')
    return
  }
  const lines = form.lines
    .map((ln, i) => ({
      seq: String(i + 1),
      material_code: (ln.material_code || '').trim(),
      material_name: (ln.material_name || '').trim(),
      spec: (ln.spec || '').trim(),
      unit: (ln.unit || 'PCS').trim() || 'PCS',
      qty_per: Number(ln.qty_per || 0),
      position: (ln.position || '').trim(),
      process: normalizeProcess(ln.process),
      remark: (ln.remark || '').trim(),
      sort_order: i,
    }))
    .filter((ln) => ln.material_code && ln.qty_per > 0)
  if (!lines.length) {
    ElMessage.warning('至少保留一行有效物料（料号+用量）')
    return
  }
  saving.value = true
  try {
    const saved = await apiFetch<BomDetail>(`/planning/boms/${id}`, {
      method: 'PUT',
      body: JSON.stringify({
        model_code: code,
        model_name: form.model_name.trim() || code,
        model_spec: form.model_spec.trim(),
        purchase_no: form.purchase_no.trim(),
        customer_name: form.customer_name.trim(),
        bom_kind: form.bom_kind === 'assembly' ? 'assembly' : 'board',
        folder_name: buildFolderName(),
        remark: buildRemark(),
        is_active: form.is_active,
        lines,
      }),
    })
    detail.value = saved
    applyDetail(saved)
    editing.value = false
    ElMessage.success('已保存')
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function onDelete() {
  const id = currentBomId()
  if (!id || !detail.value) return
  try {
    await ElMessageBox.confirm(
      `确认删除 BOM「${detail.value.model_code || id}」？删除后不可恢复。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  deleting.value = true
  try {
    await apiFetch(`/planning/boms/${id}`, { method: 'DELETE' })
    ElMessage.success('已删除')
    router.push('/master/boms')
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败')
  } finally {
    deleting.value = false
  }
}

async function load() {
  const id = currentBomId()
  if (!id) return
  loading.value = true
  try {
    const d = await apiFetch<BomDetail>(`/planning/boms/${id}`)
    detail.value = d
    if (!editing.value) applyDetail(d)
    if (route.query.edit === '1' && !editing.value) {
      editing.value = true
      // 清掉 query，避免返回再进又自动进编辑
      router.replace({ path: `/master/boms/${id}` })
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '加载 BOM 失败')
    detail.value = null
  } finally {
    loading.value = false
  }
}

watch(
  () => route.params.id,
  () => {
    editing.value = false
    if (currentBomId()) void load()
  },
)
usePageReload(load)
</script>

<style scoped>
.bom-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.page-title {
  margin: 0;
  font-size: 18px;
}
.ver-label {
  color: var(--erp-text-muted, #888);
  font-size: 13px;
}
.head-form {
  margin-bottom: 8px;
}
.switch-row {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 32px;
}
.lines-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin: 4px 0 8px;
  font-weight: 600;
}
.muted {
  font-weight: 400;
  font-size: 12px;
  color: var(--erp-text-muted, #888);
}
</style>
