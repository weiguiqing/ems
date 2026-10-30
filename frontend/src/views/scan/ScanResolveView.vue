<template>
  <div class="erp-content scan-page">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2>扫码认码 / 追溯</h2>
          <p>扫物料批次码、工单码或 PCBA SN，查看类型与全链路轨迹</p>
        </div>
      </div>
      <div class="erp-page-body">
        <BarcodeScanInput :loading="loading" @scan="onScan" />
        <el-alert v-if="err" type="error" :title="err" show-icon :closable="false" style="margin-top: 12px" />
        <template v-if="resolve">
          <el-descriptions title="识别结果" :column="1" border size="small" style="margin-top: 16px">
            <el-descriptions-item label="条码">{{ resolve.barcode }}</el-descriptions-item>
            <el-descriptions-item label="类型">
              <el-tag size="small">{{ typeLabel(resolve.barcode_type) }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item v-if="resolve.message" label="说明">{{ resolve.message }}</el-descriptions-item>
          </el-descriptions>
          <pre v-if="resolve.lot || resolve.wo || resolve.sn" class="json-box">{{ detailText }}</pre>
        </template>
        <template v-if="trace">
          <h3 style="margin: 16px 0 8px; font-size: 14px">追溯时间线</h3>
          <el-timeline v-if="trace.timeline?.length">
            <el-timeline-item v-for="(t, i) in trace.timeline" :key="i" :timestamp="t.at">
              {{ t.title }}
              <span v-if="t.wo_no" class="muted"> · {{ t.wo_no }}</span>
              <span v-if="t.station_code" class="muted"> · {{ t.station_code }}</span>
            </el-timeline-item>
          </el-timeline>
          <el-empty v-else description="暂无追溯记录（MVP 桩）" :image-size="64" />
        </template>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import BarcodeScanInput from '@/components/scan/BarcodeScanInput.vue'
import { scanResolve, scanTrace, type ScanResolve, type ScanTrace } from '@/api/scan'

const loading = ref(false)
const err = ref('')
const resolve = ref<ScanResolve | null>(null)
const trace = ref<ScanTrace | null>(null)

const detailText = computed(() =>
  JSON.stringify(
    { lot: resolve.value?.lot, wo: resolve.value?.wo, sn: resolve.value?.sn },
    null,
    2,
  ),
)

function typeLabel(t: string) {
  if (t === 'lot') return '物料批次'
  if (t === 'wo') return '工单'
  if (t === 'sn') return 'PCBA SN'
  return '未知'
}

async function onScan(code: string) {
  loading.value = true
  err.value = ''
  resolve.value = null
  trace.value = null
  try {
    resolve.value = await scanResolve(code)
    try {
      trace.value = await scanTrace(code)
    } catch {
      /* trace 可选 */
    }
    ElMessage.success(`已识别：${typeLabel(resolve.value.barcode_type)}`)
  } catch (e) {
    err.value = e instanceof Error ? e.message : '识别失败'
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
.json-box {
  margin-top: 12px;
  padding: 10px;
  background: #f8fafc;
  border: 1px solid var(--erp-border);
  font-size: 12px;
  overflow: auto;
  max-height: 240px;
}
.muted {
  color: #94a3b8;
  font-size: 12px;
}
</style>
