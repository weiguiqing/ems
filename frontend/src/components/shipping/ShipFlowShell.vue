<template>
  <div class="ship">
    <header class="ship-bar">
      <div class="ship-bar-left">
        <h2 class="ship-title">{{ title }}</h2>
        <p v-if="subtitle" class="ship-sub">{{ subtitle }}</p>
      </div>
      <div class="ship-bar-right">
        <slot name="toolbar" />
      </div>
    </header>

    <nav class="ship-flow" aria-label="出货流程">
      <template v-for="(s, i) in steps" :key="s.key">
        <span v-if="i > 0" class="ship-flow-sep">→</span>
        <button
          type="button"
          class="ship-flow-step"
          :class="{ on: s.key === step, done: stepIndex > i }"
          @click="onStep(s)"
        >
          {{ s.label }}
        </button>
      </template>
    </nav>

    <div v-if="stats.length" class="ship-strip">
      <span v-for="(it, idx) in stats" :key="idx" :class="{ hot: it.hot }">
        {{ it.label }} {{ it.value }}
      </span>
    </div>

    <FlowBacklink v-if="soId" :so-id="soId" />

    <div v-loading="loading" class="ship-body">
      <section v-if="$slots.ready" class="ship-ready">
        <div class="ship-sec-head">
          <span>{{ readyTitle }}</span>
          <span v-if="readyCount != null" class="muted">（{{ readyCount }}）</span>
        </div>
        <slot name="ready" />
      </section>

      <section class="ship-main">
        <div class="ship-sec-head">
          <span>{{ listTitle }}</span>
          <span v-if="listCount != null" class="muted">（{{ listCount }}）</span>
        </div>
        <div class="ship-table">
          <slot />
        </div>
      </section>
    </div>

    <slot name="extra" />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import FlowBacklink from '@/components/FlowBacklink.vue'

export type ShipFlowStep = {
  key: 'inbound' | 'issue' | 'pack' | 'delivery'
  label: string
  path?: string
}

export type ShipStat = { label: string; value: string | number; hot?: boolean }

const props = withDefaults(
  defineProps<{
    title: string
    subtitle?: string
    step: ShipFlowStep['key']
    loading?: boolean
    soId?: number
    readyTitle?: string
    readyCount?: number
    listTitle?: string
    listCount?: number
    stats?: ShipStat[]
  }>(),
  {
    subtitle: '',
    loading: false,
    readyTitle: '待办',
    listTitle: '单据',
    stats: () => [],
  },
)

const router = useRouter()

const steps: ShipFlowStep[] = [
  { key: 'inbound', label: '入库', path: '/production/fg-receipt' },
  { key: 'issue', label: '出库', path: '/shipping/issues' },
  { key: 'pack', label: '打包', path: '/warehouse/pack-boxes' },
  { key: 'delivery', label: '发货', path: '/shipping/deliveries' },
]

const stepIndex = computed(() => {
  const i = steps.findIndex((s) => s.key === props.step)
  return i < 0 ? 0 : i
})

function onStep(s: ShipFlowStep) {
  if (!s.path || s.key === props.step) return
  router.push(s.path)
}
</script>

<style scoped>
.ship {
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--erp-bg-page, #eef1f6);
  color: var(--erp-text, #1f2937);
  padding: 12px 16px 16px;
  box-sizing: border-box;
  min-height: 0;
}

.ship-bar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}

.ship-title {
  margin: 0;
  font-size: 18px;
  font-weight: 650;
}

.ship-sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--erp-text-muted, #6b7280);
}

.ship-bar-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.ship-flow {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 8px;
  font-size: 13px;
}

.ship-flow-sep {
  color: #c0c4cc;
}

.ship-flow-step {
  border: none;
  background: transparent;
  color: var(--erp-text-muted, #6b7280);
  padding: 2px 4px;
  cursor: pointer;
  font: inherit;
}

.ship-flow-step.on {
  color: var(--erp-text, #1f2937);
  font-weight: 700;
}

.ship-flow-step.done {
  color: #64748b;
}

.ship-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  padding: 8px 12px;
  margin-bottom: 10px;
  font-size: 13px;
  background: #fff;
  border: 1px solid var(--erp-border, #e3e6eb);
  border-radius: 4px;
  font-variant-numeric: tabular-nums;
}

.ship-strip .hot {
  color: #b42318;
  font-weight: 600;
}

.ship-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.ship-ready,
.ship-main {
  background: #fff;
  border: 1px solid var(--erp-border, #e3e6eb);
  border-radius: 4px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.ship-ready {
  flex: 0 0 auto;
  max-height: 260px;
}

.ship-main {
  flex: 1;
  min-height: 240px;
}

.ship-sec-head {
  padding: 8px 12px;
  border-bottom: 1px solid var(--erp-border, #e3e6eb);
  background: #f8fafc;
  font-size: 13px;
  font-weight: 650;
}

.ship-sec-head .muted {
  font-weight: 400;
  color: var(--erp-text-muted, #6b7280);
}

.ship-table {
  flex: 1;
  min-height: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
}

.ship-table > :deep(.el-table) {
  flex: 1;
}
</style>
