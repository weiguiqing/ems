<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue'
import { Filter } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { TABLE_INJECTION_KEY } from 'element-plus/es/components/table/src/tokens'
import {
  EMS_TABLE_LAYOUT_FREEZE,
  EMS_TABLE_SERVER_FILTER,
  type EmsTableLayoutFreezeApi,
  type EmsTableServerFilterFn,
} from '@/components/table/emsTableKeys'

const props = defineProps<{
  prop: string
  column: any
}>()

const table = inject(TABLE_INJECTION_KEY, null) as any
const serverFilter = inject<EmsTableServerFilterFn | null>(EMS_TABLE_SERVER_FILTER, null)
const layoutFreeze = inject<EmsTableLayoutFreezeApi | null>(EMS_TABLE_LAYOUT_FREEZE, null)
const open = ref(false)
const keyword = ref('')

const columnLabel = computed(() => String(props.column?.label || '').trim())

const freezeKey = computed(() => {
  if (!layoutFreeze) return null
  return layoutFreeze.resolveKey(props.prop, columnLabel.value)
})

const canFreeze = computed(() => !!freezeKey.value)

const freezeActive = computed(() => {
  const k = freezeKey.value
  if (!k || !layoutFreeze) return false
  return layoutFreeze.isFrozenBoundary(k)
})

const hasAnyFrozen = computed(() => !!layoutFreeze?.hasFrozen())

const active = computed(() => {
  const vals = props.column?.filteredValue
  return Array.isArray(vals) && vals.length > 0 && String(vals[0] || '').length > 0
})

watch(open, (v) => {
  if (v) {
    const vals = props.column?.filteredValue
    keyword.value = Array.isArray(vals) && vals[0] != null ? String(vals[0]) : ''
  }
})

function cellText(row: any): string {
  const prop = props.prop
  if (!prop) return ''
  const v = prop.split('.').reduce((acc: any, key: string) => (acc == null ? acc : acc[key]), row)
  if (v == null) return ''
  return String(v)
}

function markColumnFilter(text: string, method?: (value: string, row: any) => boolean) {
  const column = props.column
  const store = table?.store
  if (!column || !store) return
  column.filterMethod =
    method ||
    ((value: string, row: any) => {
      if (!value) return true
      return cellText(row).toLowerCase().includes(String(value).toLowerCase())
    })
  store.commit('filterChange', {
    column,
    values: text ? [text] : [],
  })
}

function applyFilter(kw: string) {
  const text = (kw || '').trim()
  if (typeof serverFilter === 'function') {
    const handled = serverFilter({ prop: props.prop, keyword: text })
    if (handled !== false) {
      // 服务端已重查：本地放行全部当前页，仅保留表头高亮
      markColumnFilter(text, () => true)
      return
    }
  }
  markColumnFilter(text)
}

function applySort(order: 'ascending' | 'descending' | null) {
  const column = props.column
  const store = table?.store
  if (!column || !store) return
  if (order) {
    if (typeof table.sort === 'function') {
      table.sort(props.prop, order)
      return
    }
    store.updateSort?.(column, props.prop, order)
    column.order = order
    store.commit('changeSortCondition', {})
  } else {
    store.commit('changeSortCondition', { silent: true })
    if (typeof table.clearSort === 'function') table.clearSort()
    else {
      store.updateSort?.(null, null, null)
      store.commit('changeSortCondition', {})
    }
  }
}

function onConfirm() {
  applyFilter(keyword.value)
  open.value = false
}

function onClear() {
  keyword.value = ''
  applyFilter('')
  applySort(null)
  open.value = false
}

function onFreeze() {
  if (!layoutFreeze) return
  const key = freezeKey.value
  if (!key) {
    ElMessage.info('本列不支持冻结（请选左侧主列）')
    return
  }
  if (layoutFreeze.freezeUpTo(key)) {
    ElMessage.success('已冻结到本列')
    open.value = false
  } else {
    ElMessage.warning('无法冻结到本列')
  }
}

function onUnfreeze() {
  if (!layoutFreeze) return
  layoutFreeze.unfreezeAll()
  ElMessage.success('已取消冻结')
  open.value = false
}
</script>

<template>
  <el-popover
    v-model:visible="open"
    placement="bottom-end"
    :width="220"
    trigger="click"
    popper-class="ems-th-popper"
  >
    <template #reference>
      <button
        type="button"
        class="ems-th-filter-btn"
        :class="{ active }"
        title="筛选 / 排序 / 冻结"
        @click.stop
      >
        <el-icon :size="12"><Filter /></el-icon>
      </button>
    </template>
    <div class="ems-th-panel" @click.stop>
      <el-input
        v-model="keyword"
        size="small"
        clearable
        placeholder="包含… 回车确认"
        @keyup.enter="onConfirm"
      />
      <div class="ems-th-actions">
        <el-button size="small" @click="applySort('ascending')">升序</el-button>
        <el-button size="small" @click="applySort('descending')">降序</el-button>
      </div>
      <div class="ems-th-actions">
        <el-button size="small" type="primary" @click="onConfirm">筛选</el-button>
        <el-button size="small" @click="onClear">清除</el-button>
      </div>
      <div v-if="layoutFreeze" class="ems-th-actions">
        <el-button
          size="small"
          :type="freezeActive ? 'success' : 'default'"
          :disabled="!canFreeze"
          @click="onFreeze"
        >
          冻结
        </el-button>
        <el-button size="small" :disabled="!hasAnyFrozen" @click="onUnfreeze">取消冻结</el-button>
      </div>
    </div>
  </el-popover>
</template>
