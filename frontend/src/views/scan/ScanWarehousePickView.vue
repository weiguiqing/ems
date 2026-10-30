<template>
  <div class="erp-content scan-page">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2>SMT / DIP / 组装扫码发出</h2>
          <p>
            发料计划审核后：扫工单 → 扫物料码记实发 → 确认调入对应线边仓。也可在「订单进度」点 SMT/DIP/组装 列直接发出。
          </p>
        </div>
      </div>
      <div class="erp-page-body">
        <ScanWarehousePickPanel
          :mount-group="initGroup"
          :wo-id="initWoId"
          :wo-barcode="initWo"
          :doc-id="initDocId"
          :auto-open="true"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import ScanWarehousePickPanel from '@/components/scan/ScanWarehousePickPanel.vue'

const route = useRoute()

const initGroup = computed(() => {
  const g = String(route.query.group || route.query.mount_group || '').toUpperCase()
  if (g === 'DIP' || g === 'ASSY' || g === 'SMT') return g
  return 'SMT'
})
const initDocId = computed(() => Number(route.query.doc_id || 0))
const initWoId = computed(() => Number(route.query.mo_id || route.query.wo_id || 0))
const initWo = computed(() => String(route.query.wo || route.query.wo_barcode || ''))
</script>

<style scoped>
.scan-page h2 {
  margin: 0;
  font-size: 18px;
}
.scan-page p {
  margin: 4px 0 0;
  color: var(--erp-text-muted);
  font-size: 13px;
}
</style>
