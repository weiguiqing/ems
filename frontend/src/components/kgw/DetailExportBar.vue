<template>
  <div class="detail-head">
    <div class="detail-title"><slot /></div>
    <el-button size="small" @click="emit('export')">导出Excel</el-button>
  </div>
</template>

<script setup lang="ts">
const emit = defineEmits<{ export: [] }>()
</script>

<style scoped>
.detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  background: #fafbfc;
  border-top: 1px solid #eef0f3;
}
.detail-title {
  padding: 8px 10px 4px;
  font-size: 12px;
  font-weight: 600;
  color: #64748b;
}
</style>
