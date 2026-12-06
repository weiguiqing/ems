<template>
  <div class="erp-content scan-page">
    <div class="erp-page-card scan-shell">
      <div class="erp-page-body scan-body">
        <RepairDeskPanel :segment="segment" :purchase-no="purchaseNo" :initial-barcode="initialBarcode" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import RepairDeskPanel from '@/components/production/RepairDeskPanel.vue'

const props = defineProps<{
  /** smt | dip | test | assy */
  segment: string
}>()

const route = useRoute()
const segment = computed(() => props.segment || String(route.meta.repairSegment || route.params.segment || ''))
const purchaseNo = computed(() => String(route.query.q || route.query.purchase_no || '').trim())
const initialBarcode = computed(() => String(route.query.barcode || '').trim())
</script>

<style scoped>
.scan-page {
  min-height: 100%;
}
.scan-shell {
  padding: 16px 18px 24px;
}
.scan-body {
  padding: 0;
}
</style>
