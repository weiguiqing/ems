<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">角色管理</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            按 MRS：每个界面勾选 查看 / 新增 / 修改 / 删除 / 审核 / 反审核 / 导出。不勾查看即不可进；只勾查看即只可查看。
          </p>
        </div>
        <div style="display: flex; gap: 8px">
          <el-input v-model="q" clearable placeholder="编码/名称" style="width: 180px" @keyup.enter="load" />
          <el-button :loading="loading" @click="load">刷新</el-button>
          <el-button v-if="can('org-roles', 'add')" type="primary" @click="openEdit()">新建角色</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-table v-loading="loading" :data="rows" border stripe size="small" max-height="calc(100vh - 280px)">
          <el-table-column prop="code" label="编码" width="120" />
          <el-table-column prop="name" label="名称" width="140" />
          <el-table-column label="类型" width="90">
            <template #default="{ row }">
              <el-tag :type="row.is_system ? 'warning' : ''" size="small">
                {{ row.is_system ? '系统' : '自定义' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="sort_order" label="排序" width="72" align="right" />
          <el-table-column label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
                {{ row.is_active ? '启用' : '停用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" min-width="100" show-overflow-tooltip />
          <el-table-column label="操作" width="200" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openView(row)">查看</el-button>
              <el-button v-if="can('org-roles', 'edit')" link type="primary" @click="openEdit(row)">编辑</el-button>
              <el-button
                v-if="can('org-roles', 'delete')"
                link
                type="danger"
                :disabled="row.is_system"
                @click="onRemove(row)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <el-dialog v-model="viewOpen" :title="`查看权限 · ${viewTitle}`" width="980px" destroy-on-close>
      <p style="margin: 0 0 10px; color: var(--erp-text-muted); font-size: 13px">
        只读。要改请点列表里的「编辑」。
      </p>
      <ActionMatrix v-model="viewActions" disabled hide-tools />
      <template #footer>
        <el-button type="primary" @click="viewOpen = false">关闭</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="open" :title="form.id ? '编辑角色' : '新建角色'" width="980px" destroy-on-close>
      <el-form label-width="100px">
        <el-form-item label="编码" required>
          <el-input v-model="form.code" :disabled="!!form.id" placeholder="小写字母，如 sales / warehouse" />
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="form.name" :disabled="readOnly" />
        </el-form-item>
        <el-form-item label="界面权限">
          <ActionMatrix v-model="form.page_actions" :disabled="readOnly" />
        </el-form-item>
        <el-form-item label="排序"><el-input-number v-model="form.sort_order" :min="0" :disabled="readOnly" /></el-form-item>
        <el-form-item v-if="form.id" label="状态">
          <el-switch v-model="form.is_active" active-text="启用" inactive-text="停用" :disabled="readOnly" />
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="2" :disabled="readOnly" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="open = false">取消</el-button>
        <el-button v-if="!readOnly" type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { usePerms } from '@/composables/usePerms'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createRole, deleteRole, fetchRoles, patchRole, type OrgRole } from '@/api/org'
import ActionMatrix from '@/components/org/ActionMatrix.vue'

const { can } = usePerms()
const loading = ref(false)
const saving = ref(false)
const q = ref('')
const rows = ref<OrgRole[]>([])
const open = ref(false)
const viewOpen = ref(false)
const viewTitle = ref('')
const viewActions = ref<Record<string, string[]>>({})
const form = reactive({
  id: 0,
  code: '',
  name: '',
  page_actions: {} as Record<string, string[]>,
  sort_order: 0,
  is_active: true,
  remark: '',
})
const readOnly = computed(() => !!form.id && !can('org-roles', 'edit') && !can('org-roles', 'add'))

function roleActions(row?: OrgRole) {
  if (!row) return {}
  const acts = { ...(row.page_actions || {}) }
  if (!Object.keys(acts).length && row.page_keys?.length) {
    const all = ['view', 'add', 'edit', 'delete', 'audit', 'unaudit', 'export']
    return Object.fromEntries(row.page_keys.map((k) => [k, [...all]]))
  }
  return acts
}

function openView(row: OrgRole) {
  viewTitle.value = `${row.name}（${row.code}）`
  viewActions.value = roleActions(row)
  viewOpen.value = true
}

async function load() {
  loading.value = true
  try {
    rows.value = (await fetchRoles({ q: q.value.trim() || undefined })).items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function openEdit(row?: OrgRole) {
  form.id = row?.id || 0
  form.code = row?.code || ''
  form.name = row?.name || ''
  form.page_actions = roleActions(row)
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
    const page_keys = Object.keys(form.page_actions).filter((k) => (form.page_actions[k] || []).includes('view'))
    if (form.id) {
      await patchRole(form.id, {
        name: form.name,
        page_keys,
        page_actions: form.page_actions,
        sort_order: form.sort_order,
        is_active: form.is_active,
        remark: form.remark,
      })
    } else {
      await createRole({
        code: form.code,
        name: form.name,
        page_keys,
        page_actions: form.page_actions,
        sort_order: form.sort_order,
        remark: form.remark,
      })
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

async function onRemove(row: OrgRole) {
  try {
    await ElMessageBox.confirm(`确定删除角色「${row.name}」？`, '删除')
    await deleteRole(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e instanceof Error ? e.message : '删除失败')
  }
}

usePageReload(load)
</script>
