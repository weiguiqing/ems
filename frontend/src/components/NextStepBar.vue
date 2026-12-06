<template>
  <div v-if="bar" class="next-step-bar" :class="`is-${bar.type || 'success'}`">
    <div class="next-step-bar__body">
      <span class="next-step-bar__tag">下一步</span>
      <span class="next-step-bar__msg">{{ bar.message }}</span>
    </div>
    <div class="next-step-bar__actions">
      <el-button type="primary" size="small" @click="onPrimary">{{ bar.primary.label }}</el-button>
      <el-button v-if="bar.secondary" size="small" @click="onSecondary">{{ bar.secondary.label }}</el-button>
      <el-button size="small" text @click="onDismiss">稍后</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { useNextStepBar } from '@/composables/useNextStepBar'
import type { NextStepTarget } from '@/utils/nextStep'

const router = useRouter()
const { bar, clear } = useNextStepBar()

async function go(t: NextStepTarget) {
  try {
    if (t.run) await t.run()
    else if (t.path) {
      const loc =
        t.query && Object.keys(t.query).length ? { path: t.path, query: t.query } : t.path
      await router.push(loc)
    }
  } finally {
    clear()
  }
}

async function onPrimary() {
  if (!bar.value) return
  await go(bar.value.primary)
}

async function onSecondary() {
  if (!bar.value?.secondary) return
  await go(bar.value.secondary)
}

function onDismiss() {
  clear()
}
</script>

<style scoped>
.next-step-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  padding: 8px 14px;
  border-bottom: 1px solid var(--erp-border, #e5e7eb);
  background: #ecf5ff;
  flex-shrink: 0;
  z-index: 20;
}
.next-step-bar.is-warning {
  background: #fdf6ec;
}
.next-step-bar.is-info {
  background: #f4f4f5;
}
.next-step-bar.is-success {
  background: #f0f9eb;
}
.next-step-bar__body {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
  flex: 1;
}
.next-step-bar__tag {
  font-size: 12px;
  font-weight: 700;
  color: #409eff;
  flex-shrink: 0;
}
.is-warning .next-step-bar__tag {
  color: #e6a23c;
}
.is-success .next-step-bar__tag {
  color: #67c23a;
}
.next-step-bar__msg {
  font-size: 13px;
  color: #303133;
  line-height: 1.4;
}
.next-step-bar__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  flex-shrink: 0;
}
</style>
