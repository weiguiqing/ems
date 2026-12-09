<template>
  <div class="pda-out">
    <header class="top">
      <button type="button" class="link" @click="goHome">‹ 工位</button>
      <h1>扫箱出库</h1>
      <span class="who">{{ operator || '未登录' }}</span>
    </header>

    <section class="card focus">
      <label class="lbl">扫箱号二维码</label>
      <el-input
        ref="scanRef"
        v-model="scanCode"
        size="large"
        clearable
        placeholder="JL-… 或箱号二维码"
        :disabled="busy"
        @keyup.enter="onScan"
      />
      <el-button
        class="full"
        type="primary"
        size="large"
        :loading="busy"
        :disabled="!scanCode.trim()"
        @click="onScan"
      >
        确认入批
      </el-button>
      <p class="hint">首箱自动锁定订单并生成批次号；同订单继续扫箱号即可入同一批次。</p>
    </section>

    <section v-if="batch" class="card batch">
      <div class="row">
        <strong>{{ batch.shipment_no }}</strong>
        <el-tag size="small" :type="batch.approval_status === 'approved' ? 'success' : 'warning'">
          {{ batch.status_label || batch.approval_status }}
        </el-tag>
      </div>
      <p class="meta">
        订单 {{ batch.purchase_no || '—' }} · {{ batch.product_goods_no || '—' }}
      </p>
      <p class="meta">
        出库人 {{ batch.operator || operator || '—' }} · {{ batch.created_at || '—' }}
      </p>
      <p class="stats">
        箱 {{ batch.box_count || batch.boxes?.length || 0 }} · 片 {{ batch.qty || 0 }}
      </p>
      <el-button size="large" class="full" plain @click="clearBatch">结束本批 / 换单</el-button>
    </section>

    <section v-if="batch?.boxes?.length" class="card">
      <h3>本批箱号</h3>
      <ul class="boxes">
        <li v-for="b in batch.boxes" :key="b.box_id">
          <strong>{{ b.box_no }}</strong>
          <span>{{ b.qty }} 片</span>
        </li>
      </ul>
    </section>

    <p v-if="lastMsg" class="ok">{{ lastMsg }}</p>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { scanOutboundBox, type OutboundBatchBox, type ShipmentRecordRow } from '@/api/packing'
import { useAuthStore } from '@/stores/auth'

type Batch = ShipmentRecordRow & {
  boxes?: OutboundBatchBox[]
  box_nos?: string[]
  barcode_total?: number
}

const router = useRouter()
const auth = useAuthStore()
const operator = computed(() => auth.user?.username || '')
const scanRef = ref<{ focus?: () => void } | null>(null)
const scanCode = ref('')
const busy = ref(false)
const batch = ref<Batch | null>(null)
const lastMsg = ref('')

function focusScan() {
  void nextTick(() => scanRef.value?.focus?.())
}

function goHome() {
  void router.push({ name: 'pda-home' })
}

function clearBatch() {
  batch.value = null
  lastMsg.value = '已结束本批，扫下一箱将新建批次'
  focusScan()
}

async function onScan() {
  const code = scanCode.value.trim()
  if (!code || busy.value) return
  busy.value = true
  try {
    const res = await scanOutboundBox(code, batch.value?.id)
    batch.value = res.batch
    lastMsg.value = res.message
    ElMessage.success(res.message)
    scanCode.value = ''
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '扫箱失败')
  } finally {
    busy.value = false
    focusScan()
  }
}

onMounted(() => {
  focusScan()
})
</script>

<style scoped>
.pda-out {
  max-width: 480px;
  margin: 0 auto;
  padding: 16px 14px 28px;
}
.top {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
}
.top h1 {
  flex: 1;
  margin: 0;
  font-size: 20px;
}
.link {
  border: 0;
  background: transparent;
  color: #2563eb;
  font-size: 16px;
  padding: 0;
}
.who {
  font-size: 12px;
  color: #64748b;
}
.card {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 14px;
  margin-bottom: 12px;
}
.focus {
  background: #eff6ff;
  border-color: #bfdbfe;
}
.lbl {
  display: block;
  font-size: 13px;
  color: #334155;
  margin-bottom: 8px;
}
.full {
  width: 100%;
  margin-top: 10px;
}
.hint {
  margin: 10px 0 0;
  font-size: 12px;
  color: #64748b;
  line-height: 1.45;
}
.batch .row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.meta,
.stats {
  margin: 6px 0 0;
  font-size: 13px;
  color: #475569;
}
.stats {
  font-weight: 600;
  color: #0f172a;
}
h3 {
  margin: 0 0 8px;
  font-size: 14px;
}
.boxes {
  list-style: none;
  margin: 0;
  padding: 0;
}
.boxes li {
  display: flex;
  justify-content: space-between;
  padding: 8px 0;
  border-bottom: 1px solid #f1f5f9;
  font-size: 14px;
}
.ok {
  color: #166534;
  font-size: 13px;
  line-height: 1.4;
}
</style>
