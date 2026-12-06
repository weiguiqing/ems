<template>
  <div class="erp-content kgw-list-page">
    <div class="kgw-list-card">
      <!-- 操作条：对齐库管王「新增/修改/删除/刷新…」 -->
      <div class="kgw-action-bar">
        <div class="kgw-actions-left">
          <slot name="actions">
            <el-button v-if="showAdd" type="primary" size="small" @click="$emit('add')">{{ addLabel }}</el-button>
            <el-button v-if="showEdit" size="small" :disabled="!hasSelection" @click="$emit('edit')">修改</el-button>
            <el-button v-if="showRemove" size="small" :disabled="!hasSelection" @click="$emit('remove')">删除</el-button>
            <el-button size="small" :loading="loading" @click="$emit('refresh')">刷新</el-button>
          </slot>
        </div>
        <div class="kgw-actions-right">
          <slot name="extra-actions" />
        </div>
      </div>

      <!-- 筛选条 -->
      <div v-if="$slots.filters || showSearch" class="kgw-filter-bar">
        <slot name="filters">
          <el-input
            v-if="showSearch"
            :model-value="keyword"
            clearable
            size="small"
            :placeholder="searchPlaceholder"
            style="width: 220px"
            @update:model-value="$emit('update:keyword', $event)"
            @keyup.enter="$emit('search')"
            @clear="$emit('clear')"
          />
          <el-button size="small" type="primary" plain @click="$emit('search')">查询</el-button>
        </slot>
      </div>

      <!-- 表格区 -->
      <div class="kgw-table-wrap">
        <slot />
      </div>

      <!-- 底栏 -->
      <div class="kgw-footer-bar">
        <span class="kgw-footer-info">
          <slot name="footer">共 {{ total }} 条</slot>
        </span>
        <slot name="pager" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
withDefaults(
  defineProps<{
    loading?: boolean
    total?: number
    keyword?: string
    searchPlaceholder?: string
    showSearch?: boolean
    showAdd?: boolean
    addLabel?: string
    showEdit?: boolean
    showRemove?: boolean
    hasSelection?: boolean
  }>(),
  {
    loading: false,
    total: 0,
    keyword: '',
    searchPlaceholder: '关键字',
    showSearch: true,
    showAdd: false,
    addLabel: '新增',
    showEdit: false,
    showRemove: false,
    hasSelection: false,
  },
)

defineEmits<{
  add: []
  edit: []
  remove: []
  refresh: []
  search: []
  clear: []
  'update:keyword': [string]
}>()
</script>

<style scoped>
.kgw-list-page {
  padding: 8px 10px 10px !important;
  height: 100%;
  max-height: var(--ems-content-h);
  overflow: hidden;
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
}
.kgw-list-card {
  background: #fff;
  border: 1px solid var(--erp-border);
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.kgw-action-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border-bottom: 1px solid #eef0f3;
  background: #f7f9fc;
}
.kgw-actions-left,
.kgw-actions-right {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.kgw-filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  padding: 8px 10px;
  border-bottom: 1px solid #eef0f3;
}
/* 日期区间默认会吃满剩余宽度，筛选条里强制收窄 */
.kgw-filter-bar :deep(.el-date-editor--daterange),
.kgw-filter-bar :deep(.el-date-editor.el-range-editor) {
  width: 220px !important;
  max-width: 220px !important;
  flex: 0 0 220px !important;
  --el-date-editor-daterange-width: 220px;
}
.kgw-table-wrap {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  padding: 0;
  display: flex;
  flex-direction: column;
}
.kgw-table-wrap :deep(.el-table) {
  width: 100%;
  flex: 1;
  --el-table-header-bg-color: #f5f7fa;
}
.kgw-table-wrap :deep(.el-table th.el-table__cell) {
  font-weight: 600;
  color: #475569;
  font-size: 12px;
}
.kgw-table-wrap :deep(.el-table td.el-table__cell) {
  font-size: 12px;
}
.kgw-footer-info {
  flex: 1;
}
.kgw-footer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 6px 10px;
  border-top: 1px solid #eef0f3;
  background: #fafbfc;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.kgw-subpanel-title {
  padding: 8px 10px 4px;
  font-size: 12px;
  font-weight: 600;
  color: #64748b;
  background: #fafbfc;
  border-top: 1px solid #eef0f3;
}
</style>
