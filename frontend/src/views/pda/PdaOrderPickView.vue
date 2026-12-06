<template>
  <div class="pda-pick">
    <header class="top">
      <button type="button" class="link" @click="goHome">‹ 工位</button>
      <h1>{{ stationLabel }} · 选订单</h1>
      <span class="dev">PDA</span>
    </header>

    <section class="card">
      <label class="lbl">订单号 / 料号 / 品名</label>
      <div class="row">
        <input
          ref="inputEl"
          v-model="keyword"
          class="inp"
          type="search"
          enterkeyhint="search"
          autocomplete="off"
          placeholder="输入后点搜索，或扫订单相关码"
          @keyup.enter="onSearch"
        />
        <button type="button" class="btn" :disabled="loading" @click="onSearch">
          {{ loading ? '…' : '搜索' }}
        </button>
      </div>
      <p class="hint">选出本单后进入 {{ stationLabel }} 扫码过站。</p>
    </section>

    <p v-if="error" class="err">{{ error }}</p>
    <p v-else-if="!loading && searched && !items.length" class="empty">没有匹配订单</p>

    <div class="list">
      <button
        v-for="it in items"
        :key="it.line_key"
        type="button"
        class="item"
        @click="onPick(it)"
      >
        <strong>{{ it.purchase_no }}</strong>
        <span class="meta">{{ it.product_goods_no || '—' }}</span>
        <span class="sub">
          {{ it.customer_name || '—' }}
          <template v-if="it.product_goods_name"> · {{ it.product_goods_name }}</template>
        </span>
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { searchPackingOrders, type PackingSearchOrder } from '@/api/packing'
import {
  PDA_STATION_LABELS,
  setPdaOrder,
  setPdaStation,
  type PdaOrderPick,
  type PdaStation,
} from './pdaSession'

const route = useRoute()
const router = useRouter()
const keyword = ref('')
const loading = ref(false)
const searched = ref(false)
const error = ref('')
const items = ref<PackingSearchOrder[]>([])
const inputEl = ref<HTMLInputElement | null>(null)

const station = computed<PdaStation>(() => {
  const raw = String(route.query.station || 'plugin').trim()
  if (raw in PDA_STATION_LABELS) return raw as PdaStation
  return 'plugin'
})

const stationLabel = computed(() => PDA_STATION_LABELS[station.value] || '插件')

function goHome() {
  void router.replace({ name: 'pda-home' })
}

async function onSearch() {
  error.value = ''
  loading.value = true
  searched.value = true
  try {
    items.value = await searchPackingOrders(keyword.value.trim(), 40)
  } catch (e) {
    items.value = []
    error.value = e instanceof Error ? e.message : '搜索失败'
  } finally {
    loading.value = false
    await nextTick()
    inputEl.value?.focus()
  }
}

function onPick(row: PackingSearchOrder) {
  const pick: PdaOrderPick = {
    line_key: row.line_key,
    purchase_no: row.purchase_no,
    product_goods_no: row.product_goods_no || undefined,
    product_name: row.product_goods_name || undefined,
    customer_name: row.customer_name || undefined,
    pending_ship_qty: Number(row.pending_ship_qty || 0) || undefined,
  }
  setPdaStation(station.value)
  setPdaOrder(pick)
  void router.replace({
    name: 'pda-scan',
    query: { locked: '1', station: station.value },
  })
}

onMounted(async () => {
  setPdaStation(station.value)
  await nextTick()
  inputEl.value?.focus()
  // 空关键字拉最近在制，方便现场直接点选
  await onSearch()
})
</script>

<style scoped>
.pda-pick {
  max-width: 480px;
  margin: 0 auto;
  padding: 12px 14px 28px;
  min-height: 100dvh;
  box-sizing: border-box;
}
.top {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.top h1 {
  flex: 1;
  margin: 0;
  font-size: 18px;
  text-align: center;
}
.link {
  border: 0;
  background: transparent;
  color: #1d4ed8;
  font-size: 15px;
  padding: 6px 4px;
  cursor: pointer;
}
.dev {
  font-size: 11px;
  color: #94a3b8;
  min-width: 28px;
  text-align: right;
}
.card {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 12px;
}
.lbl {
  display: block;
  font-size: 12px;
  color: #64748b;
  margin-bottom: 6px;
}
.row {
  display: flex;
  gap: 8px;
}
.inp {
  flex: 1;
  min-width: 0;
  height: 44px;
  border: 1px solid #cbd5e1;
  border-radius: 10px;
  padding: 0 12px;
  font-size: 16px;
}
.btn {
  border: 0;
  border-radius: 10px;
  background: #1d4ed8;
  color: #fff;
  padding: 0 14px;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}
.hint {
  margin: 8px 0 0;
  font-size: 12px;
  color: #64748b;
  line-height: 1.4;
}
.err {
  margin: 12px 0 0;
  color: #b91c1c;
  font-size: 13px;
}
.empty {
  margin: 16px 0 0;
  text-align: center;
  color: #94a3b8;
  font-size: 14px;
}
.list {
  margin-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.item {
  text-align: left;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: #fff;
  padding: 12px 14px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.item:active {
  background: #eff6ff;
  border-color: #93c5fd;
}
.item strong {
  font-size: 16px;
  color: #0f172a;
}
.meta {
  font-size: 14px;
  color: #1e40af;
  font-weight: 600;
}
.sub {
  font-size: 12px;
  color: #64748b;
  line-height: 1.35;
}
</style>
