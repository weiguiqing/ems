<template>
  <span
    ref="rootEl"
    class="selectable-doc-link"
    :title="hint"
    @pointerdown="onPointerDown"
    @click="onClick"
  >{{ display }}</span>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'

const props = withDefaults(
  defineProps<{
    text?: string | null
    empty?: string
    hint?: string
  }>(),
  {
    text: '',
    empty: '—',
    hint: '单击打开 · 拖选可复制',
  },
)

const emit = defineEmits<{ activate: [] }>()

const rootEl = ref<HTMLElement | null>(null)
const down = { x: 0, y: 0 }

const display = computed(() => {
  const t = String(props.text ?? '').trim()
  return t || props.empty
})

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

function onClick(e: MouseEvent) {
  if (e.detail > 1) return
  if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return
  if (selectionInside()) return
  emit('activate')
}
</script>

<style scoped>
.selectable-doc-link {
  color: var(--el-color-primary);
  cursor: text;
  user-select: text !important;
  -webkit-user-select: text !important;
  font-weight: 500;
  white-space: nowrap;
}
.selectable-doc-link:hover {
  text-decoration: underline;
  cursor: pointer;
}
</style>
