<template>
  <div class="ems-col-head" :class="{ dragging: dragActive }" :title="hint || undefined">
    <span
      class="ems-col-head-label"
      :draggable="draggable !== false"
      @dragstart.stop="emit('dragStart', colKey, $event)"
      @dragover.prevent
      @drop.prevent.stop="emit('drop', colKey)"
    >{{ label }}</span>
    <i
      v-if="resizable !== false"
      class="ems-col-resizer"
      title="拖动调整列宽"
      @mousedown.stop.prevent="emit('resizeStart', colKey, $event)"
    />
  </div>
</template>

<script setup lang="ts">
defineProps<{
  label: string
  colKey: string
  draggable?: boolean
  resizable?: boolean
  dragActive?: boolean
  hint?: string
}>()

const emit = defineEmits<{
  dragStart: [key: string, e: DragEvent]
  drop: [key: string]
  resizeStart: [key: string, e: MouseEvent]
}>()
</script>

<style scoped>
.ems-col-head {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
  width: 100%;
  min-height: 18px;
  user-select: none;
}
.ems-col-head-label {
  cursor: grab;
  white-space: nowrap;
}
.ems-col-head.dragging .ems-col-head-label,
.ems-col-head-label:active {
  cursor: grabbing;
}
.ems-col-resizer {
  position: absolute;
  top: 0;
  right: -6px;
  width: 8px;
  height: 100%;
  cursor: col-resize;
  z-index: 2;
}
.ems-col-resizer::after {
  content: '';
  position: absolute;
  top: 15%;
  bottom: 15%;
  left: 3px;
  width: 2px;
  border-radius: 1px;
  background: transparent;
}
.ems-col-head:hover .ems-col-resizer::after {
  background: #93c5fd;
}
</style>
