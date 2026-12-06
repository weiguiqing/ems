<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">角色管理</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            按 MRS：每个界面勾选 查看 / 新增 / 修改 / 删除 / 审核 / 反审核 / 导出 / 操作列。不勾查看＝侧栏不显示；只勾查看＝只读且无操作列；勾「操作列」才显示列表右侧操作。
          </p>
        </div>
        <div style="display: flex; gap: 8px">
          <el-input v-model="q" clearable placeholder="编码/名称" style="width: 180px" @keyup.enter="load" />
          <el-button size="small" type="primary" plain title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">
            列设置
          </el-button>
          <el-button :loading="loading" @click="load">刷新</el-button>
          <el-button v-if="can('org-roles', 'add')" type="primary" @click="openEdit()">新建角色</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-table v-loading="loading" :data="rows" border stripe size="small" height="100%">
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="colSizeProps(col.key, col.width)"
            :fixed="colFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <el-tag v-if="col.key === 'is_system'" :type="row.is_system ? 'warning' : ''" size="small">
                {{ row.is_system ? '系统' : '自定义' }}
              </el-tag>
              <el-tag v-else-if="col.key === 'is_active'" :type="row.is_active ? 'success' : 'info'" size="small">
                {{ row.is_active ? '启用' : '停用' }}
              </el-tag>
              <span v-else>{{ col.prop ? row[col.prop as keyof OrgRole] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="200" fixed="right">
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

    <TableLayoutDialog
      v-model="layoutDialogOpen"
      :order="layoutOrder"
      :widths="layoutWidths"
      :visible="layoutVisible"
      :frozen="layoutFrozen"
      :order-labels="ORDER_LABELS"
      :default-order="DEFAULT_ORDER"
      :default-widths="DEFAULT_WIDTHS"
      @apply="applyLayout"
    />

    <el-dialog
      v-model="viewOpen"
      :title="`查看权限 · ${viewTitle}`"
      width="1120px"
      top="4vh"
      destroy-on-close
      class="role-editor-dialog"
    >
      <div class="role-editor">
        <div class="role-editor-banner role-editor-banner--view">
          <div>
            <div class="role-editor-kicker">只读预览</div>
            <div class="role-editor-title">{{ viewTitle }}</div>
            <p class="role-editor-desc">只显示已勾选界面。要改请回列表点「编辑」。</p>
          </div>
        </div>
        <section class="role-editor-panel">
          <header class="role-editor-panel-head">
            <strong>界面 × 动作矩阵</strong>
            <span>动作：查看 / 新增 / 修改 / 删除 / 审核 / 反审核 / 导出 / 操作列</span>
          </header>
          <ActionMatrix v-model="viewActions" disabled hide-tools only-granted />
        </section>
      </div>
      <template #footer>
        <el-button type="primary" @click="viewOpen = false">关闭</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="open"
      :title="form.id ? '编辑角色' : '新建角色'"
      width="1120px"
      top="4vh"
      destroy-on-close
      class="role-editor-dialog"
    >
      <div class="role-editor">
        <div class="role-editor-banner">
          <div>
            <div class="role-editor-kicker">{{ form.id ? '编辑权限包' : '新建权限包' }}</div>
            <div class="role-editor-title">{{ form.name || '未命名角色' }}</div>
            <p class="role-editor-desc">
              左侧点模块跳转；勾选「查看」才进菜单；勾选「操作列」才显示列表右侧操作。
            </p>
          </div>
          <div class="role-editor-id">
            <div class="role-id-field">
              <label>编码 <em>*</em></label>
              <el-input
                v-model="form.code"
                :disabled="!!form.id"
                placeholder="如 smtlineleader"
              />
            </div>
            <div class="role-id-field">
              <label>名称 <em>*</em></label>
              <el-input v-model="form.name" :disabled="readOnly" placeholder="如 生产班长" />
            </div>
          </div>
        </div>

        <section class="role-editor-panel">
          <header class="role-editor-panel-head">
            <strong>界面权限</strong>
            <span>按模块分组勾选；可用筛界面 / 本组全权 / 本页快捷</span>
          </header>
          <ActionMatrix v-model="form.page_actions" :disabled="readOnly" />
        </section>

        <section class="role-editor-meta">
          <div class="role-meta-item">
            <label>排序</label>
            <el-input-number v-model="form.sort_order" :min="0" :disabled="readOnly" />
          </div>
          <div v-if="form.id" class="role-meta-item">
            <label>状态</label>
            <el-switch
              v-model="form.is_active"
              inline-prompt
              active-text="启用"
              inactive-text="停用"
              :disabled="readOnly"
            />
          </div>
          <div class="role-meta-item role-meta-item--grow">
            <label>备注</label>
            <el-input
              v-model="form.remark"
              type="textarea"
              :rows="2"
              :disabled="readOnly"
              placeholder="可选：说明该角色适用岗位"
            />
          </div>
        </section>
      </div>
      <template #footer>
        <el-button @click="open = false">取消</el-button>
        <el-button v-if="!readOnly" type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, reactive, ref } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { usePerms } from '@/composables/usePerms'
import { MRS_ACTIONS } from '@/perms'
import { useTableLayout } from '@/composables/useTableLayout'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createRole, deleteRole, fetchRoles, patchRole, type OrgRole } from '@/api/org'
import ActionMatrix from '@/components/org/ActionMatrix.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
const { canOps } = usePagePerms('org-roles')


type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'code', label: '编码', prop: 'code', width: 120 },
  { key: 'name', label: '名称', prop: 'name', width: 140 },
  { key: 'is_system', label: '类型', width: 90 },
  { key: 'sort_order', label: '排序', prop: 'sort_order', width: 72, align: 'right' },
  { key: 'is_active', label: '状态', width: 80 },
  { key: 'remark', label: '备注', prop: 'remark', width: 100, tooltip: true },
]
const colMeta = Object.fromEntries(COL_DEFS.map((c) => [c.key, c])) as Record<string, ColDef>
const DEFAULT_ORDER = COL_DEFS.map((c) => c.key)
const DEFAULT_WIDTHS = Object.fromEntries(COL_DEFS.map((c) => [c.key, c.width])) as Record<string, number>
const ORDER_LABELS = COL_DEFS.map((c) => ({ key: c.key, label: c.label }))

const {
  order: layoutOrder,
  widths: layoutWidths,
  visible: layoutVisible,
  frozen: layoutFrozen,
  colWidth,
  colSizeProps,
  colFixed,
  isColVisible,
  applyLayout,
} = useTableLayout({
  tableKey: 'org.roles',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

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
    const all = MRS_ACTIONS.map((a) => a.key)
    return Object.fromEntries(row.page_keys.map((k) => [k, [...all]]))
  }
  return acts
}

function openView(row: OrgRole) {
  viewTitle.value = `${row.name}（${row.code}）`
  viewActions.value = roleActions(row)
  viewOpen.value = true
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    rows.value = (await fetchRoles({ q: q.value.trim() || undefined })).items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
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

<style scoped>
.role-editor {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.role-editor-banner {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(280px, 0.9fr);
  gap: 16px;
  padding: 16px 18px;
  border-radius: 12px;
  border: 1px solid #d7e3f4;
  background:
    radial-gradient(1200px 180px at 0% 0%, rgba(47, 128, 237, 0.16), transparent 55%),
    linear-gradient(135deg, #f7faff 0%, #eef4fb 55%, #f8fafc 100%);
}

.role-editor-banner--view {
  grid-template-columns: 1fr;
}

.role-editor-kicker {
  font-size: 12px;
  letter-spacing: 0.04em;
  color: #3b82f6;
  font-weight: 600;
  margin-bottom: 4px;
}

.role-editor-title {
  font-size: 20px;
  font-weight: 700;
  color: #0f172a;
  line-height: 1.25;
}

.role-editor-desc {
  margin: 6px 0 0;
  color: #64748b;
  font-size: 13px;
  line-height: 1.45;
}

.role-editor-id {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  align-content: start;
}

.role-id-field label,
.role-meta-item label {
  display: block;
  margin-bottom: 4px;
  font-size: 12px;
  color: #475569;
  font-weight: 600;
}

.role-id-field label em,
.role-meta-item label em {
  color: #dc2626;
  font-style: normal;
  margin-left: 2px;
}

.role-editor-panel {
  border: 1px solid #dbe3ef;
  border-radius: 12px;
  padding: 12px;
  background: #fff;
  box-shadow: 0 1px 0 rgba(15, 23, 42, 0.03);
}

.role-editor-panel-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px 12px;
  margin-bottom: 10px;
}

.role-editor-panel-head strong {
  font-size: 14px;
  color: #0f172a;
}

.role-editor-panel-head span {
  font-size: 12px;
  color: #64748b;
}

.role-editor-meta {
  display: grid;
  grid-template-columns: 140px 140px minmax(0, 1fr);
  gap: 12px;
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid #dbe3ef;
  background: #f8fafc;
}

.role-meta-item--grow {
  min-width: 0;
}

@media (max-width: 960px) {
  .role-editor-banner,
  .role-editor-id,
  .role-editor-meta {
    grid-template-columns: 1fr;
  }
}
</style>
