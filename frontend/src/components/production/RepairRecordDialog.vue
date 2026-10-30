<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="520px"
    destroy-on-close
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-if="barcode" class="meta">
      <div><span>板码</span>{{ barcode }}</div>
      <div v-if="modelCode"><span>料号</span>{{ modelCode }}</div>
      <div v-if="hintPairs" class="hint">机台：{{ hintPairs }}</div>
    </div>
    <el-form label-position="top" @submit.prevent>
      <el-form-item label="不良现象" required>
        <el-input
          v-model="form.defect_symptom"
          type="textarea"
          :rows="2"
          maxlength="512"
          show-word-limit
          placeholder="例如：连锡、反向、虚焊…"
        />
      </el-form-item>
      <el-form-item label="维修位号" required>
        <el-input
          v-model="form.repair_refdes"
          maxlength="256"
          show-word-limit
          placeholder="例如：U8,U6,D25"
        />
      </el-form-item>
      <el-form-item label="怎么修好的" required>
        <el-input
          v-model="form.repair_action"
          type="textarea"
          :rows="3"
          maxlength="512"
          show-word-limit
          placeholder="例如：去除连锡；纠正 U6 极性…"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" :loading="saving" @click="onSave">保存留档</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { recordRepairFromDevice } from '@/api/processScan'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    barcode?: string
    purchaseNo?: string
    modelCode?: string
    failStation?: string
    /** 机台配对提示，如 U8 连锡；U6 反向 */
    hintPairs?: string
    /** 预填不良现象 */
    presetSymptom?: string
    /** 预填位号（纯位号，无代码） */
    presetRefdes?: string
  }>(),
  {
    barcode: '',
    purchaseNo: '',
    modelCode: '',
    failStation: 'W07',
    hintPairs: '',
    presetSymptom: '',
    presetRefdes: '',
  },
)

const emit = defineEmits<{
  'update:modelValue': [boolean]
  saved: []
}>()

const saving = ref(false)
const form = reactive({
  defect_symptom: '',
  repair_refdes: '',
  repair_action: '',
})

const title = '登记维修留档'

watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    form.defect_symptom = (props.presetSymptom || '').trim()
    form.repair_refdes = (props.presetRefdes || '').trim()
    form.repair_action = ''
  },
)

async function onSave() {
  const code = (props.barcode || '').trim()
  if (!code) {
    ElMessage.warning('缺少板码')
    return
  }
  saving.value = true
  try {
    const res = await recordRepairFromDevice({
      barcode: code,
      fail_station: props.failStation || 'W07',
      purchase_no: props.purchaseNo || '',
      model_code: props.modelCode || '',
      remark: 'SMT-AOI不良送修',
      defect_symptom: form.defect_symptom,
      repair_refdes: form.repair_refdes,
      repair_action: form.repair_action,
    })
    ElMessage.success(res.message || '已保存')
    emit('update:modelValue', false)
    emit('saved')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.meta {
  margin-bottom: 12px;
  font-size: 13px;
  color: #334155;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.meta span {
  color: #94a3b8;
  margin-right: 8px;
}
.hint {
  color: #c2410c;
  font-size: 12px;
  line-height: 1.4;
}
</style>
