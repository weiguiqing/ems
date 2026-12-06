<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">标准工时</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            同步工程 SOP「标准工时」产能表；维护标产/人数，供 PMC 排线带出。大文件图片可手工导入。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap">
          <el-button type="primary" :loading="syncing" @click="onSync(false)">同步共享盘</el-button>
          <el-button :loading="syncing" @click="onSync(true)">强制全量同步</el-button>
          <el-button v-if="canAdd" type="primary" plain @click="openEdit()">新建</el-button>
          <el-button v-if="canExport" @click="onExport">导出</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-form :inline="true" @submit.prevent="onSearch">
          <el-form-item label="关键词">
            <el-input v-model="filters.q" clearable placeholder="机型/客户/线体" style="width: 220px" @keyup.enter="onSearch" />
          </el-form-item>
          <el-form-item label="客户代码">
            <el-input v-model="filters.customer_code" clearable placeholder="如 A061" style="width: 110px" />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="onSearch">查询</el-button>
            <el-button @click="onReset">重置</el-button>
          </el-form-item>
        </el-form>

        <el-table v-loading="loading" :data="rows" border stripe size="small" height="100%">
          <el-table-column prop="customer_code" label="客户" width="80" />
          <el-table-column prop="model_name" label="机型" min-width="220" show-overflow-tooltip />
          <el-table-column prop="upc_per_hour" label="标产/H" width="90" align="right" />
          <el-table-column prop="total_heads" label="总人数" width="80" align="right" />
          <el-table-column prop="plugin_heads" label="插件" width="70" align="right" />
          <el-table-column prop="qc_heads" label="QC" width="60" align="right" />
          <el-table-column prop="oven_heads" label="过炉" width="70" align="right" />
          <el-table-column prop="post_solder_heads" label="后焊" width="70" align="right" />
          <el-table-column prop="std_seconds" label="工时" width="70" align="right" />
          <el-table-column prop="line_body" label="线体" width="90" show-overflow-tooltip />
          <el-table-column label="T面" width="72" align="center">
            <template #default="{ row }">
              <el-image
                v-if="row.img_t_url"
                :src="row.img_t_url"
                :preview-src-list="[row.img_t_url]"
                fit="cover"
                style="width: 40px; height: 40px"
              />
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="B面" width="72" align="center">
            <template #default="{ row }">
              <el-image
                v-if="row.img_b_url"
                :src="row.img_b_url"
                :preview-src-list="[row.img_b_url]"
                fit="cover"
                style="width: 40px; height: 40px"
              />
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="source_file" label="来源" width="140" show-overflow-tooltip />
          <el-table-column v-if="canOps" label="操作" width="200" fixed="right">
            <template #default="{ row }">
              <el-button v-if="canEdit" link type="primary" @click="openEdit(row)">修改</el-button>
              <el-button link type="primary" @click="pickImage(row, 't')">导T图</el-button>
              <el-button link type="primary" @click="pickImage(row, 'b')">导B图</el-button>
              <el-button v-if="canDelete" link type="danger" @click="onDelete(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="margin-top: 10px; display: flex; justify-content: flex-end">
          <el-pagination
            :current-page="page"
            :page-size="pageSize"
            :total="total"
            layout="total, prev, pager, next"
            @current-change="(p: number) => { page = p; void load() }"
          />
        </div>
      </div>
    </div>

    <el-dialog v-model="editOpen" :title="form.id ? '修改标准工时' : '新建标准工时'" width="560px" destroy-on-close>
      <el-form label-width="100px">
        <el-form-item label="客户代码" required>
          <el-input v-model="form.customer_code" placeholder="A061" />
        </el-form-item>
        <el-form-item label="机型" required>
          <el-input v-model="form.model_name" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="标产/H">
          <el-input-number v-model="form.upc_per_hour" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item label="总人数">
          <el-input-number v-model="form.total_heads" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item label="插件人数">
          <el-input-number v-model="form.plugin_heads" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item label="QC">
          <el-input-number v-model="form.qc_heads" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item label="过炉人数">
          <el-input-number v-model="form.oven_heads" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item label="后焊人数">
          <el-input-number v-model="form.post_solder_heads" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item label="工时">
          <el-input-number v-model="form.std_seconds" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item label="线体">
          <el-input v-model="form.line_body" />
        </el-form-item>
        <el-form-item label="锡膏g">
          <el-input-number v-model="form.solder_paste_g" :min="0" :controls="false" style="width: 160px" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button v-if="canEdit" type="primary" :loading="saving" @click="doSave">保存</el-button>
      </template>
    </el-dialog>

    <input ref="fileRef" type="file" accept="image/*" style="display: none" @change="onFilePicked" />
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
    deleteStdWorkHour,
  exportStdWorkHoursBlob,
  fetchStdWorkHours,
  syncStdWorkHours,
  uploadStdWorkHourImage,
  upsertStdWorkHour,
  type StdWorkHour,
} from '@/api/stdWorkHours'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('eng-std-hours')

const loading = ref(false)
const syncing = ref(false)
const saving = ref(false)
const rows = ref<StdWorkHour[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 50
const filters = reactive({ q: '', customer_code: '' })
const editOpen = ref(false)
const form = reactive<Partial<StdWorkHour> & { customer_code: string; model_name: string }>({
  customer_code: '',
  model_name: '',
})
const fileRef = ref<HTMLInputElement | null>(null)
const uploadTarget = ref<{ id: number; side: 't' | 'b' } | null>(null)

async function load() {
  loading.value = true
  try {
    const res = await fetchStdWorkHours({
      q: filters.q.trim(),
      customer_code: filters.customer_code.trim(),
      page: page.value,
      page_size: pageSize,
    })
    rows.value = res.items || []
    total.value = res.total || 0
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function onSearch() {
  page.value = 1
  void load()
}

function onReset() {
  filters.q = ''
  filters.customer_code = ''
  page.value = 1
  void load()
}

function openEdit(row?: StdWorkHour) {
  Object.assign(form, {
    id: undefined,
    customer_code: '',
    model_name: '',
    upc_per_hour: undefined,
    total_heads: undefined,
    plugin_heads: undefined,
    qc_heads: undefined,
    oven_heads: undefined,
    post_solder_heads: undefined,
    std_seconds: undefined,
    line_body: '',
    solder_paste_g: undefined,
    remark: '',
  })
  if (row) Object.assign(form, row)
  editOpen.value = true
}

async function doSave() {
  if (!form.customer_code.trim() || !form.model_name.trim()) {
    ElMessage.warning('请填客户代码与机型')
    return
  }
  saving.value = true
  try {
    await upsertStdWorkHour({
      ...form,
      customer_code: form.customer_code.trim(),
      model_name: form.model_name.trim(),
    })
    ElMessage.success('已保存')
    editOpen.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onDelete(row: StdWorkHour) {
  try {
    await ElMessageBox.confirm(`删除 ${row.customer_code} / ${row.model_name}？`, '删除', { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteStdWorkHour(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  }
}

async function onSync(force: boolean) {
  syncing.value = true
  try {
    const res = await syncStdWorkHours({ force_all: force })
    const errN = Array.isArray(res.errors) ? res.errors.length : 0
    ElMessage.success(
      `同步完成：文件 ${res.files_ok}/${res.files_seen}，行 ${res.rows_upserted}，图 ${res.images_saved}` +
        (errN ? `，失败 ${errN}` : ''),
    )
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '同步失败')
  } finally {
    syncing.value = false
  }
}

async function onExport() {
  try {
    const { blob, filename } = await exportStdWorkHoursBlob({
      q: filters.q.trim(),
      customer_code: filters.customer_code.trim(),
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  }
}

function pickImage(row: StdWorkHour, side: 't' | 'b') {
  uploadTarget.value = { id: row.id, side }
  fileRef.value?.click()
}

async function onFilePicked(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  const target = uploadTarget.value
  input.value = ''
  if (!file || !target) return
  try {
    await uploadStdWorkHourImage(target.id, target.side, file)
    ElMessage.success('图片已导入')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导入失败')
  }
}

onMounted(() => {
  void load()
})
</script>
