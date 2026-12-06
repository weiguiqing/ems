<template>
  <div class="pda-inbound">
    <header class="top">
      <button type="button" class="link" @click="goHome">‹ 工位</button>
      <h1>PDA 扫码入库</h1>
      <span class="dev">MV-IDP5114</span>
    </header>

    <div v-if="isLoopback" class="loop-warn">
      检测到 127.0.0.1/localhost。请在 PDA 上改用局域网 IP（如 http://192.168.x.x:8888/pda/inbound），否则会白屏。
    </div>

    <section class="card printer">
      <div class="printer-head">
        <strong>芝柯 CC3</strong>
        <span class="pstat" :class="{ on: btConnected }">{{ btLabel }}</span>
      </div>
      <label class="chk">
        <input v-model="autoPrint" type="checkbox" />
        绑包装码后自动打印 50×30 标签
      </label>
      <div class="printer-row">
        <el-select
          v-model="selectedMac"
          size="large"
          class="grow"
          filterable
          allow-create
          default-first-option
          placeholder="选择已配对打印机 / 填 MAC"
          @focus="refreshBonded"
        >
          <el-option
            v-for="d in bonded"
            :key="d.address"
            :label="`${d.name} (${d.address})`"
            :value="d.address"
          />
        </el-select>
        <el-button
          v-if="!btConnected"
          type="primary"
          size="large"
          :loading="btConnecting"
          @click="onConnectPrinter"
        >
          连接
        </el-button>
        <el-button v-else size="large" @click="onDisconnectPrinter">断开</el-button>
      </div>
      <p class="hint">
        ① 系统蓝牙配对 CC3 → ② 打开 PDA 上「EMS打印桥」并启动服务 → ③ 本页点连接。扫完包装码后自动打 50×30 标签。
      </p>
    </section>

    <section class="card">
      <label class="lbl">客户货主 <em>*</em></label>
      <el-select
        v-model="customerId"
        filterable
        clearable
        :filter-method="filterCustomer"
        size="large"
        placeholder="客户码/名称（如 139）"
        class="full"
        :disabled="rows.length > 0"
        @change="onCustomerChange"
        @visible-change="onCustomerDropdown"
      >
        <el-option
          v-for="c in customerOptions"
          :key="c.id"
          :label="warehouseCustomerLabel(c)"
          :value="c.id"
        />
      </el-select>
      <div class="grid2">
        <div>
          <label class="lbl">单据号 <em>*</em></label>
          <el-input v-model="docNo" size="large" placeholder="入库单号" maxlength="64" />
        </div>
        <div>
          <label class="lbl">默认数量</label>
          <el-input-number v-model="defaultQty" :min="0.0001" :precision="4" size="large" controls-position="right" class="full" />
        </div>
      </div>
      <div>
        <label class="lbl">接收人 <em>*</em></label>
        <el-input v-model="receiver" size="large" placeholder="仓管" />
      </div>
    </section>

    <section class="scan-card" :class="{ pack: scanPhase === 'pack', off: !customerId }">
      <div class="phase">
        {{ !customerId ? '请先选客户' : scanPhase === 'pack' ? '② 扫最小包装码' : '① 扫物料编码' }}
      </div>
      <div v-if="pendingRow" class="pending">
        待绑：{{ pendingRow.material_code }} ×{{ pendingRow.qty }}
        <span v-if="pendingRow.remark"> · {{ pendingRow.remark }}</span>
      </div>
      <el-input
        ref="scanInputRef"
        v-model="scanText"
        class="pda-scan-input"
        size="large"
        clearable
        :disabled="!customerId || scanning"
        :placeholder="scanPlaceholder"
        @keydown.enter.prevent="confirmScan"
      />
      <div class="scan-actions">
        <el-button type="primary" size="large" class="grow" :loading="scanning" :disabled="!customerId" @click="confirmScan">
          确认
        </el-button>
        <el-button v-if="scanPhase === 'pack'" size="large" :disabled="scanning" @click="cancelPendingPack">
          取消本行
        </el-button>
      </div>
      <p class="hint">
        海康 PDA：扫码工具输出选「模拟键盘」或「广播」。按侧键扫码即可。① 物料（可 料号:数量:批次）→ ② 最小包装码。
      </p>
      <div v-if="lastMsg" class="msg" :class="lastOk ? 'ok' : 'err'">{{ lastMsg }}</div>
    </section>

    <section class="card">
      <div class="list-head">
        <span>已扫 {{ rows.length }} · 已绑 {{ boundCount }} · 合计 {{ totalQty }}</span>
        <button type="button" class="link" :disabled="!rows.length" @click="clearRows">清空</button>
      </div>
      <div v-if="!rows.length" class="empty">尚未扫入</div>
      <ul v-else class="lines">
        <li v-for="(r, i) in rows" :key="i" :class="{ pending: !(r.min_pack_no || '').trim() }">
          <div class="line-main">
            <strong>{{ r.material_code }}</strong>
            <span>×{{ r.qty }}</span>
          </div>
          <div class="line-sub">{{ r.material_name || '—' }} · {{ r.min_pack_no || '未绑包装' }}</div>
          <div class="line-acts">
            <button
              v-if="(r.min_pack_no || '').trim()"
              type="button"
              class="reprint"
              :disabled="btPrinting"
              @click="reprintRow(r)"
            >
              补打
            </button>
            <button type="button" class="del" @click="removeRow(i)">删</button>
          </div>
        </li>
      </ul>
      <el-button
        type="success"
        size="large"
        class="submit"
        :loading="saving"
        :disabled="!canSubmit"
        @click="onSubmit"
      >
        提交待审核
      </el-button>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { usePdaScanner } from '@/composables/usePdaScanner'
import { useZicoxPrinter } from '@/composables/useZicoxPrinter'
import {
  batchInbound,
  checkMinPack,
  fetchWarehouseCustomers,
  resolveInboundScan,
  type BatchInboundLine,
  type WarehouseCustomer,
} from '@/api/warehouse'
import { warehouseCustomerLabel, warehouseCustomerMatches } from '@/utils/warehouse'

const router = useRouter()
const {
  connected: btConnected,
  connecting: btConnecting,
  printing: btPrinting,
  autoPrint,
  bonded,
  label: btLabel,
  deviceMac,
  listBondedDevices,
  connect: connectPrinter,
  disconnect: disconnectPrinter,
  printLabel,
} = useZicoxPrinter()
const selectedMac = ref(deviceMac.value || '')
const isLoopback =
  typeof window !== 'undefined' &&
  (window.location.hostname === '127.0.0.1' ||
    window.location.hostname === 'localhost' ||
    window.location.hostname === '::1')
const customers = ref<WarehouseCustomer[]>([])
const customerOptions = ref<WarehouseCustomer[]>([])
const customerId = ref('')
const docNo = ref('')

function filterCustomer(query: string) {
  const q = (query || '').trim()
  customerOptions.value = q
    ? customers.value.filter((c) => warehouseCustomerMatches(c, q))
    : customers.value.slice()
}

function onCustomerDropdown(open: boolean) {
  if (open) customerOptions.value = customers.value.slice()
}
const receiver = ref('')
const defaultQty = ref(1)
const rows = ref<BatchInboundLine[]>([])
const scanText = ref('')
const scanning = ref(false)
const saving = ref(false)
const scanPhase = ref<'material' | 'pack'>('material')
const lastMsg = ref('请先选择客户，再按 PDA 侧键扫码')
const lastOk = ref(true)
const scanInputRef = ref<{ focus?: () => void } | null>(null)

function lotFromRemark(remark?: string) {
  const m = String(remark || '').match(/批次[:：]\s*([^\s;；,，|]+)/)
  return (m?.[1] || '').trim()
}

async function refreshBonded() {
  try {
    await listBondedDevices()
  } catch {
    /* ignore */
  }
}

async function onConnectPrinter() {
  try {
    const mac = (selectedMac.value || '').trim().toUpperCase()
    const hit = bonded.value.find((d) => d.address === mac)
    await connectPrinter(mac || undefined, hit?.name)
    ElMessage.success('打印机已连接')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '连接失败')
  }
}

async function onDisconnectPrinter() {
  await disconnectPrinter()
  ElMessage.info('已断开打印机')
}

async function printRow(row: BatchInboundLine, quiet = false) {
  try {
    await printLabel({
      customer_id: customerId.value.trim(),
      material_code: row.material_code,
      material_name: row.material_name || '',
      spec: row.spec || '',
      qty: Number(row.qty || 0),
      lot_no: lotFromRemark(row.remark),
      copies: 1,
    })
    if (!quiet) ElMessage.success('已发送打印')
    return true
  } catch (e) {
    const msg = e instanceof Error ? e.message : '打印失败'
    if (!quiet) ElMessage.error(msg)
    lastOk.value = false
    lastMsg.value = msg
    return false
  }
}

async function reprintRow(row: BatchInboundLine) {
  if (!btConnected.value) {
    ElMessage.warning('请先连接芝柯 CC3')
    return
  }
  await printRow(row)
}

const COMPLETE_COLON = /^[A-Za-z0-9._\-/]+\s*:\s*\d+(?:\.\d+)?(?:\s*:\s*[A-Za-z0-9._\-/]+)?\s*$/

const pendingRow = computed(() => rows.value.find((r) => !(r.min_pack_no || '').trim()) || null)
const boundCount = computed(() => rows.value.filter((r) => (r.min_pack_no || '').trim()).length)
const totalQty = computed(() =>
  Math.round(rows.value.reduce((s, r) => s + Number(r.qty || 0), 0) * 10000) / 10000,
)
const canSubmit = computed(
  () => rows.value.length > 0 && rows.value.every((r) => (r.min_pack_no || '').trim() && Number(r.qty) > 0),
)
const scanPlaceholder = computed(() => {
  if (!customerId.value) return '请先选客户'
  if (scanPhase.value === 'pack') return '扫最小包装码…'
  return '扫物料（料号 或 料号:数量:批次）…'
})

function syncPhase() {
  scanPhase.value = pendingRow.value ? 'pack' : 'material'
}

const { focusInput } = usePdaScanner({
  inputRef: scanInputRef,
  enabled: () => !!customerId.value && !scanning.value,
  onScan: (code) => {
    scanText.value = code
    void confirmScan()
  },
})

function goHome() {
  router.push('/pda')
}

function onCustomerChange() {
  lastMsg.value = customerId.value ? '客户已锁定，请扫物料编码' : '请先选择客户'
  lastOk.value = !!customerId.value
  focusInput()
}

function clearRows() {
  rows.value = []
  syncPhase()
  lastMsg.value = '已清空'
  lastOk.value = true
  focusInput()
}

function removeRow(i: number) {
  rows.value.splice(i, 1)
  syncPhase()
  focusInput()
}

function cancelPendingPack() {
  const idx = rows.value.findIndex((r) => !(r.min_pack_no || '').trim())
  if (idx >= 0) rows.value.splice(idx, 1)
  syncPhase()
  lastMsg.value = '已取消，请重新扫物料'
  lastOk.value = true
  focusInput()
}

async function bindMinPack(packRaw: string) {
  const pack = packRaw.trim()
  const pending = pendingRow.value
  if (!pending) throw new Error('没有待绑定行')
  if (COMPLETE_COLON.test(pack) || (pack.includes(':') && /:\d+/.test(pack))) {
    throw new Error('当前应扫最小包装码，不是物料编码')
  }
  if (rows.value.some((r) => (r.min_pack_no || '').trim() === pack)) {
    throw new Error(`本单已绑定：${pack}`)
  }
  await checkMinPack({ min_pack_no: pack, receipt_no: docNo.value.trim() || undefined })
  pending.min_pack_no = pack
  syncPhase()
  lastOk.value = true
  lastMsg.value = `已绑 ${pack} → ${pending.material_code}×${pending.qty}`
  if (autoPrint.value) {
    if (!btConnected.value) {
      lastMsg.value += ' · 未连打印机，跳过自动打印'
    } else {
      const ok = await printRow(pending, true)
      lastMsg.value += ok ? ' · 已打印标签' : ' · 打印失败'
      lastOk.value = ok
    }
  }
}

async function addMaterialLine(barcode: string) {
  if (pendingRow.value) throw new Error('请先绑定上一行最小包装码')
  const hit = await resolveInboundScan({
    customer_id: customerId.value.trim(),
    barcode,
    default_qty: defaultQty.value,
    receipt_no: docNo.value.trim() || undefined,
  })
  rows.value.unshift({
    material_code: hit.material_code,
    qty: hit.qty,
    material_name: hit.material_name || '',
    spec: hit.spec || '',
    min_pack_no: '',
    inbound_no: docNo.value.trim(),
    remark: hit.remark || (hit.lot_no ? `批次:${hit.lot_no}` : ''),
  })
  syncPhase()
  lastOk.value = true
  const hint = (hit.match_hint || '').trim()
  lastMsg.value = hint
    ? `${hint}。已加 ${hit.material_code}×${hit.qty}，请扫包装码`
    : `已加 ${hit.material_code}×${hit.qty}，请扫最小包装码`
  if (hint) ElMessage.warning(hint)
}

async function confirmScan() {
  if (!customerId.value.trim()) {
    ElMessage.warning('请先选择客户')
    return
  }
  const code = scanText.value.trim()
  if (!code || scanning.value) return
  scanning.value = true
  try {
    if (scanPhase.value === 'pack') await bindMinPack(code)
    else await addMaterialLine(code)
    scanText.value = ''
  } catch (e) {
    lastOk.value = false
    lastMsg.value = e instanceof Error ? e.message : '扫码失败'
    ElMessage.error(lastMsg.value)
    scanText.value = ''
  } finally {
    scanning.value = false
    await nextTick()
    focusInput()
  }
}

async function onSubmit() {
  const owner = customerId.value.trim()
  if (!owner) return ElMessage.error('请选择客户')
  if (!docNo.value.trim()) return ElMessage.error('请填写单据号')
  if (!receiver.value.trim()) return ElMessage.error('请填写接收人')
  if (pendingRow.value) return ElMessage.error('还有行未绑包装码')
  const items = rows.value
    .map((r) => ({
      material_code: (r.material_code || '').trim(),
      qty: Number(r.qty),
      remark: (r.remark || '').trim(),
      material_name: (r.material_name || '').trim(),
      spec: (r.spec || '').trim(),
      inbound_no: docNo.value.trim(),
      min_pack_no: (r.min_pack_no || '').trim(),
    }))
    .filter((r) => r.material_code && r.qty > 0 && r.min_pack_no)
  if (!items.length) return ElMessage.error('请先完成扫码绑定')
  saving.value = true
  try {
    const res = await batchInbound(owner, items, {
      ref_no: docNo.value.trim(),
      giver: '',
      receiver: receiver.value.trim(),
    })
    ElMessage.success(`已提交 ${res.success_count} 行待审核`)
    rows.value = []
    syncPhase()
    try {
      await ElMessageBox.confirm('提交成功。去电脑端「物料入库」审核？', '下一步', {
        confirmButtonText: '知道了',
        showCancelButton: false,
      })
    } catch {
      /* */
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '提交失败')
  } finally {
    saving.value = false
    focusInput()
  }
}

// 键盘楔入自动确认
let autoTimer: ReturnType<typeof setTimeout> | undefined
watch(scanText, (v) => {
  const text = (v || '').trim()
  if (!text || !customerId.value || scanning.value) return
  if (autoTimer) clearTimeout(autoTimer)
  autoTimer = setTimeout(() => {
    if (scanPhase.value === 'material' && COMPLETE_COLON.test(text)) void confirmScan()
    else if (scanPhase.value === 'pack' && text.length >= 4) void confirmScan()
  }, 300)
})

onMounted(async () => {
  try {
    customers.value = await fetchWarehouseCustomers()
    customerOptions.value = customers.value.slice()
  } catch {
    customers.value = []
    customerOptions.value = []
  }
  await refreshBonded()
  focusInput()
})
</script>

<style scoped>
.pda-inbound {
  max-width: 480px;
  margin: 0 auto;
  padding: 10px 12px 28px;
  min-height: 100%;
  background: #f1f5f9;
  color: #0f172a;
  font-size: 14px;
}
.top {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}
.top h1 {
  flex: 1;
  margin: 0;
  font-size: 18px;
  font-weight: 700;
}
.dev {
  font-size: 11px;
  color: #64748b;
  background: #e2e8f0;
  padding: 2px 6px;
  border-radius: 4px;
}
.loop-warn {
  margin-bottom: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  background: #fef2f2;
  color: #991b1b;
  font-size: 13px;
  line-height: 1.45;
}
.printer-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.printer-head strong {
  font-size: 15px;
}
.pstat {
  font-size: 12px;
  color: #b45309;
  background: #fffbeb;
  padding: 2px 8px;
  border-radius: 999px;
  max-width: 60%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pstat.on {
  color: #166534;
  background: #dcfce7;
}
.chk {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #334155;
  margin-bottom: 8px;
}
.printer-row {
  display: flex;
  gap: 8px;
  align-items: center;
}
.printer-row .grow {
  flex: 1;
  min-width: 0;
}
.line-acts {
  position: absolute;
  right: 0;
  top: 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  align-items: flex-end;
}
.reprint {
  border: 0;
  background: none;
  color: #2563eb;
  font-size: 13px;
}
.link {
  border: 0;
  background: none;
  color: #2563eb;
  font-size: 15px;
  padding: 4px 0;
}
.card,
.scan-card {
  background: #fff;
  border-radius: 12px;
  padding: 12px;
  margin-bottom: 10px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.06);
}
.lbl {
  display: block;
  margin: 8px 0 4px;
  font-size: 13px;
  color: #475569;
}
.lbl em {
  color: #dc2626;
  font-style: normal;
}
.full,
.full :deep(.el-input-number) {
  width: 100%;
}
.grid2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.scan-card {
  border: 2px solid #93c5fd;
  background: #eff6ff;
}
.scan-card.pack {
  border-color: #fbbf24;
  background: #fffbeb;
}
.scan-card.off {
  border-color: #e2e8f0;
  background: #f8fafc;
  opacity: 0.85;
}
.phase {
  font-size: 17px;
  font-weight: 700;
  margin-bottom: 8px;
}
.pending {
  font-size: 13px;
  color: #b45309;
  margin-bottom: 8px;
}
.scan-actions {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}
.grow {
  flex: 1;
}
.hint {
  margin: 10px 0 0;
  font-size: 12px;
  color: #64748b;
  line-height: 1.45;
}
.msg {
  margin-top: 10px;
  padding: 10px;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 600;
  line-height: 1.4;
}
.msg.ok {
  background: #dcfce7;
  color: #166534;
}
.msg.err {
  background: #fee2e2;
  color: #991b1b;
}
.list-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  font-size: 13px;
  color: #475569;
}
.empty {
  text-align: center;
  color: #94a3b8;
  padding: 16px 0;
}
.lines {
  list-style: none;
  margin: 0;
  padding: 0;
}
.lines li {
  position: relative;
  padding: 10px 52px 10px 0;
  border-top: 1px solid #f1f5f9;
}
.lines li.pending {
  background: #fffbeb;
}
.line-main {
  display: flex;
  justify-content: space-between;
  font-size: 15px;
}
.line-sub {
  margin-top: 2px;
  font-size: 12px;
  color: #64748b;
}
.del {
  border: 0;
  background: none;
  color: #dc2626;
  font-size: 13px;
}
.submit {
  width: 100%;
  margin-top: 12px;
}
:deep(.pda-scan-input .el-input__inner),
:deep(.pda-scan-input .el-input__wrapper) {
  font-size: 18px;
  min-height: 48px;
}
</style>
