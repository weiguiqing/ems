<template>
  <KgwListPage
    :loading="loading"
    :total="rows.length"
    :show-search="false"
    show-add
    @add="openEdit()"
    @refresh="load"
  >
    <template #filters>
      <div class="wh-policy">
        <div><b>自购通用料</b>：共用原料仓（RAW），不必按客户分仓</div>
        <div><b>客供 / 寄售 / 专料</b>：必须隔离，货主=客户（逻辑仓 CUS）</div>
        <div><b>成品按单出货</b>：可共用成品仓（GOOD），用订单号追溯</div>
        <div><b>线边仓</b>：调拨发料时从仓库扣账，结存归各部门线边仓（SMT/DIP/组装），不计入仓库库存</div>
      </div>
    </template>
    <el-table
      v-loading="loading"
      :data="rows"
      border
      stripe
      size="small"
      height="100%"
      highlight-current-row
      @row-dblclick="(row) => openEdit(row)"
    >
      <el-table-column type="index" label="#" width="48" />
      <el-table-column prop="code" label="仓库编码" width="140" />
      <el-table-column prop="name" label="仓库名称" min-width="180" />
      <el-table-column prop="wh_type" label="类型" width="100" />
      <el-table-column prop="sort_no" label="排序" width="70" align="right" />
      <el-table-column prop="remark" label="备注" min-width="160" show-overflow-tooltip />
      <el-table-column label="状态" width="70" align="center">
        <template #default="{ row }">
          <el-tag :type="row.is_active ? 'success' : 'info'" size="small" effect="plain">
            {{ row.is_active ? '启用' : '停用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="90" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openEdit(row)">修改</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog v-model="editOpen" :title="form.id ? '修改仓库' : '新增仓库'" width="480px" destroy-on-close>
      <el-form label-width="88px" size="small">
        <el-form-item label="仓库编码" required>
          <el-input v-model="form.code" :disabled="!!form.id" />
        </el-form-item>
        <el-form-item label="仓库名称" required>
          <el-input v-model="form.name" />
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="form.wh_type" clearable placeholder="选择类型" style="width: 100%">
            <el-option label="原料 raw" value="raw" />
            <el-option label="客供 customer" value="customer" />
            <el-option label="成品 fg" value="fg" />
            <el-option label="良品 good" value="good" />
            <el-option label="待检 inspect" value="inspect" />
            <el-option label="退货 return" value="return" />
            <el-option label="在制 wip" value="wip" />
            <el-option label="线边 line" value="line" />
            <el-option label="其他 other" value="other" />
          </el-select>
        </el-form-item>
        <el-form-item label="排序"><el-input-number v-model="form.sort_no" :min="0" /></el-form-item>
        <el-form-item label="启用"><el-switch v-model="form.is_active" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </KgwListPage>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { usePageReload } from '@/composables/usePageReload'
import { ElMessage } from 'element-plus'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import { fetchWarehouses, saveWarehouse, type Warehouse } from '@/api/master'

const loading = ref(false)
const saving = ref(false)
const rows = ref<Warehouse[]>([])
const editOpen = ref(false)
const form = reactive({
  id: 0 as number | undefined,
  code: '',
  name: '',
  wh_type: '',
  remark: '',
  is_active: true,
  sort_no: 0 })

async function load() {
  loading.value = true
  try {
    const res = await fetchWarehouses(false)
    rows.value = res.items || []
  } catch (e: any) {
    ElMessage.error(e?.message || '加载失败')
  } finally {
    loading.value = false
  }
}

function openEdit(row?: Warehouse) {
  if (row) Object.assign(form, { ...row })
  else
    Object.assign(form, {
      id: undefined,
      code: '',
      name: '',
      wh_type: '',
      remark: '',
      is_active: true,
      sort_no: 0 })
  editOpen.value = true
}

async function save() {
  if (!form.code.trim() || !form.name.trim()) {
    ElMessage.warning('请填写编码和名称')
    return
  }
  saving.value = true
  try {
    await saveWarehouse({ ...form, id: form.id || undefined } as any)
    ElMessage.success('已保存')
    editOpen.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

usePageReload(load)
</script>

<style scoped>
.wh-policy {
  width: 100%;
  color: var(--erp-text-muted);
  font-size: 12px;
  line-height: 1.7;
}
</style>
