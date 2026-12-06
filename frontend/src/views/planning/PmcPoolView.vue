<template>
  <div class="erp-content erp-content--flush pool-page">
    <div class="pool-card">
      <div class="pool-toolbar">
        <div class="pool-title">
          <h2>待排池</h2>
          <span class="pool-sub">齐套 · 锁料 · 挂线（SMT/DIP，纯插件只挂 DIP）→ 生产指挥台日排下达</span>
        </div>
      </div>
      <PmcPoolPanel page-mode :show-title="false" />
    </div>
  </div>
</template>

<script setup lang="ts">
import PmcPoolPanel from '@/components/planning/PmcPoolPanel.vue'
</script>

<style scoped>
.pool-page {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: #f3f5f8;
  overflow: hidden;
}
.pool-card {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #fff;
  border: none;
  border-radius: 0;
  overflow: hidden;
}
.pool-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 14px;
  border-bottom: 1px solid var(--erp-border, #e5e7eb);
  background: #fafbfc;
  flex-shrink: 0;
}
.pool-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}
.pool-title h2 {
  margin: 0;
  font-size: 17px;
  font-weight: 650;
  white-space: nowrap;
}
.pool-sub {
  color: var(--erp-text-muted, #64748b);
  font-size: 12px;
  white-space: nowrap;
}
</style>
