<template>
  <el-dialog
    :model-value="modelValue"
    :title="dialogTitle"
    width="640px"
    destroy-on-close
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-if="barcode || modelCode" class="meta">
      <div v-if="barcode"><span>板码</span>{{ barcode }}</div>
      <div v-if="modelCode"><span>机型</span>{{ modelCode }}</div>
      <div v-if="result"><span>判定</span>{{ result }}</div>
    </div>
    <el-table :data="rows" size="small" border stripe max-height="420" empty-text="无不良明细">
      <el-table-column type="index" label="序号" width="56" align="center" />
      <el-table-column prop="refdes" label="位号" width="100" show-overflow-tooltip>
        <template #default="{ row }">{{ row.refdes || '—' }}</template>
      </el-table-column>
      <el-table-column prop="part_type" label="器件类型" width="120" show-overflow-tooltip>
        <template #default="{ row }">{{ row.part_type || '—' }}</template>
      </el-table-column>
      <el-table-column prop="phenomenon" label="现象" min-width="180" show-overflow-tooltip>
        <template #default="{ row }">
          <span class="ph">{{ row.phenomenon || '—' }}</span>
        </template>
      </el-table-column>
    </el-table>
    <template #footer>
      <el-button type="primary" @click="emit('update:modelValue', false)">关闭</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'

export type AoiDefectItem = {
  refdes?: string
  part_type?: string
  phenomenon?: string
}

const props = defineProps<{
  modelValue: boolean
  barcode?: string
  modelCode?: string
  result?: string
  items?: AoiDefectItem[] | null
  /** 无结构化 items 时，从摘要串兜底拆分 */
  fallbackText?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
}>()

const dialogTitle = computed(() => {
  const n = rows.value.length
  return n > 0 ? `不良明细（${n}）` : '不良明细'
})

function parseFallback(text: string): AoiDefectItem[] {
  const raw = (text || '').trim()
  if (!raw) return []
  return raw
    .split(/[;；|、]/)
    .map((s) => s.trim())
    .filter(Boolean)
    .map((seg) => {
      // "U8 连锡" / "R30（卧式电容）错件/缺件"
      const m = seg.match(/^([A-Za-z]+[0-9A-Za-z]*)\s*(?:[（(]([^）)]+)[）)])?\s*(.+)$/)
      if (m) {
        return {
          refdes: m[1],
          part_type: (m[2] || '').trim(),
          phenomenon: (m[3] || '').trim(),
        }
      }
      return { refdes: '', part_type: '', phenomenon: seg }
    })
}

const rows = computed(() => {
  const structured = (props.items || []).filter(
    (x) => (x.refdes || '').trim() || (x.phenomenon || '').trim() || (x.part_type || '').trim(),
  )
  if (structured.length) return structured
  return parseFallback(props.fallbackText || '')
})
</script>

<style scoped>
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 20px;
  margin-bottom: 12px;
  font-size: 13px;
  color: var(--el-text-color-regular);
}
.meta span {
  color: var(--el-text-color-secondary);
  margin-right: 6px;
}
.ph {
  color: var(--el-color-danger);
  font-weight: 600;
}
</style>
