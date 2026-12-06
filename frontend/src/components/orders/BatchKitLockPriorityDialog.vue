<template>
  <el-dialog
    :model-value="modelValue"
    title="设定机型占库顺序 · 批量锁料"
    width="640px"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <p class="prio-tip">
      排在上面的机型先占共用料（跨销售单也按此全局顺序逐行锁）。用 ↑↓ 调整后确认。已锁行不可再锁，仅展示。
    </p>
    <div v-if="locking" class="prio-progress muted">
      锁料进度 {{ progress.done }}/{{ progress.total }}（成功 {{ progress.ok }} · 跳过 {{ progress.skip }} · 失败
      {{ progress.fail }}）
    </div>
    <div v-if="!rows.length" class="prio-empty">无成品行</div>
    <div v-else class="prio-list">
      <div
        v-for="(row, idx) in rows"
        :key="row.line_id"
        class="prio-row"
        :class="{ 'is-locked': row.locked }"
      >
        <span class="prio-idx">{{ idx + 1 }}</span>
        <div class="prio-main">
          <div class="prio-code">
            {{ row.material_code || '—' }}
            <el-tag v-if="row.locked" size="small" type="info" effect="plain">已锁</el-tag>
            <el-tag v-else-if="row.shortage_count > 0" size="small" type="danger" effect="plain">
              缺 {{ row.shortage_count }}
            </el-tag>
          </div>
          <div class="prio-name">
            {{ row.so_no || `SO#${row.so_id}` }} · {{ row.material_name || '' }}
            <template v-if="row.due_date"> · 交期 {{ row.due_date }}</template>
          </div>
        </div>
        <span class="prio-qty">×{{ row.qty }}</span>
        <div class="prio-btns">
          <el-button size="small" :disabled="locking || idx === 0" @click="move(idx, -1)">↑</el-button>
          <el-button
            size="small"
            :disabled="locking || idx >= rows.length - 1"
            @click="move(idx, 1)"
          >
            ↓
          </el-button>
        </div>
      </div>
    </div>
    <template #footer>
      <el-button :disabled="locking" @click="emit('update:modelValue', false)">取消</el-button>
      <el-button
        type="warning"
        :loading="locking"
        :disabled="!unlockableCount"
        @click="confirmLock"
      >
        按此顺序批量锁料（{{ unlockableCount }}）
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { McKittingResult } from '@/api/planning'
import {
  buildBatchPriorityRows,
  lockBatchByPriority,
  type BatchKitPriorityRow,
  type BatchLockProgress,
} from '@/utils/batchKitLock'

const props = defineProps<{
  modelValue: boolean
  result: McKittingResult | null
}>()

const emit = defineEmits<{
  'update:modelValue': [boolean]
  done: [BatchLockProgress]
}>()

const rows = ref<BatchKitPriorityRow[]>([])
const locking = ref(false)
const progress = ref<BatchLockProgress>({
  total: 0,
  done: 0,
  ok: 0,
  skip: 0,
  fail: 0,
  errors: [],
})

const unlockableCount = computed(() => rows.value.filter((r) => !r.locked).length)

watch(
  () => [props.modelValue, props.result] as const,
  ([open]) => {
    if (!open) return
    rows.value = buildBatchPriorityRows(props.result)
    progress.value = { total: 0, done: 0, ok: 0, skip: 0, fail: 0, errors: [] }
  },
)

function move(idx: number, delta: number) {
  const next = idx + delta
  const list = rows.value
  if (next < 0 || next >= list.length) return
  const copy = [...list]
  const [row] = copy.splice(idx, 1)
  copy.splice(next, 0, row)
  rows.value = copy
}

async function confirmLock() {
  const kit = props.result
  if (!kit) {
    ElMessage.warning('没有运算结果')
    return
  }
  const unlockable = rows.value.filter((r) => !r.locked)
  if (!unlockable.length) {
    ElMessage.warning('没有可锁的机型行')
    return
  }
  const shortN = unlockable.reduce((n, r) => n + (r.shortage_count > 0 ? 1 : 0), 0)
  try {
    await ElMessageBox.confirm(
      shortN > 0
        ? `将按顺序锁 ${unlockable.length} 个机型（其中 ${shortN} 个运算时有缺料，仍会部分占库）。跨单共用料按列表先后分配。确认？`
        : `确认按当前顺序批量锁 ${unlockable.length} 个机型？只占库、不扣仓库账；跨单共用料按列表先后分配。`,
      '批量锁料',
      { type: 'warning', confirmButtonText: '锁料', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  locking.value = true
  try {
    const order = rows.value.map((r) => r.line_id)
    const res = await lockBatchByPriority(kit, order, (p) => {
      progress.value = p
    })
    if (res.ok && !res.fail) {
      ElMessage.success(`批量锁料完成：成功 ${res.ok}，跳过 ${res.skip}`)
    } else if (res.ok) {
      ElMessage.warning(
        `部分完成：成功 ${res.ok}，跳过 ${res.skip}，失败 ${res.fail}` +
          (res.errors[0] ? `；${res.errors[0]}` : ''),
      )
    } else {
      ElMessage.error(res.errors[0] || '批量锁料失败')
    }
    emit('done', res)
    if (res.ok) emit('update:modelValue', false)
  } finally {
    locking.value = false
  }
}
</script>

<style scoped>
.prio-tip {
  margin: 0 0 10px;
  font-size: 13px;
  color: var(--erp-text-muted, #64748b);
  line-height: 1.45;
}
.prio-progress {
  margin-bottom: 8px;
  font-size: 12px;
}
.prio-empty {
  padding: 24px;
  text-align: center;
  color: var(--erp-text-muted, #64748b);
}
.prio-list {
  max-height: 52vh;
  overflow: auto;
  border: 1px solid var(--erp-border, #e5e7eb);
  border-radius: 6px;
}
.prio-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--erp-border, #e5e7eb);
}
.prio-row:last-child {
  border-bottom: none;
}
.prio-row.is-locked {
  opacity: 0.55;
  background: #f8fafc;
}
.prio-idx {
  width: 22px;
  text-align: center;
  font-weight: 650;
  color: #64748b;
  flex-shrink: 0;
}
.prio-main {
  flex: 1;
  min-width: 0;
}
.prio-code {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  font-size: 13px;
}
.prio-name {
  font-size: 12px;
  color: var(--erp-text-muted, #64748b);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.prio-qty {
  flex-shrink: 0;
  font-size: 13px;
  color: #334155;
}
.prio-btns {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
}
.muted {
  color: var(--erp-text-muted, #64748b);
}
</style>
