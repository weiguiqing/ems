<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-body" style="padding: 24px; color: var(--erp-text-muted)">
        现场过站请从「订单进度」进入对应工序。正在跳转…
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

function hasOrderCtx(q: Record<string, unknown>) {
  const st = String(q.station || '').trim()
  if (!st) return false
  if (/^repair/i.test(st) || st === 'W40' || st === 'W41') return true
  return !!(
    String(q.so_id || '').trim() ||
    String(q.q || '').trim() ||
    String(q.purchase_no || '').trim()
  )
}

onMounted(() => {
  const q: Record<string, string> = {}
  const sid = String(route.query.so_id || '').trim()
  const kw = String(route.query.q || route.query.purchase_no || '').trim()
  const station = String(route.query.station || '').trim()
  const model = String(route.query.model || route.query.model_code || '').trim()
  const lineKey = String(route.query.line_key || '').trim()
  const qty = String(route.query.qty || route.query.batch_pur_qty || '').trim()
  if (sid) q.so_id = sid
  if (kw) {
    q.q = kw
    q.purchase_no = kw
  }
  if (station) q.station = station
  if (model) q.model = model
  if (lineKey) q.line_key = lineKey
  if (qty) {
    q.qty = qty
    q.batch_pur_qty = qty
  }
  if (!hasOrderCtx(q)) {
    tabs.closeTab(route.fullPath || '/production/stations')
    tabs.closeTab('/production/floor')
    void router.replace('/orders')
    return
  }
  const qs = new URLSearchParams(q).toString()
  const path = `/production/stations?${qs}`
  tabs.openTab(path, station || '工序扫码')
  void router.replace({ path: '/production/stations', query: q })
})
</script>
