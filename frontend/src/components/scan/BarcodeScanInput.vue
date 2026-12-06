<template>
  <div class="scan-box">
    <div class="scan-row">
      <el-input
        ref="inputRef"
        v-model="code"
        clearable
        size="large"
        autocomplete="off"
        autocorrect="off"
        spellcheck="false"
        enterkeyhint="done"
        :placeholder="placeholder"
        class="scan-input"
        @keydown.enter="guardScanIme"
        @keyup.enter="emitScan"
      />
      <el-button type="primary" size="large" :loading="loading" @click="emitScan">确认</el-button>
      <el-button v-if="showCamBtn" size="large" :type="camOn ? 'danger' : 'default'" @click="toggleCam">
        {{ camOn ? '关摄像头' : '摄像头' }}
      </el-button>
    </div>
    <p class="hint">{{ showCamBtn ? '可用扫枪（扫完回车），也可开摄像头拍条码' : '用 USB 扫枪扫入后回车，或手输条码点确认' }}</p>
    <div v-if="camOn" class="cam-wrap">
      <video ref="videoRef" class="cam-video" playsinline muted />
      <p v-if="camErr" class="cam-err">{{ camErr }}</p>
      <p v-else class="hint">将条码对准画面中央；部分浏览器需手动点「用当前画面识别」</p>
      <el-button v-if="canDetect" size="small" type="success" @click="detectOnce">用当前画面识别</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{ placeholder?: string; loading?: boolean; autofocus?: boolean }>(),
  { placeholder: '扫码或输入条码后回车', loading: false, autofocus: true },
)
const emit = defineEmits<{ scan: [code: string] }>()

const code = ref('')
const inputRef = ref<{ focus?: () => void } | null>(null)
const videoRef = ref<HTMLVideoElement | null>(null)
const camOn = ref(false)
const camErr = ref('')
const canDetect = ref(false)
const showCamBtn = ref(false)
let stream: MediaStream | null = null
let detectTimer: number | null = null

function guardScanIme(ev: KeyboardEvent) {
  if (ev.isComposing || ev.key === 'Process') ev.preventDefault()
}

function emitScan(ev?: Event) {
  const ke = ev as KeyboardEvent | undefined
  if (ke && (ke.isComposing || ke.key === 'Process')) return
  const v = code.value.trim()
  if (!v) return
  emit('scan', v)
  code.value = ''
  void nextTick(() => inputRef.value?.focus?.())
}

async function toggleCam() {
  if (camOn.value) {
    stopCam()
    return
  }
  camErr.value = ''
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' } },
      audio: false,
    })
    camOn.value = true
    await nextTick()
    const el = videoRef.value
    if (el) {
      el.srcObject = stream
      await el.play()
    }
    // @ts-expect-error BarcodeDetector 为实验 API
    canDetect.value = typeof window.BarcodeDetector === 'function'
    if (canDetect.value) startAutoDetect()
  } catch (e) {
    camErr.value = e instanceof Error ? e.message : '无法打开摄像头'
    stopCam()
  }
}

function stopCam() {
  if (detectTimer != null) {
    window.clearInterval(detectTimer)
    detectTimer = null
  }
  stream?.getTracks().forEach((t) => t.stop())
  stream = null
  camOn.value = false
  if (videoRef.value) videoRef.value.srcObject = null
}

function startAutoDetect() {
  if (detectTimer != null) return
  detectTimer = window.setInterval(() => {
    void detectOnce(true)
  }, 1200)
}

async function detectOnce(silent = false) {
  const el = videoRef.value
  // @ts-expect-error experimental
  if (!el || typeof window.BarcodeDetector !== 'function') {
    if (!silent) camErr.value = '当前浏览器不支持 BarcodeDetector，请用手输或扫枪'
    return
  }
  try {
    // @ts-expect-error experimental
    const detector = new window.BarcodeDetector({
      formats: ['qr_code', 'code_128', 'code_39', 'ean_13', 'ean_8', 'upc_a'],
    })
    const codes = await detector.detect(el)
    const raw = String(codes?.[0]?.rawValue || '').trim()
    if (raw) {
      code.value = raw
      emitScan()
    } else if (!silent) {
      camErr.value = '未识别到条码，请靠近再试'
    }
  } catch (e) {
    if (!silent) camErr.value = e instanceof Error ? e.message : '识别失败'
  }
}

watch(
  () => props.autofocus,
  (v) => {
    if (v) void nextTick(() => inputRef.value?.focus?.())
  },
  { immediate: true },
)

onMounted(() => {
  const ua = navigator.userAgent || ''
  const mobileUa = /Android|iPhone|iPad|iPod|Mobile/i.test(ua)
  const coarse = window.matchMedia('(pointer: coarse)').matches
  const narrow = window.matchMedia('(max-width: 900px)').matches
  showCamBtn.value = mobileUa || coarse || narrow
})

onBeforeUnmount(() => stopCam())

defineExpose({ focus: () => inputRef.value?.focus?.() })
</script>

<style scoped>
.scan-box {
  width: 100%;
}
.scan-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}
.scan-input {
  flex: 1;
  min-width: 200px;
}
.hint {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--erp-text-muted, #64748b);
}
.cam-wrap {
  margin-top: 12px;
  padding: 10px;
  border: 1px solid var(--erp-border, #e2e8f0);
  border-radius: 4px;
  background: #0f172a;
}
.cam-video {
  width: 100%;
  max-height: 280px;
  object-fit: cover;
  background: #000;
}
.cam-err {
  color: #fca5a5;
  font-size: 13px;
  margin: 8px 0 0;
}
</style>
