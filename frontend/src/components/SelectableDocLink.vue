<template>
  <span class="selectable-doc-wrap" @click.stop>
    <span
      ref="rootEl"
      class="selectable-doc-link"
      :title="hint"
      @pointerdown="onPointerDown"
      @click="onClick"
      @dblclick.prevent="onDblClick"
    >{{ display }}</span>
    <button
      v-if="canCopy"
      type="button"
      class="selectable-doc-copy"
      title="复制"
      @click.stop.prevent="copyText"
    >
      复制
    </button>
  </span>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'

const props = withDefaults(
  defineProps<{
    text?: string | null
    empty?: string
    hint?: string
    /** 是否显示「复制」按钮，默认开 */
    showCopy?: boolean
  }>(),
  {
    text: '',
    empty: '—',
    hint: '单击打开 · 双击复制 · 拖选可复制',
    showCopy: true,
  },
)

const emit = defineEmits<{ activate: [] }>()

const rootEl = ref<HTMLElement | null>(null)
const down = { x: 0, y: 0 }

const display = computed(() => {
  const t = String(props.text ?? '').trim()
  return t || props.empty
})

const canCopy = computed(() => props.showCopy && !!String(props.text ?? '').trim())

function onPointerDown(e: PointerEvent) {
  down.x = e.clientX
  down.y = e.clientY
}

function selectionInside(): boolean {
  const sel = window.getSelection()
  if (!sel || sel.isCollapsed || !sel.toString().trim()) return false
  const el = rootEl.value
  if (!el) return false
  const a = sel.anchorNode
  const f = sel.focusNode
  return !!(a && el.contains(a)) || !!(f && el.contains(f))
}

async function copyText() {
  const t = String(props.text ?? '').trim()
  if (!t) return
  try {
    await navigator.clipboard.writeText(t)
    ElMessage.success(`已复制 ${t}`)
  } catch {
    try {
      const ta = document.createElement('textarea')
      ta.value = t
      ta.style.position = 'fixed'
      ta.style.left = '-9999px'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
      ElMessage.success(`已复制 ${t}`)
    } catch {
      ElMessage.error('复制失败，请手动选中后 Ctrl+C')
    }
  }
}

function onDblClick() {
  void copyText()
}

function onClick(e: MouseEvent) {
  if (e.detail > 1) return
  if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return
  if (selectionInside()) return
  emit('activate')
}
</script>

<style scoped>
.selectable-doc-wrap {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 100%;
  min-width: 0;
  vertical-align: middle;
}
.selectable-doc-link {
  color: var(--el-color-primary);
  cursor: text;
  user-select: text !important;
  -webkit-user-select: text !important;
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
.selectable-doc-link:hover {
  text-decoration: underline;
  cursor: pointer;
}
.selectable-doc-copy {
  flex: 0 0 auto;
  border: 0;
  padding: 0 2px;
  margin: 0;
  background: transparent;
  color: var(--erp-text-muted, #94a3b8);
  font-size: 11px;
  line-height: 1.2;
  cursor: pointer;
  user-select: none;
}
.selectable-doc-copy:hover {
  color: var(--el-color-primary);
}
</style>
