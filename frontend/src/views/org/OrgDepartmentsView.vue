<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">部门管理</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">维护公司部门与上下级关系</p>
        </div>
        <div style="display: flex; gap: 8px">
          <el-input v-model="q" clearable placeholder="编码/名称" style="width: 180px" @keyup.enter="load" />
          <el-button :loading="loading" @click="load">刷新</el-button>
          <el-button type="primary" @click="openEdit()">新建部门</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-table v-loading="loading" :data="rows" border stripe size="small" max-height="calc(100vh - 280px)">
          <el-table-column prop="code" label="编码" width="120" />
          <el-table-column prop="name" label="名称" min-width="140" />
          <el-table-column label="上级部门" width="140">
            <template #default="{ row }">{{ parentName(row.parent_id) }}</template>
          </el-table-column>
          <el-table-column prop="manager" label="负责人" width="120" />
          <el-table-column prop="sort_order" label="排序" width="72" align="right" />
          <el-table-column label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
                {{ row.is_active ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="120" show-overflow-tooltip />
          <el-table-column label="操作" width="160" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
              <el-button link type="danger" @click="onRemove(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <el-dialog v-model="open" :title="form.id ? '编辑部门' : '新建部门'" width="480px" destroy-on-close>
      <el-form label-width="90px">
        <el-form-item label="编码" required>
          <el-input v-model="form.code" :disabled="!!form.id" placeholder="如 D-SALES" />
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="form.name" />
        </el-form-item>
        <el-form-item label="上级部门">
          <el-select v-model="form.parent_id" clearable placeholder="无（顶级）" style="width: 100%">
            <el-option
              v-for="d in parentOptions"
              :key="d.id"
              :label="`${d.name}（${d.code}）`"
              :value="d.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="负责人"><el-input v-model="form.manager" /></el-form-item>
        <el-form-item label="排序"><el-input-number v-model="form.sort_order" :min="0" /></el-form-item>
        <el-form-item v-if="form.id" label="状态">
          <el-switch v-model="form.is_active" active-text="启用" inactive-text="停用" />
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="open = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createDepartment,
  deleteDepartment,
  fetchDepartments,
  patchDepartment,
  type OrgDepartment } from '@/api/org'

const loading = ref(false)
const saving = ref(false)
const q = ref('')
const rows = ref<OrgDepartment[]>([])
const open = ref(false)
const form = reactive({
  id: 0,
  code: '',
  name: '',
  parent_id: null as number | null,
  manager: '',
  sort_order: 0,
  is_active: true,
  remark: '' })

const parentOptions = computed(() => rows.value.filter((d) => d.id !== form.id))

function parentName(id?: number | null) {
  if (!id) return '—'
  return rows.value.find((d) => d.id === id)?.name || `#${id}`
}

async function load() {
  loading.value = true
  try {
    rows.value = (await fetchDepartments({ q: q.value.trim() || undefined })).items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function openEdit(row?: OrgDepartment) {
  form.id = row?.id || 0
  form.code = row?.code || ''
  form.name = row?.name || ''
  form.parent_id = row?.parent_id ?? null
  form.manager = row?.manager || ''
  form.sort_order = row?.sort_order ?? 0
  form.is_active = row?.is_active ?? true
  form.remark = row?.remark || ''
  open.value = true
}

async function onSave() {
  if (!form.name.trim() || (!form.id && !form.code.trim())) {
    ElMessage.warning('请填写编码与名称')
    return
  }
  saving.value = true
  try {
    if (form.id) {
      await patchDepartment(form.id, {
        name: form.name,
        parent_id: form.parent_id,
        clear_parent: form.parent_id == null,
        manager: form.manager,
        sort_order: form.sort_order,
        is_active: form.is_active,
        remark: form.remark })
    } else {
      await createDepartment({
        code: form.code,
        name: form.name,
        parent_id: form.parent_id,
        manager: form.manager,
        sort_order: form.sort_order,
        remark: form.remark })
    }
    ElMessage.success('已保存')
    open.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onRemove(row: OrgDepartment) {
  try {
    await ElMessageBox.confirm(`确定删除部门「${row.name}」？`, '删除')
    await deleteDepartment(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e instanceof Error ? e.message : '删除失败')
  }
}

usePageReload(load)
</script>
