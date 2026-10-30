<template>
  <div v-if="soId || soNo" class="flow-backlink">
    <span>所属销售订单：</span>
    <SelectableDocLink :text="soNo || (soId ? `#${soId}` : '')" @activate="go" />
    <el-button link type="primary" @click="go">打开订单流程</el-button>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import SelectableDocLink from '@/components/SelectableDocLink.vue'

const props = defineProps<{ soId?: number | null; soNo?: string }>()
const router = useRouter()

function go() {
  const q: Record<string, string> = { open: 'flow' }
  if (props.soId) q.so_id = String(props.soId)
  else if (props.soNo) q.q = props.soNo
  router.push({ path: '/orders', query: q })
}
</script>

<style scoped>
.flow-backlink {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
  padding: 8px 12px;
  background: #f1f5f9;
  border-radius: 6px;
  font-size: 13px;
  color: #334155;
}
</style>
