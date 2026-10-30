<template>
  <div class="erp-content scan-page">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2>领料 / 退料扫码</h2>
          <p>先扫工单码，再扫批次码确认数量</p>
        </div>
      </div>
      <div class="erp-page-body">
        <el-radio-group v-model="mode" size="small" style="margin-bottom: 12px">
          <el-radio-button value="issue">领料</el-radio-button>
          <el-radio-button value="return">退料</el-radio-button>
        </el-radio-group>
        <h3 class="sub">工单码</h3>
        <BarcodeScanInput placeholder="扫工单码 WO:..." @scan="(c) => (woBarcode = c)" />
        <p v-if="woBarcode" class="pending">工单：{{ woBarcode }}</p>
        <h3 class="sub">批次码</h3>
        <BarcodeScanInput placeholder="扫批次码 LOT:..." @scan="(c) => (lotBarcode = c)" />
        <p v-if="lotBarcode" class="pending">批次：{{ lotBarcode }}</p>
        <el-form inline size="small" style="margin-top: 12px">
          <el-form-item label="数量">
            <el-input-number v-model="qty" :min="0.001" />
          </el-form-item>
          <el-form-item v-if="mode === 'return'" label="原因">
            <el-input v-model="reason" placeholder="退料原因" />
          </el-form-item>
          <el-button type="primary" :loading="loading" :disabled="!woBarcode || !lotBarcode" @click="onSubmit">
            确认{{ mode === 'issue' ? '领料' : '退料' }}
          </el-button>
        </el-form>
        <el-alert v-if="msg" :type="msgType" :title="msg" show-icon :closable="false" style="margin-top: 12px" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import BarcodeScanInput from '@/components/scan/BarcodeScanInput.vue'
import { scanIssue, scanReturn } from '@/api/scan'

const mode = ref<'issue' | 'return'>('issue')
const woBarcode = ref('')
const lotBarcode = ref('')
const qty = ref(1)
const reason = ref('')
const loading = ref(false)
const msg = ref('')
const msgType = ref<'success' | 'error'>('success')

async function onSubmit() {
  loading.value = true
  msg.value = ''
  try {
    const res =
      mode.value === 'issue'
        ? await scanIssue({ wo_barcode: woBarcode.value, lot_barcode: lotBarcode.value, qty: qty.value })
        : await scanReturn({
            wo_barcode: woBarcode.value,
            lot_barcode: lotBarcode.value,
            qty: qty.value,
            reason: reason.value,
          })
    msgType.value = 'success'
    msg.value = res.message || '成功'
    lotBarcode.value = ''
  } catch (e) {
    msgType.value = 'error'
    msg.value = e instanceof Error ? e.message : '失败'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.scan-page h2 {
  margin: 0;
  font-size: 18px;
}
.scan-page p {
  margin: 4px 0 0;
  color: var(--erp-text-muted);
  font-size: 13px;
}
.sub {
  margin: 14px 0 8px;
  font-size: 14px;
}
.pending {
  margin: 8px 0;
  font-weight: 600;
}
</style>
