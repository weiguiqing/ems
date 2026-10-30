<template>
  <div>
    <div v-if="!disabled && !hideTools" style="display: flex; gap: 8px; margin-bottom: 8px">
      <el-button size="small" :disabled="disabled" @click="checkAll">全部全权</el-button>
      <el-button size="small" :disabled="disabled" @click="viewAll">全部只可查看</el-button>
      <el-button size="small" :disabled="disabled" @click="clearAll">全部不可查看</el-button>
      <span style="color: var(--erp-text-muted); font-size: 12px; line-height: 24px">
        不勾查看 = 菜单没有；只勾查看 = 能进不能改
      </span>
    </div>
    <div class="am-wrap">
      <div v-for="g in pageGroups" :key="g.group" class="am-group">
        <div class="am-group-title">{{ g.group }}</div>
        <table class="am-table">
          <thead>
            <tr>
              <th class="am-page">界面</th>
              <th v-for="a in MRS_ACTIONS" :key="a.key">{{ a.title }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="p in g.pages" :key="p.key">
              <td class="am-page">{{ p.title }}</td>
              <td v-for="a in MRS_ACTIONS" :key="a.key" class="am-cell">
                <el-checkbox
                  :model-value="has(p.key, a.key)"
                  :disabled="disabled"
                  @change="(v: boolean | string | number) => toggle(p.key, a.key, !!v)"
                />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { collectMenuPageOptions } from '@/menu'
import { MRS_ACTIONS } from '@/perms'

const model = defineModel<Record<string, string[]>>({ default: () => ({}) })
defineProps<{ disabled?: boolean; hideTools?: boolean }>()

const pageGroups = computed(() => {
  const map = new Map<string, { key: string; title: string }[]>()
  for (const p of collectMenuPageOptions()) {
    const arr = map.get(p.group) || []
    arr.push({ key: p.key, title: p.title })
    map.set(p.group, arr)
  }
  return [...map.entries()].map(([group, pages]) => ({ group, pages }))
})

function has(page: string, action: string) {
  return (model.value[page] || []).includes(action)
}

function setPage(page: string, acts: string[]) {
  const next = { ...model.value }
  if (!acts.length) delete next[page]
  else next[page] = acts
  model.value = next
}

function toggle(page: string, action: string, on: boolean) {
  const cur = new Set(model.value[page] || [])
  if (on) {
    cur.add(action)
    cur.add('view')
  } else {
    cur.delete(action)
    if (action === 'view') cur.clear()
  }
  setPage(page, [...cur])
}

function checkAll() {
  const all = MRS_ACTIONS.map((a) => a.key)
  const next: Record<string, string[]> = {}
  for (const p of collectMenuPageOptions()) next[p.key] = [...all]
  model.value = next
}

function viewAll() {
  const next: Record<string, string[]> = {}
  for (const p of collectMenuPageOptions()) next[p.key] = ['view']
  model.value = next
}

function clearAll() {
  model.value = {}
}
</script>

<style scoped>
.am-wrap {
  max-height: 460px;
  overflow: auto;
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  padding: 8px 10px;
}
.am-group + .am-group {
  margin-top: 12px;
}
.am-group-title {
  font-weight: 600;
  margin-bottom: 6px;
}
.am-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.am-table th,
.am-table td {
  border-bottom: 1px solid var(--el-border-color-lighter);
  padding: 4px 6px;
  text-align: center;
}
.am-page {
  text-align: left !important;
  min-width: 140px;
}
.am-cell :deep(.el-checkbox) {
  margin: 0;
  height: 18px;
}
</style>
