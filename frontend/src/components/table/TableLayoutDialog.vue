<template>
  <el-dialog
    :model-value="modelValue"
    title="列设置"
    width="600px"
    destroy-on-close
    @update:model-value="emit('update:modelValue', $event)"
  >
    <p class="hint">
      勾选显示、上下调顺序、改宽度后点确定。左侧冻结请在表头筛选小窗点「冻结」。偏好跟当前账号保存。
    </p>

    <h4 class="sec">主列</h4>
    <div v-for="(row, idx) in draftOrder" :key="'o-' + row.key" class="row">
      <el-checkbox
        v-if="!row.group"
        v-model="draftVisible[row.key]"
        class="vis"
      />
      <span v-else class="vis-placeholder" />
      <span class="name">{{ row.label }}</span>
      <span v-if="row.group" class="tag">组</span>
      <el-input-number
        v-if="!row.group"
        v-model="draftWidths[row.key]"
        :min="48"
        :max="800"
        :step="10"
        size="small"
        controls-position="right"
        class="w-input"
      />
      <span v-else class="w-placeholder">—</span>
      <el-button-group>
        <el-button size="small" :disabled="idx === 0" @click="moveOrder(idx, -1)">上移</el-button>
        <el-button size="small" :disabled="idx >= draftOrder.length - 1" @click="moveOrder(idx, 1)">下移</el-button>
      </el-button-group>
    </div>

    <template v-for="g in groupSections" :key="'g-' + g.key">
      <h4 class="sec">{{ g.label }} · 子列</h4>
      <div v-for="(row, idx) in draftGroups[g.key]" :key="g.key + '-' + row.key" class="row">
        <el-checkbox v-model="draftVisible[row.key]" class="vis" />
        <span class="name">{{ row.label }}</span>
        <el-input-number
          v-model="draftWidths[row.key]"
          :min="48"
          :max="800"
          :step="10"
          size="small"
          controls-position="right"
          class="w-input"
        />
        <el-button-group>
          <el-button size="small" :disabled="idx === 0" @click="moveGroup(g.key, idx, -1)">上移</el-button>
          <el-button
            size="small"
            :disabled="idx >= (draftGroups[g.key]?.length || 0) - 1"
            @click="moveGroup(g.key, idx, 1)"
          >下移</el-button>
        </el-button-group>
      </div>
    </template>

    <template #footer>
      <el-button @click="onReset">恢复默认</el-button>
      <el-button @click="emit('update:modelValue', false)">取消</el-button>
      <el-button type="primary" @click="onConfirm">确定</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'

export type LayoutLabelItem = { key: string; label: string; group?: boolean }
export type LayoutGroupSection = { key: string; label: string; items: LayoutLabelItem[] }

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    order: string[]
    groupOrder?: Record<string, string[]>
    widths: Record<string, number>
    visible?: Record<string, boolean>
    /** 保留字段：冻结改由表头小窗操作，弹窗不再编辑 */
    frozen?: Record<string, boolean>
    orderLabels: LayoutLabelItem[]
    groupSections?: LayoutGroupSection[]
    defaultOrder: string[]
    defaultGroupOrder?: Record<string, string[]>
    defaultWidths: Record<string, number>
    defaultVisible?: Record<string, boolean>
    defaultFrozen?: Record<string, boolean>
  }>(),
  {
    groupOrder: () => ({}),
    visible: () => ({}),
    frozen: () => ({}),
    groupSections: () => [],
    defaultGroupOrder: () => ({}),
    defaultVisible: () => ({}),
    defaultFrozen: () => ({}),
  },
)

const emit = defineEmits<{
  'update:modelValue': [boolean]
  apply: [payload: {
    order: string[]
    groupOrder: Record<string, string[]>
    widths: Record<string, number>
    visible: Record<string, boolean>
  }]
}>()

const draftOrder = ref<LayoutLabelItem[]>([])
const draftGroups = reactive<Record<string, LayoutLabelItem[]>>({})
const draftWidths = reactive<Record<string, number>>({})
const draftVisible = reactive<Record<string, boolean>>({})

function labelMap(items: LayoutLabelItem[]) {
  return Object.fromEntries(items.map((i) => [i.key, i.label]))
}

function allLeafKeys(): string[] {
  const keys: string[] = []
  for (const row of draftOrder.value) {
    if (!row.group) keys.push(row.key)
  }
  for (const g of props.groupSections) {
    for (const row of draftGroups[g.key] || []) keys.push(row.key)
  }
  return keys
}

function hydrate() {
  const oMap = labelMap(props.orderLabels)
  draftOrder.value = props.order.map((k) => {
    const meta = props.orderLabels.find((x) => x.key === k)
    return { key: k, label: meta?.label || oMap[k] || k, group: !!meta?.group }
  })
  for (const g of props.groupSections) {
    const gMap = labelMap(g.items)
    draftGroups[g.key] = (props.groupOrder[g.key] || g.items.map((i) => i.key)).map((k) => ({
      key: k,
      label: gMap[k] || k,
    }))
  }
  for (const k of Object.keys(draftWidths)) delete draftWidths[k]
  Object.assign(draftWidths, { ...props.defaultWidths, ...props.widths })
  for (const k of Object.keys(draftVisible)) delete draftVisible[k]
  const visDefaults: Record<string, boolean> = {}
  for (const k of Object.keys(props.defaultWidths)) visDefaults[k] = props.defaultVisible[k] !== false
  for (const item of props.orderLabels) {
    if (!item.group) visDefaults[item.key] = props.defaultVisible[item.key] !== false
  }
  for (const g of props.groupSections) {
    for (const item of g.items) visDefaults[item.key] = props.defaultVisible[item.key] !== false
  }
  Object.assign(draftVisible, visDefaults, props.visible)
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) hydrate()
  },
)

function moveOrder(idx: number, delta: number) {
  const to = idx + delta
  if (to < 0 || to >= draftOrder.value.length) return
  const next = draftOrder.value.slice()
  const [item] = next.splice(idx, 1)
  next.splice(to, 0, item)
  draftOrder.value = next
}

function moveGroup(groupKey: string, idx: number, delta: number) {
  const arr = draftGroups[groupKey]
  if (!arr) return
  const to = idx + delta
  if (to < 0 || to >= arr.length) return
  const next = arr.slice()
  const [item] = next.splice(idx, 1)
  next.splice(to, 0, item)
  draftGroups[groupKey] = next
}

function onReset() {
  draftOrder.value = props.defaultOrder.map((k) => {
    const meta = props.orderLabels.find((x) => x.key === k)
    return { key: k, label: meta?.label || k, group: !!meta?.group }
  })
  for (const g of props.groupSections) {
    const defs = props.defaultGroupOrder[g.key] || g.items.map((i) => i.key)
    const gMap = labelMap(g.items)
    draftGroups[g.key] = defs.map((k) => ({ key: k, label: gMap[k] || k }))
  }
  for (const k of Object.keys(draftWidths)) delete draftWidths[k]
  Object.assign(draftWidths, { ...props.defaultWidths })
  for (const k of Object.keys(draftVisible)) delete draftVisible[k]
  const vis: Record<string, boolean> = {}
  for (const k of Object.keys(props.defaultWidths)) vis[k] = props.defaultVisible[k] !== false
  for (const item of props.orderLabels) {
    if (!item.group) vis[item.key] = props.defaultVisible[item.key] !== false
  }
  for (const g of props.groupSections) {
    for (const item of g.items) vis[item.key] = props.defaultVisible[item.key] !== false
  }
  Object.assign(draftVisible, vis)
}

function onConfirm() {
  const leaf = allLeafKeys()
  const shown = leaf.filter((k) => draftVisible[k] !== false)
  if (!shown.length) {
    ElMessage.warning('至少保留一列显示')
    return
  }
  const widths: Record<string, number> = {}
  for (const [k, v] of Object.entries(draftWidths)) {
    const n = Number(v)
    if (Number.isFinite(n)) widths[k] = Math.min(800, Math.max(48, Math.round(n)))
  }
  emit('apply', {
    order: draftOrder.value.map((r) => r.key),
    groupOrder: Object.fromEntries(
      Object.entries(draftGroups).map(([gk, rows]) => [gk, rows.map((r) => r.key)]),
    ),
    widths,
    visible: { ...draftVisible },
  })
  emit('update:modelValue', false)
}
</script>

<style scoped>
.hint {
  margin: 0 0 12px;
  font-size: 13px;
  color: #64748b;
}
.sec {
  margin: 14px 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
}
.row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 0;
  border-bottom: 1px solid #f1f5f9;
}
.vis {
  margin-right: 0;
}
.vis-placeholder {
  width: 14px;
}
.name {
  flex: 1;
  min-width: 0;
  font-size: 13px;
}
.tag {
  font-size: 11px;
  color: #64748b;
  border: 1px solid #e2e8f0;
  border-radius: 4px;
  padding: 0 6px;
}
.w-input {
  width: 110px;
}
.w-placeholder {
  width: 110px;
  text-align: center;
  color: #94a3b8;
}
</style>
