<template>
  <div class="erp-content">
    <div class="erp-page-card" style="padding: 24px">
      <h2 style="margin: 0 0 8px; font-size: 18px">{{ title }}</h2>
      <p style="margin: 0; color: #64748b; line-height: 1.6">
        {{ hint }}
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const title = computed(() => String(route.meta.title || '品质'))
const hint = computed(
  () => String(route.meta.placeholderHint || '该页将随月报同步类型扩展后开放'),
)
</script>
