<template>
  <div class="erp-content">
    <div class="erp-page-card" style="padding: 24px">
      <h2 style="margin: 0 0 8px; font-size: 18px">订单工作台</h2>
      <p style="margin: 0; color: #64748b; line-height: 1.6">正在转到全链路跟踪…</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()

onMounted(() => {
  const key = String(route.params.lineKey || '')
  const soId = Number(route.query.so_id || 0)
  if (key.startsWith('ems|')) {
    const mo = key.slice(4)
    const query: Record<string, string> = { q: mo }
    if (soId > 0) query.so_id = String(soId)
    void router.replace({ path: '/production/orders', query })
    return
  }
  const query: Record<string, string> = {}
  if (key) query.q = key
  if (soId > 0) query.so_id = String(soId)
  void router.replace(Object.keys(query).length ? { path: '/orders', query } : '/orders')
})
</script>
