<template>
  <div class="erp-content scan-page">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2>扫码入库</h2>
          <p>先建批次码（到货），再扫批次码过账入库</p>
        </div>
      </div>
      <div class="erp-page-body">
        <el-tabs v-model="tab">
          <el-tab-pane label="① 生成批次码" name="create">
            <el-form label-width="96px" size="small" style="max-width: 480px">
              <el-form-item label="料号" required>
                <el-input v-model="createForm.material_code" placeholder="物料编码" />
              </el-form-item>
              <el-form-item label="数量" required>
                <el-input-number v-model="createForm.qty" :min="0.001" :step="1" />
              </el-form-item>
              <el-button type="primary" :loading="loading" @click="onCreateLot">生成并打印预览</el-button>
            </el-form>
            <el-alert
              v-if="lastLot"
              type="success"
              :closable="false"
              style="margin-top: 12px"
              :title="`批次码 ${lastLot.lot_barcode} · 数量 ${lastLot.qty_remain}`"
            />
          </el-tab-pane>
          <el-tab-pane label="② 扫码过账" name="post">
            <BarcodeScanInput placeholder="扫物料批次码 LOT:..." :loading="loading" @scan="onInboundScan" />
            <el-form label-width="80px" size="small" style="margin-top: 12px; max-width: 360px">
              <el-form-item label="入库仓">
                <el-input v-model="whCode" placeholder="RAW" />
              </el-form-item>
              <el-form-item label="数量">
                <el-input-number v-model="inQty" :min="0.001" />
              </el-form-item>
            </el-form>
            <p v-if="pendingBarcode" class="pending">待过账：{{ pendingBarcode }} × {{ inQty }}</p>
            <el-button type="primary" :disabled="!pendingBarcode" :loading="loading" @click="onPost">确认入库</el-button>
          </el-tab-pane>
        </el-tabs>
        <el-alert v-if="msg" :type="msgType" :title="msg" show-icon :closable="false" style="margin-top: 12px" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import BarcodeScanInput from '@/components/scan/BarcodeScanInput.vue'
import { scanCreateLot, scanInbound } from '@/api/scan'

const tab = ref('create')
const loading = ref(false)
const msg = ref('')
const msgType = ref<'success' | 'error' | 'info'>('info')
const createForm = reactive({ material_code: '', qty: 1 })
const lastLot = ref<{ lot_barcode: string; qty_remain: number } | null>(null)
const whCode = ref('RAW')
const inQty = ref(1)
const pendingBarcode = ref('')

async function onCreateLot() {
  if (!createForm.material_code.trim()) {
    ElMessage.warning('请填料号')
    return
  }
  loading.value = true
  msg.value = ''
  try {
    const res = await scanCreateLot({
      material_code: createForm.material_code.trim(),
      qty: Number(createForm.qty) || 0,
    })
    lastLot.value = res
    pendingBarcode.value = res.lot_barcode
    inQty.value = Number(res.qty_remain) || 1
    msgType.value = 'success'
    msg.value = `已生成 ${res.lot_barcode}`
    tab.value = 'post'
  } catch (e) {
    msgType.value = 'error'
    msg.value = e instanceof Error ? e.message : '生成失败'
  } finally {
    loading.value = false
  }
}

function onInboundScan(code: string) {
  pendingBarcode.value = code
  ElMessage.success(`已扫到 ${code}`)
}

async function onPost() {
  if (!pendingBarcode.value) return
  loading.value = true
  try {
    const res = await scanInbound({
      wh_code: whCode.value || 'RAW',
      lines: [{ lot_barcode: pendingBarcode.value, qty: Number(inQty.value) || 0 }],
    })
    msgType.value = 'success'
    msg.value = res.message || `入库成功 ${res.inbound_no || ''}`
    pendingBarcode.value = ''
  } catch (e) {
    msgType.value = 'error'
    msg.value = e instanceof Error ? e.message : '入库失败'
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
.pending {
  margin: 8px 0;
  font-weight: 600;
}
</style>
