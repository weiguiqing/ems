<template>
  <el-drawer :model-value="modelValue" :title="title" size="560px" @update:model-value="emit('update:modelValue', $event)">
    <div v-loading="loading">
      <div v-if="fusion" class="fusion-body">
        <div v-if="fusion.mo" class="block">
          <div class="label">订单</div>
          <p class="line">
            {{ fusion.mo.source_so_no || '—' }}
            <span v-if="fusion.mo.material_code" class="muted"> · {{ fusion.mo.material_code }}</span>
            <span v-if="fusion.mo.material_name" class="muted"> {{ fusion.mo.material_name }}</span>
          </p>
          <p class="line muted">加工单 {{ fusion.mo.mo_no }} · 数量 {{ fusion.mo.qty }}</p>
        </div>
        <div class="block">
          <div class="label">链路</div>
          <div class="tags">
            <el-tag
              v-for="(c, i) in fusion.chain"
              :key="i"
              :type="c.state === 'current' ? 'warning' : c.state === 'done' ? 'success' : 'info'"
              effect="plain"
              class="clickable"
              @click="go(c.path)"
            >
              {{ c.step }} · {{ c.text }}
            </el-tag>
          </div>
        </div>
        <div class="block">
          <div class="label">料</div>
          <p class="line">
            已领 {{ fusion.material.issued_sets }} / {{ fusion.material.qty }} 套
            <el-tag v-if="fusion.material.lock" size="small" type="success" class="gap">
              {{ fusion.material.lock.status_label }} {{ fusion.material.lock.lock_no }}
            </el-tag>
            <el-tag v-else size="small" type="info" class="gap">未锁料</el-tag>
          </p>
          <p v-if="fusion.material.lock_covers_stock" class="muted">齐套已扣库，领料只记套数，不二次扣库存</p>
        </div>
        <div class="block">
          <div class="label">板 · 工序</div>
          <div class="tags">
            <el-button
              v-for="s in fusion.board.steps"
              :key="s.label"
              size="small"
              :type="s.state === 'current' ? 'warning' : s.state === 'done' ? 'success' : 'default'"
              :plain="s.state !== 'current'"
              @click="go(s.path || '')"
            >
              {{ s.label }}{{ s.state === 'current' ? ' · 当前' : '' }}
            </el-button>
          </div>
          <p class="line">卡在：{{ fusion.board.stuck_label || '—' }} · 入库 {{ fusion.board.fg_qty }}</p>
        </div>
        <div class="actions">
          <el-button type="primary" @click="go(withSo('/planning/mc-workbench'))">去齐套锁料</el-button>
          <el-button @click="go(moOrdersPath)">加工单/领料</el-button>
          <el-button @click="go(withSo('/orders'))">订单进度·过站</el-button>
          <el-button @click="go(withSo(fusion.board.path || '/production/fg-receipt'))">去处理卡点</el-button>
          <el-button @click="go(withSo(shipPath('issues')))">去出库</el-button>
          <el-button @click="go(withSo(shipPath('deliveries')))">去发货</el-button>
          <el-button
            v-if="fusion.mo?.source_so_no || fusion.mo?.source_so_id"
            @click="
              go(
                withSo(
                  `/finance/so-recon?so_no=${encodeURIComponent(fusion.mo.source_so_no || '')}`,
                ),
              )
            "
          >
            去对账
          </el-button>
        </div>
      </div>
      <el-empty v-else-if="!loading" description="暂无链路数据" />
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { fetchMoFusion, type MoFusion } from '@/api/production'

const props = defineProps<{
  modelValue: boolean
  moId: number
  title?: string
}>()
const emit = defineEmits<{ 'update:modelValue': [boolean] }>()

const router = useRouter()
const loading = ref(false)
const fusion = ref<MoFusion | null>(null)
const title = computed(() => props.title || '全链路')

const moOrdersPath = computed(() => {
  const mo = fusion.value?.mo
  if (!mo) return '/production/orders'
  const parts: string[] = []
  if (mo.id) parts.push(`mo_id=${mo.id}`)
  // 领料：只带 mo_id+pick，禁止带 q（避免制令单搜索框被改写后连刷）
  parts.push('pick=1')
  if (mo.source_so_id) parts.push(`so_id=${mo.source_so_id}`)
  return parts.length ? `/production/orders?${parts.join('&')}` : '/production/orders'
})

function withSo(path: string) {
  if (!path) return path
  const soId = fusion.value?.mo?.source_so_id
  if (!soId || path.includes('so_id=')) return path
  return path + (path.includes('?') ? '&' : '?') + `so_id=${soId}`
}

function shipPath(kind: 'issues' | 'deliveries') {
  const board = fusion.value?.board
  const boardPath = board?.path || ''
  const stuck = String(board?.stuck_label || '')
  const wantPack =
    kind === 'issues' &&
    (stuck.includes('待打包') || stuck.includes('打包') || boardPath.includes('pack='))
  if (kind === 'issues' && boardPath.includes('/shipping/issues')) {
    if (wantPack && !boardPath.includes('pack=')) {
      return boardPath + (boardPath.includes('?') ? '&' : '?') + 'pack=1'
    }
    return boardPath
  }
  if (kind === 'deliveries' && boardPath.includes('/shipping/deliveries')) return boardPath
  const q = fusion.value?.mo?.source_so_no || fusion.value?.mo?.mo_no || ''
  const base = kind === 'issues' ? '/shipping/issues' : '/shipping/deliveries'
  const parts = [
    q ? `q=${encodeURIComponent(q)}` : '',
    wantPack ? 'pack=1' : '',
  ].filter(Boolean)
  return parts.length ? `${base}?${parts.join('&')}` : base
}

async function load() {
  if (!props.moId) {
    fusion.value = null
    return
  }
  loading.value = true
  fusion.value = null
  try {
    fusion.value = await fetchMoFusion(props.moId)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载链路失败')
  } finally {
    loading.value = false
  }
}

function go(path: string) {
  if (!path) return
  emit('update:modelValue', false)
  // 链路标签/卡点路径也可能缺 so_id，统一补
  void router.push(withSo(path))
}

watch(
  () => [props.modelValue, props.moId] as const,
  ([open]) => {
    if (open) void load()
  },
)
</script>

<style scoped>
.fusion-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.block .label {
  font-size: 13px;
  color: var(--erp-text-muted);
  margin-bottom: 6px;
}
.tags {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.clickable {
  cursor: pointer;
}
.line {
  margin: 0 0 6px;
  font-size: 13px;
}
.muted {
  margin: 0;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.gap {
  margin-left: 8px;
}
.actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
</style>
