<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-body" style="padding: 24px; color: var(--erp-text-muted)">
        现场过站已并入「订单进度」：请展开订单左侧箭头进入本单工位扫码。正在跳转…
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useTabsStore } from '@/stores/tabs'

const route = useRoute()
const router = useRouter()
const tabs = useTabsStore()

onMounted(() => {
  const q: Record<string, string> = {}
  const sid = String(route.query.so_id || '').trim()
  const kw = String(route.query.q || '').trim()
  if (sid) q.so_id = sid
  if (kw) q.q = kw
  const path = Object.keys(q).length ? `/orders?${new URLSearchParams(q)}` : '/orders'
  tabs.openTab(path, '订单进度')
  void router.replace({ path: '/orders', query: q })
})
</script>
