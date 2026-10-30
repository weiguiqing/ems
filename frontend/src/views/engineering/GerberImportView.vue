<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">Gerber 导入</h2>
          <p class="sub">上传 Gerber 压缩包（.zip），按成品编码挂到对应 BOM。</p>
        </div>
        <div class="toolbar-actions">
          <el-button size="small" @click="$router.push('/engineering/gerbers')">查看 Gerber 清单</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-form label-width="110px" size="small" style="max-width: 720px">
          <el-form-item label="ZIP 文件" required>
            <input ref="fileInput" type="file" accept=".zip" @change="onFileChange" />
            <div class="hint">请上传 Gerber 资料压缩包</div>
            <div v-if="fileName" class="hint">已选：{{ fileName }}</div>
          </el-form-item>
          <el-form-item label="成品编码" required>
            <el-input v-model="form.model_code" clearable placeholder="与 BOM 成品编码一致" />
          </el-form-item>
          <el-form-item label="客户内部码" required>
            <el-input v-model="form.internal_code" clearable placeholder="如 KGW / A001" />
          </el-form-item>
          <el-form-item label="BOM ID">
            <el-input-number v-model="form.bom_model_id" :min="0" controls-position="right" style="width: 100%" />
          </el-form-item>
          <el-form-item label="订单/BOM号">
            <el-input v-model="form.purchase_no" clearable placeholder="按订单隔离的客户必填；可从 BOM 自动带出" />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :loading="importing" :disabled="!canImport" @click="onImport">确认导入</el-button>
            <el-button @click="reset">清空</el-button>
          </el-form-item>
        </el-form>
        <el-alert
          v-if="lastMsg"
          :title="lastMsg"
          :type="lastOk ? 'success' : 'warning'"
          show-icon
          :closable="false"
          style="max-width: 720px; margin-top: 12px"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { importGerber } from '@/api/engineeringAssets'

const route = useRoute()
const router = useRouter()
const fileInput = ref<HTMLInputElement | null>(null)
const file = ref<File | null>(null)
const fileName = ref('')
const importing = ref(false)
const lastMsg = ref('')
const lastOk = ref(false)
const form = ref({
  model_code: '',
  internal_code: 'KGW',
  bom_model_id: 0,
  purchase_no: '',
})

const canImport = computed(
  () => !!file.value && !!form.value.model_code.trim() && !!form.value.internal_code.trim(),
)

function applyQuery() {
  const q = route.query
  if (q.model_code) form.value.model_code = String(q.model_code)
  if (q.internal_code) form.value.internal_code = String(q.internal_code)
  if (q.bom_model_id) form.value.bom_model_id = Number(q.bom_model_id) || 0
  if (q.purchase_no) form.value.purchase_no = String(q.purchase_no)
}

function onFileChange(ev: Event) {
  const input = ev.target as HTMLInputElement
  const f = input.files?.[0] || null
  file.value = f
  fileName.value = f?.name || ''
}

function reset() {
  file.value = null
  fileName.value = ''
  if (fileInput.value) fileInput.value.value = ''
  form.value = { model_code: '', internal_code: 'KGW', bom_model_id: 0, purchase_no: '' }
  lastMsg.value = ''
  applyQuery()
}

async function onImport() {
  if (!canImport.value || !file.value) return
  importing.value = true
  lastMsg.value = ''
  try {
    const fd = new FormData()
    fd.append('file', file.value)
    fd.append('internal_code', form.value.internal_code.trim())
    fd.append('model_code', form.value.model_code.trim())
    if (form.value.bom_model_id) fd.append('bom_model_id', String(form.value.bom_model_id))
    if (form.value.purchase_no.trim()) fd.append('purchase_no', form.value.purchase_no.trim())
    const res = await importGerber(fd)
    lastOk.value = res.status === 'success'
    lastMsg.value = res.message || (lastOk.value ? `已导入 ${res.file_count || 0} 个文件` : '导入未成功')
    if (lastOk.value) {
      ElMessage.success(lastMsg.value)
      await router.push('/engineering/gerbers')
    } else {
      ElMessage.warning(lastMsg.value)
    }
  } catch (e: any) {
    lastOk.value = false
    lastMsg.value = e?.message || '导入失败'
    ElMessage.error(lastMsg.value)
  } finally {
    importing.value = false
  }
}

onMounted(applyQuery)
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
  flex-wrap: wrap;
}
.hint {
  margin-top: 4px;
  color: var(--erp-text-muted);
  font-size: 12px;
}
</style>
