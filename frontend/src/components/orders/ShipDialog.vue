<template>
  <el-dialog
    v-model="visible"
    :title="isBatch ? `提交发货申请（${lines.length} 单）` : '提交发货申请'"
    width="560px"
    destroy-on-close
    @open="onOpen"
    @closed="onClosed"
  >
    <p class="ship-tip">
      点「提交」生成待审发货单；打印只预览，不算提交。审核通过后才扣账出货。
    </p>
    <p v-if="!isBatch" style="margin: 0 0 12px; color: var(--erp-text-muted)">{{ orderBrief }}</p>
    <el-table
      v-if="isBatch"
      :data="lines"
      size="small"
      border
      max-height="240"
      style="margin-bottom: 12px"
    >
      <el-table-column type="index" label="序号" width="52" :index="1" />
      <el-table-column prop="purchase_no" label="订单号" min-width="120" show-overflow-tooltip />
      <el-table-column prop="model_code" label="机型" min-width="100" show-overflow-tooltip />
      <el-table-column label="可发" width="72" align="right">
        <template #default="{ row }">{{ row.pending_qty }}</template>
      </el-table-column>
    </el-table>
    <el-form label-width="88px">
      <el-form-item v-if="!isBatch" label="可发库存">
        <el-input :model-value="String(pendingQty)" disabled />
      </el-form-item>
      <el-form-item v-else label="合计可发">
        <el-input :model-value="String(batchPendingTotal)" disabled />
      </el-form-item>
      <el-form-item label="出库日期">
        <el-date-picker v-model="shipDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item v-if="!isBatch" label="箱数">
        <el-input-number
          v-model="boxCount"
          :min="0"
          :controls="true"
          style="width: 100%"
          placeholder="可不填，按已封箱自动"
        />
        <div class="ship-hint">可不填：已封箱按箱号发，不必再为箱号输入数量</div>
      </el-form-item>
      <el-form-item label="物流信息">
        <el-input v-model="logistics" placeholder="快递单号等" />
      </el-form-item>
      <el-form-item label="操作员">
        <el-input v-model="operator" />
      </el-form-item>
      <el-form-item label="备注">
        <el-input v-model="remark" type="textarea" :rows="2" />
      </el-form-item>
      <el-form-item v-if="lastSlipNo" label="申请单号">
        <span class="ship-ok">{{ lastSlipNo }}（待审核）</span>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">{{ lastPrintId ? '关闭' : '取消' }}</el-button>
      <el-button :disabled="!lastPrintId" @click="onPrint">打印预览</el-button>
      <el-button
        v-if="!lastPrintId"
        type="primary"
        :loading="submitting"
        @click="onSubmit"
      >
        提交
      </el-button>
      <el-button v-else type="success" plain @click="goApprove">去审核</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { confirmMultiShipment, confirmShipment } from '@/api/packing'

const OPERATOR_KEY = 'ems_scan_operator'

export type ShipLineBrief = {
  line_key: string
  purchase_no?: string
  model_code?: string
  pending_qty: number
  customer_id?: string
  customer_name?: string
}

const props = defineProps<{
  modelValue: boolean
  lineKey?: string
  pendingQty?: number
  /** 批量发货：同客户多行 */
  lines?: ShipLineBrief[]
  /** PMC 发货计划下推出货时传入 */
  shipPlanId?: number
}>()

const emit = defineEmits<{
  'update:modelValue': [boolean]
  shipped: []
  closed: []
  'go-approve': []
}>()

const visible = ref(props.modelValue)
const pendingQty = ref(0)
const orderBrief = ref('')
const shipDate = ref(new Date().toISOString().slice(0, 10))
const boxCount = ref<number | undefined>(undefined)
const logistics = ref('')
const operator = ref(localStorage.getItem(OPERATOR_KEY) || '')
const remark = ref('')
const submitting = ref(false)
const lastPrintId = ref(0)
const lastSlipId = ref(0)
const lastSlipNo = ref('')

const lines = computed(() => (props.lines || []).filter((x) => (x.pending_qty || 0) > 0 && x.line_key))
const isBatch = computed(() => lines.value.length >= 1)
const batchPendingTotal = computed(() => lines.value.reduce((s, x) => s + (Number(x.pending_qty) || 0), 0))

watch(
  () => props.modelValue,
  (v) => {
    visible.value = v
  },
)
watch(visible, (v) => emit('update:modelValue', v))

function onOpen() {
  const batch = (props.lines || []).filter((x) => (x.pending_qty || 0) > 0 && x.line_key)
  if (batch.length) {
    orderBrief.value = `已选 ${batch.length} 单`
    pendingQty.value = batch.reduce((s, x) => s + (Number(x.pending_qty) || 0), 0)
  } else {
    orderBrief.value = `订单行：${props.lineKey || ''}`
    pendingQty.value = props.pendingQty || 0
  }
  shipDate.value = new Date().toISOString().slice(0, 10)
  boxCount.value = undefined
  logistics.value = ''
  remark.value = ''
  operator.value = localStorage.getItem(OPERATOR_KEY) || ''
  lastPrintId.value = 0
  lastSlipId.value = 0
  lastSlipNo.value = ''
}

function onClosed() {
  emit('closed')
}

function onPrint() {
  if (lastSlipId.value > 0) {
    window.open(`/static/ship_print.html?slip_id=${lastSlipId.value}`, '_blank')
    return
  }
  if (lastPrintId.value > 0) {
    window.open(`/static/ship_print.html?id=${lastPrintId.value}`, '_blank')
    return
  }
  ElMessage.warning('请先提交发货申请，再打印预览')
}

function goApprove() {
  visible.value = false
  emit('go-approve')
}

async function onSubmit() {
  if (operator.value.trim()) localStorage.setItem(OPERATOR_KEY, operator.value.trim())
  submitting.value = true
  try {
    const batch = lines.value
    if (isBatch.value) {
      const custIds = [...new Set(batch.map((x) => (x.customer_id || '').trim()).filter(Boolean))]
      if (custIds.length !== 1) {
        throw new Error('批量发货须为同一客户，请按客户勾选')
      }
      const res = await confirmMultiShipment({
        customer_id: custIds[0],
        ship_date: shipDate.value,
        logistics: logistics.value.trim(),
        remark: remark.value.trim(),
        operator: operator.value.trim(),
        ship_plan_id: props.shipPlanId || undefined,
        lines: batch.map((x) => ({
          line_key: x.line_key,
          qty: Number(x.pending_qty) || 0,
        })),
      })
      lastSlipId.value = Number(res.slip_id || 0)
      lastSlipNo.value = String(res.slip_no || '')
      lastPrintId.value = Number(res.shipment_ids?.[0] || 0)
      ElMessage.success(
        `已提交发货申请 ${res.slip_no}（${res.line_count} 单 / ${res.total_qty} 片），待审核后才扣账出货`,
      )
    } else {
      const key = (props.lineKey || '').trim()
      if (!key) return
      const payload: Parameters<typeof confirmShipment>[0] = {
        line_key: key,
        ship_date: shipDate.value,
        logistics: logistics.value.trim(),
        remark: remark.value.trim(),
        operator: operator.value.trim(),
        ship_plan_id: props.shipPlanId || undefined,
      }
      if (boxCount.value != null && Number(boxCount.value) > 0) {
        payload.box_count = Number(boxCount.value)
      }
      const res = await confirmShipment(payload)
      lastPrintId.value = Number(res.id || 0)
      lastSlipId.value = 0
      lastSlipNo.value = String(res.shipment_no || '')
      ElMessage.success(
        `已提交发货申请 ${res.shipment_no}（${res.qty} 片），待审核后才扣账出货`,
      )
    }
    emit('shipped')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '提交失败')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.ship-tip {
  margin: 0 0 12px;
  padding: 8px 10px;
  font-size: 12px;
  line-height: 1.5;
  color: #606266;
  background: #f5f7fa;
  border-radius: 4px;
}
.ship-hint {
  margin-top: 4px;
  font-size: 12px;
  color: var(--erp-text-muted, #909399);
  line-height: 1.4;
}
.ship-ok {
  color: #e6a23c;
  font-weight: 600;
}
</style>
