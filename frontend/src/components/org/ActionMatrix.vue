<template>
  <div class="am" :class="{ 'am--disabled': disabled }">
    <div v-if="!disabled && !hideTools" class="am-toolbar">
      <div class="am-toolbar-left">
        <el-input
          v-model="filterQ"
          clearable
          size="small"
          placeholder="筛界面…"
          class="am-filter"
        />
        <div class="am-stats">
          <span class="am-stat"><b>{{ stats.accessible }}</b> 可进</span>
          <span class="am-stat am-stat--muted"><b>{{ stats.viewOnly }}</b> 只读</span>
          <span class="am-stat am-stat--full"><b>{{ stats.full }}</b> 全权</span>
          <span class="am-stat am-stat--off"><b>{{ stats.total - stats.accessible }}</b> 不可见</span>
        </div>
      </div>
      <div class="am-toolbar-right">
        <el-button size="small" type="primary" plain :disabled="disabled" @click="checkAll">全部全权</el-button>
        <el-button size="small" plain :disabled="disabled" @click="viewAll">全部只读</el-button>
        <el-button size="small" plain :disabled="disabled" @click="clearAll">全部清空</el-button>
      </div>
    </div>

    <p v-if="!hideTools" class="am-legend">
      <span class="am-legend-item"><i class="am-dot am-dot--view" />查看=进菜单</span>
      <span class="am-legend-item"><i class="am-dot am-dot--write" />新增/修改/删除=写</span>
      <span class="am-legend-item"><i class="am-dot am-dot--audit" />审核/反审核=审</span>
      <span class="am-legend-item"><i class="am-dot am-dot--export" />导出</span>
      <span class="am-legend-item"><i class="am-dot am-dot--ops" />操作列=列表右侧按钮列</span>
      <span class="am-legend-note">勾选「操作列」才显示列表右侧操作；只勾查看则整列隐藏</span>
    </p>

    <div class="am-body">
      <nav v-if="filteredGroups.length > 1" class="am-nav">
        <button
          v-for="g in filteredGroups"
          :key="g.group"
          type="button"
          class="am-nav-item"
          :class="{ 'is-active': activeGroup === g.group }"
          @click="scrollToGroup(g.group)"
        >
          <span class="am-nav-name">{{ g.group }}</span>
          <span class="am-nav-count">{{ groupAccessCount(g) }}/{{ g.pages.length }}</span>
        </button>
      </nav>

      <div ref="wrapRef" class="am-wrap">
        <div v-if="!filteredGroups.length" class="am-empty">无匹配界面</div>
        <section
          v-for="g in filteredGroups"
          :id="groupDomId(g.group)"
          :key="g.group"
          class="am-group"
        >
          <header class="am-group-head">
            <strong>{{ g.group }}</strong>
            <span class="am-group-meta">{{ groupAccessCount(g) }}/{{ g.pages.length }} 页可进</span>
            <div v-if="!disabled" class="am-group-acts">
              <button type="button" class="am-mini" @click="setGroup(g, 'full')">本组全权</button>
              <button type="button" class="am-mini" @click="setGroup(g, 'view')">本组只读</button>
              <button type="button" class="am-mini am-mini--danger" @click="setGroup(g, 'clear')">清空</button>
            </div>
          </header>

          <table class="am-table">
            <thead>
              <tr>
                <th class="am-page">界面</th>
                <th
                  v-for="a in MRS_ACTIONS"
                  :key="a.key"
                  class="am-th"
                  :class="`am-th--${a.key}`"
                >
                  {{ a.title }}
                </th>
                <th v-if="!disabled" class="am-th-ops">快捷</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="p in g.pages"
                :key="p.key"
                class="am-row"
                :class="rowClass(p.key)"
              >
                <td class="am-page">
                  <div class="am-page-main">
                    <span class="am-page-title">{{ p.title }}</span>
                    <span class="am-level" :class="`am-level--${levelOf(p.key)}`">{{ levelLabel(p.key) }}</span>
                  </div>
                  <div v-if="hintText(p.key)" class="am-page-hint" :title="hintText(p.key)">
                    {{ hintText(p.key) }}
                  </div>
                </td>
                <td
                  v-for="a in MRS_ACTIONS"
                  :key="a.key"
                  class="am-cell"
                  :class="`am-cell--${a.key}`"
                >
                  <el-checkbox
                    :model-value="has(p.key, a.key)"
                    :disabled="disabled"
                    @change="(v: boolean | string | number) => toggle(p.key, a.key, !!v)"
                  />
                </td>
                <td v-if="!disabled" class="am-ops">
                  <button type="button" class="am-mini" title="本页全权" @click="setPage(p.key, allKeys)">全</button>
                  <button type="button" class="am-mini" title="本页只读" @click="setPage(p.key, ['view'])">读</button>
                  <button type="button" class="am-mini am-mini--danger" title="清空本页" @click="setPage(p.key, [])">清</button>
                </td>
              </tr>
            </tbody>
          </table>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { collectMenuPageOptions } from '@/menu'
import { MRS_ACTIONS } from '@/perms'
import { fetchPageActionRegistry, type PageActionRegistry } from '@/api/org'

const model = defineModel<Record<string, string[]>>({ default: () => ({}) })
const props = defineProps<{
  disabled?: boolean
  hideTools?: boolean
  /** 只读预览时只显示已授权界面，未勾选的不体现 */
  onlyGranted?: boolean
}>()

const registry = ref<PageActionRegistry | null>(null)
const filterQ = ref('')
const wrapRef = ref<HTMLElement | null>(null)
const activeGroup = ref('')
const allKeys = MRS_ACTIONS.map((a) => a.key)

type PageOpt = { key: string; title: string }
type GroupOpt = { group: string; pages: PageOpt[] }

const pageGroups = computed((): GroupOpt[] => {
  const map = new Map<string, PageOpt[]>()
  for (const p of collectMenuPageOptions()) {
    const arr = map.get(p.group) || []
    arr.push({ key: p.key, title: p.title })
    map.set(p.group, arr)
  }
  return [...map.entries()].map(([group, pages]) => ({ group, pages }))
})

const filteredGroups = computed((): GroupOpt[] => {
  const q = filterQ.value.trim().toLowerCase()
  const onlyGranted = !!props.onlyGranted || (!!props.disabled && !!props.hideTools)
  return pageGroups.value
    .map((g) => ({
      group: g.group,
      pages: g.pages.filter((p) => {
        if (onlyGranted && !(model.value[p.key] || []).includes('view')) return false
        if (!q) return true
        return (
          p.title.toLowerCase().includes(q) ||
          p.key.toLowerCase().includes(q) ||
          g.group.toLowerCase().includes(q)
        )
      }),
    }))
    .filter((g) => g.pages.length)
})

const stats = computed(() => {
  const pages = collectMenuPageOptions()
  let accessible = 0
  let viewOnly = 0
  let full = 0
  for (const p of pages) {
    const acts = model.value[p.key] || []
    if (!acts.includes('view')) continue
    accessible += 1
    if (acts.length === 1) viewOnly += 1
    if (allKeys.every((k) => acts.includes(k))) full += 1
  }
  return { total: pages.length, accessible, viewOnly, full }
})

function hintText(page: string) {
  const hints = registry.value?.pages?.[page]?.hints || []
  return hints.join('；')
}

function has(page: string, action: string) {
  return (model.value[page] || []).includes(action)
}

function levelOf(page: string): 'off' | 'view' | 'partial' | 'full' {
  const acts = model.value[page] || []
  if (!acts.includes('view')) return 'off'
  if (allKeys.every((k) => acts.includes(k))) return 'full'
  if (acts.length === 1) return 'view'
  return 'partial'
}

function levelLabel(page: string) {
  const lv = levelOf(page)
  if (lv === 'off') return '不可见'
  if (lv === 'view') return '只读'
  if (lv === 'full') return '全权'
  return '部分'
}

function rowClass(page: string) {
  return `am-row--${levelOf(page)}`
}

function groupAccessCount(g: GroupOpt) {
  return g.pages.filter((p) => (model.value[p.key] || []).includes('view')).length
}

function groupDomId(group: string) {
  return `am-g-${encodeURIComponent(group)}`
}

async function scrollToGroup(group: string) {
  activeGroup.value = group
  await nextTick()
  const el = document.getElementById(groupDomId(group))
  el?.scrollIntoView({ behavior: 'smooth', block: 'start' })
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

function setGroup(g: GroupOpt, mode: 'full' | 'view' | 'clear') {
  const next = { ...model.value }
  for (const p of g.pages) {
    if (mode === 'clear') delete next[p.key]
    else if (mode === 'view') next[p.key] = ['view']
    else next[p.key] = [...allKeys]
  }
  model.value = next
}

function checkAll() {
  const next: Record<string, string[]> = {}
  for (const p of collectMenuPageOptions()) next[p.key] = [...allKeys]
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

onMounted(async () => {
  if (pageGroups.value[0]) activeGroup.value = pageGroups.value[0].group
  try {
    registry.value = await fetchPageActionRegistry()
  } catch {
    registry.value = null
  }
})
</script>

<style scoped>
.am {
  --am-ink: #1e293b;
  --am-muted: #64748b;
  --am-line: #dbe3ef;
  --am-soft: #f4f7fb;
  --am-accent: var(--erp-primary, #2f80ed);
  --am-view: #0f766e;
  --am-write: #1d4ed8;
  --am-audit: #b45309;
  --am-export: #5b21b6;
  --am-danger: #b91c1c;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}

.am-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--am-line);
  border-radius: 10px;
  background:
    linear-gradient(135deg, rgba(47, 128, 237, 0.08), transparent 42%),
    linear-gradient(180deg, #fff, var(--am-soft));
}

.am-toolbar-left,
.am-toolbar-right {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.am-filter {
  width: 180px;
}

.am-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.am-stat {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  background: #e8f1ff;
  color: #1e40af;
  font-size: 12px;
}

.am-stat b {
  font-variant-numeric: tabular-nums;
}

.am-stat--muted {
  background: #ecfdf5;
  color: #0f766e;
}

.am-stat--full {
  background: #eff6ff;
  color: #1d4ed8;
}

.am-stat--off {
  background: #f1f5f9;
  color: #64748b;
}

.am-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 14px;
  margin: 0;
  color: var(--am-muted);
  font-size: 12px;
  line-height: 1.4;
}

.am-legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.am-legend-note {
  color: #94a3b8;
}

.am-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}

.am-dot--view { background: var(--am-view); }
.am-dot--write { background: var(--am-write); }
.am-dot--audit { background: var(--am-audit); }
.am-dot--export { background: var(--am-export); }
.am-dot--ops { background: #0e7490; }

.am-body {
  display: grid;
  grid-template-columns: 132px minmax(0, 1fr);
  gap: 10px;
  min-height: 420px;
}

.am-nav {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 520px;
  overflow: auto;
  padding: 6px;
  border: 1px solid var(--am-line);
  border-radius: 10px;
  background: #fff;
}

.am-nav-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  width: 100%;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--am-ink);
  padding: 8px 8px;
  cursor: pointer;
  text-align: left;
  font-size: 12px;
}

.am-nav-item:hover {
  background: var(--am-soft);
}

.am-nav-item.is-active {
  background: rgba(47, 128, 237, 0.12);
  color: var(--am-accent);
  font-weight: 600;
}

.am-nav-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.am-nav-count {
  flex: none;
  color: var(--am-muted);
  font-variant-numeric: tabular-nums;
  font-size: 11px;
}

.am-nav-item.is-active .am-nav-count {
  color: var(--am-accent);
}

.am-wrap {
  max-height: 520px;
  overflow: auto;
  border: 1px solid var(--am-line);
  border-radius: 10px;
  background: #fff;
  scroll-behavior: smooth;
}

.am-empty {
  padding: 48px 16px;
  text-align: center;
  color: var(--am-muted);
}

.am-group + .am-group {
  border-top: 1px solid var(--am-line);
}

.am-group-head {
  position: sticky;
  top: 0;
  z-index: 3;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  background: linear-gradient(180deg, #eef4fc, #f8fafc);
  border-bottom: 1px solid var(--am-line);
}

.am-group-head strong {
  font-size: 13px;
  color: var(--am-ink);
}

.am-group-meta {
  color: var(--am-muted);
  font-size: 12px;
}

.am-group-acts {
  margin-left: auto;
  display: flex;
  gap: 4px;
}

.am-mini {
  border: 1px solid var(--am-line);
  background: #fff;
  color: #334155;
  border-radius: 6px;
  padding: 2px 7px;
  font-size: 11px;
  cursor: pointer;
  line-height: 1.5;
}

.am-mini:hover {
  border-color: var(--am-accent);
  color: var(--am-accent);
}

.am-mini--danger:hover {
  border-color: var(--am-danger);
  color: var(--am-danger);
}

.am-table {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 12px;
}

.am-table thead th {
  position: sticky;
  top: 41px;
  z-index: 2;
  background: #fff;
  border-bottom: 1px solid var(--am-line);
  padding: 8px 6px;
  text-align: center;
  font-weight: 600;
  color: #475569;
  white-space: nowrap;
}

.am-page {
  text-align: left !important;
  min-width: 200px;
  max-width: 300px;
  padding: 8px 12px !important;
}

.am-th--view { color: var(--am-view); }
.am-th--add,
.am-th--edit,
.am-th--delete { color: var(--am-write); }
.am-th--audit,
.am-th--unaudit { color: var(--am-audit); }
.am-th--export { color: var(--am-export); }
.am-th--ops { color: #0e7490; }
.am-th--delete { color: var(--am-danger); }

.am-th-ops {
  width: 88px;
}

.am-row td {
  border-bottom: 1px solid #eef2f7;
  padding: 7px 6px;
  text-align: center;
  vertical-align: middle;
}

.am-row:hover td {
  background: #f8fbff;
}

.am-row--off td {
  background: #fafbfc;
}

.am-row--view td {
  background: rgba(15, 118, 110, 0.04);
}

.am-row--partial td {
  background: rgba(29, 78, 216, 0.04);
}

.am-row--full td {
  background: rgba(47, 128, 237, 0.07);
}

.am-page-main {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.am-page-title {
  font-weight: 600;
  color: var(--am-ink);
}

.am-level {
  font-size: 10px;
  line-height: 1;
  padding: 3px 6px;
  border-radius: 999px;
  border: 1px solid transparent;
}

.am-level--off {
  color: #94a3b8;
  background: #f1f5f9;
}

.am-level--view {
  color: #0f766e;
  background: #ecfdf5;
}

.am-level--partial {
  color: #1d4ed8;
  background: #eff6ff;
}

.am-level--full {
  color: #1e40af;
  background: #dbeafe;
  border-color: #bfdbfe;
}

.am-page-hint {
  margin-top: 4px;
  color: #64748b;
  font-size: 11px;
  line-height: 1.4;
  white-space: normal;
  padding: 4px 6px;
  border-radius: 6px;
  background: rgba(148, 163, 184, 0.12);
}

.am-cell :deep(.el-checkbox) {
  margin: 0;
  height: 18px;
}

.am-cell--view :deep(.el-checkbox__input.is-checked .el-checkbox__inner) {
  background-color: var(--am-view);
  border-color: var(--am-view);
}

.am-cell--delete :deep(.el-checkbox__input.is-checked .el-checkbox__inner) {
  background-color: var(--am-danger);
  border-color: var(--am-danger);
}

.am-cell--audit :deep(.el-checkbox__input.is-checked .el-checkbox__inner),
.am-cell--unaudit :deep(.el-checkbox__input.is-checked .el-checkbox__inner) {
  background-color: var(--am-audit);
  border-color: var(--am-audit);
}

.am-cell--export :deep(.el-checkbox__input.is-checked .el-checkbox__inner) {
  background-color: var(--am-export);
  border-color: var(--am-export);
}

.am-ops {
  white-space: nowrap;
}

.am-ops .am-mini {
  margin: 0 1px;
}

@media (max-width: 900px) {
  .am-body {
    grid-template-columns: 1fr;
  }
  .am-nav {
    flex-direction: row;
    max-height: none;
    overflow-x: auto;
  }
  .am-nav-item {
    flex: none;
  }
}
</style>
