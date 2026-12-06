<template>
  <div class="erp-content pfc-page">
    <div class="erp-page-card pfc-card">
      <div class="erp-page-toolbar pfc-toolbar">
        <div class="pfc-title-wrap">
          <span class="pfc-title">机型工艺流程图</span>
          <span class="pfc-sub">按料号维护工艺路线；从工程核对点入时，保存后自动返回核对页</span>
        </div>
        <div class="pfc-toolbar-actions">
          <el-button :loading="loadingCatalog || loadingModels" @click="reloadAll">刷新</el-button>
          <el-button v-if="canEdit" type="primary" plain @click="openManualCreate">手工新建</el-button>
          <el-button
            v-if="canDelete && current"
            type="danger"
            plain
            :disabled="!current.id"
            :loading="saving"
            @click="onDelete"
          >
            删除本机型图
          </el-button>
          <el-button v-if="canEdit && current" type="primary" :loading="saving" @click="onSave">
            保存
          </el-button>
        </div>
      </div>

      <div class="pfc-body">
        <aside class="pfc-side">
          <el-input
            v-model="keyword"
            clearable
            placeholder="客户代码/机型/料号"
            @keyup.enter="onSideSearch"
          >
            <template #append>
              <el-button @click="onSideSearch">查</el-button>
            </template>
          </el-input>
          <el-tabs v-model="sideTab" class="pfc-side-tabs" stretch>
            <el-tab-pane label="BOM机型" name="models" />
            <el-tab-pane label="已维护" name="saved" />
          </el-tabs>
          <div v-loading="sideLoading" class="pfc-side-list">
            <button
              v-for="item in sideRows"
              :key="sideKey(item)"
              type="button"
              class="pfc-side-item"
              :class="{ active: isSelected(item) }"
              @click="selectModel(item)"
            >
              <div class="pfc-side-code">{{ item.model_code || '—' }}</div>
              <div class="pfc-side-meta">
                {{ item.internal_code || '—' }}
                <span v-if="item.model_name"> · {{ item.model_name }}</span>
              </div>
              <div v-if="item.purchase_no" class="pfc-side-pn">{{ item.purchase_no }}</div>
            </button>
            <div v-if="!sideLoading && !sideRows.length" class="pfc-empty">
              <template v-if="sideTab === 'saved'">还没有保存过流程图，先选机型勾选后点「保存」。</template>
              <template v-else>
                BOM 库暂无机型。可先去「BOM导入」，或点右上角「手工新建」录入客户代码+机型料号。
              </template>
            </div>
          </div>
        </aside>

        <section class="pfc-main" v-loading="loadingFlow">
          <template v-if="current">
            <div class="pfc-head">
              <div>
                <div class="pfc-model">{{ current.model_code }}</div>
                <div class="pfc-head-meta">
                  {{ current.internal_code }}
                  <span v-if="current.model_name"> · {{ current.model_name }}</span>
                  <el-tag v-if="current.id" size="small" type="success" effect="plain">已保存</el-tag>
                  <el-tag v-else size="small" type="info" effect="plain">未保存（默认模板）</el-tag>
                </div>
              </div>
              <div class="pfc-head-actions">
                <el-button size="small" @click="selectAll">全选</el-button>
                <el-button size="small" @click="selectDefault">默认主路线</el-button>
                <el-button size="small" @click="clearAll">清空</el-button>
              </div>
            </div>

            <div class="pfc-route" :title="routePreview">
              <span class="pfc-route-label">路线预览</span>
              <span class="pfc-route-text">{{ routePreview || '（未勾选）' }}</span>
            </div>

            <div class="pfc-flow">
              <div v-for="(major, mi) in catalog" :key="major.major" class="pfc-major">
                <div class="pfc-major-head">
                  <span class="pfc-major-idx">{{ mi + 1 }}</span>
                  <span class="pfc-major-name">{{ major.label }}</span>
                  <el-checkbox
                    :model-value="majorAllChecked(major)"
                    :indeterminate="majorIndeterminate(major)"
                    :disabled="!canEdit"
                    @change="(v: boolean | string | number) => toggleMajor(major, !!v)"
                  >
                    全选
                  </el-checkbox>
                </div>
                <div class="pfc-steps">
                  <div
                    v-for="(step, si) in major.steps"
                    :key="step.code"
                    class="pfc-step"
                    :class="{ on: enabledSet.has(step.code), disabled: !canEdit, modeful: !!step.has_scan_mode }"
                  >
                    <label class="pfc-step-main">
                      <input
                        type="checkbox"
                        :checked="enabledSet.has(step.code)"
                        :disabled="!canEdit"
                        @change="toggleStep(step.code)"
                      />
                      <span class="pfc-step-ord">{{ si + 1 }}</span>
                      <span class="pfc-step-label">{{ step.label }}</span>
                    </label>
                    <div v-if="step.has_scan_mode && enabledSet.has(step.code)" class="pfc-mode" @click.stop>
                      <el-radio-group
                        :model-value="scanModeOf(step.code)"
                        size="small"
                        :disabled="!canEdit"
                        @change="(v: string | number | boolean | undefined) => setScanMode(step.code, String(v || 'single'))"
                      >
                        <el-radio-button value="single">单码</el-radio-button>
                        <el-radio-button value="bind">绑料</el-radio-button>
                      </el-radio-group>
                    </div>
                  </div>
                </div>
                <div v-if="mi < catalog.length - 1" class="pfc-arrow" aria-hidden="true">↓</div>
              </div>
            </div>

            <el-form class="pfc-remark" label-width="56px" @submit.prevent>
              <el-form-item label="备注">
                <el-input
                  v-model="remark"
                  :disabled="!canEdit"
                  maxlength="200"
                  show-word-limit
                  placeholder="可选"
                />
              </el-form-item>
            </el-form>
          </template>
          <div v-else class="pfc-placeholder">
            左侧选机型，或点「手工新建」。勾选工序后点「保存」，才会出现在「已维护」。
          </div>
        </section>
      </div>
    </div>

    <el-dialog v-model="manualOpen" title="手工新建机型工艺流程图" width="460px" destroy-on-close>
      <el-form label-width="88px" @submit.prevent>
        <el-form-item label="客户代码" required>
          <el-input v-model="manualForm.internal_code" placeholder="如 A103" maxlength="16" />
        </el-form-item>
        <el-form-item label="机型料号" required>
          <el-input v-model="manualForm.model_code" placeholder="机型/料号" maxlength="128" />
        </el-form-item>
        <el-form-item label="机型名称">
          <el-input v-model="manualForm.model_name" placeholder="可选" maxlength="128" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="manualOpen = false">取消</el-button>
        <el-button type="primary" @click="confirmManualCreate">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import {
    deleteProcessFlow,
  fetchEngModelsForFlow,
  fetchProcessFlowCatalog,
  fetchProcessFlows,
  lookupProcessFlow,
  saveProcessFlow,
  type BomModelPick,
  type ProcessFlow,
  type ProcessFlowMajor,
  type ProcessFlowScanMode,
} from '@/api/processFlows'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport } = usePagePerms('eng-process-flow')

const MODE_STEPS = new Set(['plugin', 'post_solder', 'assy'])

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const catalog = ref<ProcessFlowMajor[]>([])
const models = ref<BomModelPick[]>([])
const saved = ref<ProcessFlow[]>([])
const keyword = ref('')
const sideTab = ref<'models' | 'saved'>('models')
const loadingCatalog = ref(false)
const loadingModels = ref(false)
const loadingSaved = ref(false)
const loadingFlow = ref(false)
const saving = ref(false)

const current = ref<ProcessFlow | null>(null)
const enabled = ref<string[]>([])
const scanModes = ref<Record<string, ProcessFlowScanMode>>({})
const remark = ref('')
const manualOpen = ref(false)
const manualForm = ref({ internal_code: '', model_code: '', model_name: '' })

const enabledSet = computed(() => new Set(enabled.value))
const sideLoading = computed(() =>
  sideTab.value === 'saved' ? loadingSaved.value : loadingModels.value,
)
const sideRows = computed(() => (sideTab.value === 'saved' ? saved.value : models.value))

const labelMap = computed(() => {
  const m = new Map<string, string>()
  for (const g of catalog.value) {
    for (const s of g.steps) m.set(s.code, s.label)
  }
  return m
})

const catalogOrder = computed(() => catalog.value.flatMap((g) => g.steps.map((s) => s.code)))

const routePreview = computed(() =>
  catalogOrder.value
    .filter((c) => enabledSet.value.has(c))
    .map((c) => {
      const base = labelMap.value.get(c) || c
      if (!MODE_STEPS.has(c)) return base
      return `${base}(${scanModeOf(c) === 'bind' ? '绑料' : '单码'})`
    })
    .join(' → '),
)

function scanModeOf(code: string): ProcessFlowScanMode {
  return scanModes.value[code] === 'bind' ? 'bind' : 'single'
}

function setScanMode(code: string, mode: string) {
  if (!canEdit.value || !MODE_STEPS.has(code)) return
  scanModes.value = {
    ...scanModes.value,
    [code]: mode === 'bind' ? 'bind' : 'single',
  }
}

function syncModesWithEnabled() {
  const next: Record<string, ProcessFlowScanMode> = {}
  for (const code of MODE_STEPS) {
    if (!enabledSet.value.has(code)) continue
    next[code] = scanModeOf(code)
  }
  scanModes.value = next
}

function sideKey(item: BomModelPick | ProcessFlow) {
  return `${item.internal_code}::${item.model_code}::${(item as BomModelPick).purchase_no || ''}`
}

function isSelected(item: BomModelPick | ProcessFlow) {
  if (!current.value) return false
  return (
    String(current.value.internal_code).toUpperCase() === String(item.internal_code).toUpperCase() &&
    String(current.value.model_code).trim() === String(item.model_code).trim()
  )
}

function majorAllChecked(major: ProcessFlowMajor) {
  return major.steps.length > 0 && major.steps.every((s) => enabledSet.value.has(s.code))
}

function majorIndeterminate(major: ProcessFlowMajor) {
  const n = major.steps.filter((s) => enabledSet.value.has(s.code)).length
  return n > 0 && n < major.steps.length
}

function toggleStep(code: string) {
  if (!canEdit.value) return
  if (enabledSet.value.has(code)) {
    enabled.value = enabled.value.filter((c) => c !== code)
  } else {
    enabled.value = [...enabled.value, code]
    if (MODE_STEPS.has(code) && !scanModes.value[code]) {
      scanModes.value = { ...scanModes.value, [code]: 'single' }
    }
  }
  syncModesWithEnabled()
}

function toggleMajor(major: ProcessFlowMajor, on: boolean) {
  if (!canEdit.value) return
  const codes = new Set(major.steps.map((s) => s.code))
  if (on) {
    const next = new Set(enabled.value)
    codes.forEach((c) => next.add(c))
    enabled.value = [...next]
    const modes = { ...scanModes.value }
    codes.forEach((c) => {
      if (MODE_STEPS.has(c) && !modes[c]) modes[c] = 'single'
    })
    scanModes.value = modes
  } else {
    enabled.value = enabled.value.filter((c) => !codes.has(c))
  }
  syncModesWithEnabled()
}

function selectAll() {
  enabled.value = [...catalogOrder.value]
  const modes = { ...scanModes.value }
  for (const c of MODE_STEPS) {
    if (!modes[c]) modes[c] = 'single'
  }
  scanModes.value = modes
  syncModesWithEnabled()
}

function selectDefault() {
  const skip = new Set(['smt_bind_t', 'smt_bind_b', 'smt_t', 'smt_b'])
  enabled.value = catalogOrder.value.filter((c) => !skip.has(c))
  const modes: Record<string, ProcessFlowScanMode> = {}
  for (const c of MODE_STEPS) {
    if (enabledSet.value.has(c) || enabled.value.includes(c)) modes[c] = 'single'
  }
  scanModes.value = modes
  syncModesWithEnabled()
}

function clearAll() {
  enabled.value = []
  scanModes.value = {}
}

async function loadCatalog() {
  loadingCatalog.value = true
  try {
    catalog.value = await fetchProcessFlowCatalog()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载工序目录失败')
  } finally {
    loadingCatalog.value = false
  }
}

async function loadModels() {
  loadingModels.value = true
  try {
    models.value = await fetchEngModelsForFlow({ keyword: keyword.value.trim() || undefined })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载机型失败')
  } finally {
    loadingModels.value = false
  }
}

async function loadSaved() {
  loadingSaved.value = true
  try {
    saved.value = await fetchProcessFlows({ keyword: keyword.value.trim() || undefined })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载已维护流程失败')
  } finally {
    loadingSaved.value = false
  }
}

function onSideSearch() {
  if (sideTab.value === 'saved') void loadSaved()
  else void loadModels()
}

function openManualCreate() {
  manualForm.value = {
    internal_code: current.value?.internal_code || '',
    model_code: '',
    model_name: '',
  }
  manualOpen.value = true
}

async function confirmManualCreate() {
  const ic = manualForm.value.internal_code.trim().toUpperCase()
  const mc = manualForm.value.model_code.trim()
  if (!ic || !mc) {
    ElMessage.warning('请填写客户代码和机型料号')
    return
  }
  manualOpen.value = false
  await selectModel({
    internal_code: ic,
    model_code: mc,
    model_name: manualForm.value.model_name.trim() || null,
  })
  ElMessage.info('已载入默认模板，勾选后点「保存」')
}

async function reloadAll() {
  await Promise.all([loadCatalog(), loadModels(), loadSaved()])
  if (current.value) {
    await selectModel(current.value)
  }
}

async function selectModel(item: BomModelPick | ProcessFlow) {
  let ic = String(item.internal_code || '').trim().toUpperCase()
  const mc = String(item.model_code || '').trim()
  if (!mc) {
    ElMessage.warning('机型不完整')
    return
  }
  // 只认料号：客户编码可缺，后端 lookup 会从 BOM 补
  if (!ic || ic === '—') ic = ''
  loadingFlow.value = true
  try {
    const flow = await lookupProcessFlow(ic, mc)
    const bomId =
      (item as BomModelPick).bom_model_id ||
      (item as BomModelPick).id ||
      flow.bom_model_id ||
      null
    current.value = {
      ...flow,
      model_name: flow.model_name || (item as BomModelPick).model_name || null,
      bom_model_id: bomId,
    }
    enabled.value = [...(flow.steps || [])]
    const modes: Record<string, ProcessFlowScanMode> = {}
    for (const [k, v] of Object.entries(flow.modes || {})) {
      if (MODE_STEPS.has(k)) modes[k] = v === 'bind' ? 'bind' : 'single'
    }
    for (const code of MODE_STEPS) {
      if (enabled.value.includes(code) && !modes[code]) modes[code] = 'single'
    }
    scanModes.value = modes
    remark.value = flow.remark || ''
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载流程图失败')
  } finally {
    loadingFlow.value = false
  }
}

async function onSave() {
  if (!current.value || !canEdit.value) return
  if (!enabled.value.length) {
    ElMessage.warning('请至少勾选一道工序')
    return
  }
  saving.value = true
  try {
    syncModesWithEnabled()
    const savedRow = await saveProcessFlow({
      internal_code: current.value.internal_code,
      model_code: current.value.model_code,
      model_name: current.value.model_name,
      bom_model_id: current.value.bom_model_id,
      steps: catalogOrder.value.filter((c) => enabledSet.value.has(c)),
      modes: { ...scanModes.value },
      remark: remark.value.trim() || null,
    })
    current.value = savedRow
    enabled.value = [...(savedRow.steps || [])]
    const modes: Record<string, ProcessFlowScanMode> = {}
    for (const [k, v] of Object.entries(savedRow.modes || {})) {
      if (MODE_STEPS.has(k)) modes[k] = v === 'bind' ? 'bind' : 'single'
    }
    scanModes.value = modes
    remark.value = savedRow.remark || ''
    ElMessage.success('已保存机型工艺流程图')
    await loadSaved()
    const from = String(route.query.from || '').trim()
    const soId = String(route.query.so_id || '').trim()
    if (from === 'eng-confirm' && soId) {
      const mc = String(savedRow.model_code || route.query.model_code || '').trim()
      const q: Record<string, string> = { so_id: soId, flow_saved: '1' }
      if (mc) q.model_code = mc
      await router.push({ path: '/engineering/order-confirm', query: q })
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onDelete() {
  if (!current.value?.id || !canEdit.value) return
  try {
    await ElMessageBox.confirm(
      `删除 ${current.value.internal_code} · ${current.value.model_code} 的工艺流程图？不影响生产扫码。`,
      '删除确认',
      { type: 'warning' },
    )
  } catch {
    return
  }
  saving.value = true
  try {
    await deleteProcessFlow(current.value.id)
    ElMessage.success('已删除')
    current.value = null
    enabled.value = []
    scanModes.value = {}
    remark.value = ''
    await loadSaved()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  } finally {
    saving.value = false
  }
}

async function bootstrapFromQuery() {
  const ic = String(route.query.internal_code || '').trim().toUpperCase()
  const mc = String(route.query.model_code || '').trim()
  if (!mc) return
  keyword.value = mc
  const fromModels = models.value.find((m) => String(m.model_code || '').trim() === mc)
  if (fromModels) {
    sideTab.value = 'models'
    await selectModel(fromModels)
    return
  }
  const fromSaved = saved.value.find((m) => String(m.model_code || '').trim() === mc)
  if (fromSaved) {
    sideTab.value = 'saved'
    await selectModel(fromSaved)
    return
  }
  sideTab.value = 'models'
  await selectModel({
    internal_code: ic,
    model_code: mc,
    model_name: null,
  } as BomModelPick)
}

onMounted(() => {
  void (async () => {
    await reloadAll()
    await bootstrapFromQuery()
  })()
})
</script>

<style scoped>
.pfc-page {
  height: 100%;
}
.pfc-card {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.pfc-toolbar {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.pfc-title-wrap {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.pfc-title {
  font-size: 16px;
  font-weight: 600;
  color: #0f172a;
}
.pfc-sub {
  font-size: 12px;
  color: #64748b;
}
.pfc-toolbar-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.pfc-body {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 280px 1fr;
  gap: 12px;
}
.pfc-side {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #f8fafc;
  padding: 10px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  gap: 8px;
}
.pfc-side-tabs :deep(.el-tabs__header) {
  margin: 0;
}
.pfc-side-list {
  flex: 1;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.pfc-side-item {
  text-align: left;
  border: 1px solid #e2e8f0;
  background: #fff;
  border-radius: 6px;
  padding: 8px 10px;
  cursor: pointer;
}
.pfc-side-item:hover {
  border-color: #93c5fd;
}
.pfc-side-item.active {
  border-color: #2563eb;
  background: #eff6ff;
}
.pfc-side-code {
  font-weight: 600;
  color: #0f172a;
  font-size: 13px;
}
.pfc-side-meta,
.pfc-side-pn {
  font-size: 12px;
  color: #64748b;
  margin-top: 2px;
}
.pfc-empty,
.pfc-placeholder {
  color: #94a3b8;
  font-size: 13px;
  padding: 24px 12px;
  text-align: center;
}
.pfc-main {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fff;
  padding: 12px 14px;
  overflow: auto;
  min-height: 0;
}
.pfc-head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: flex-start;
  margin-bottom: 10px;
}
.pfc-model {
  font-size: 18px;
  font-weight: 700;
  color: #0f172a;
}
.pfc-head-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-top: 4px;
  color: #64748b;
  font-size: 12px;
}
.pfc-head-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.pfc-route {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  background: #f1f5f9;
  border-radius: 6px;
  padding: 8px 10px;
  margin-bottom: 14px;
  font-size: 12px;
}
.pfc-route-label {
  flex: 0 0 auto;
  color: #64748b;
  font-weight: 600;
}
.pfc-route-text {
  color: #0f172a;
  line-height: 1.5;
  word-break: break-all;
}
.pfc-flow {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.pfc-major {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px;
  background: linear-gradient(180deg, #f8fafc 0%, #fff 40%);
}
.pfc-major-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.pfc-major-idx {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #1d4ed8;
  color: #fff;
  font-size: 12px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
}
.pfc-major-name {
  font-weight: 700;
  color: #0f172a;
  margin-right: auto;
}
.pfc-steps {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.pfc-step {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid #cbd5e1;
  border-radius: 999px;
  padding: 4px 10px 4px 8px;
  background: #fff;
  user-select: none;
  font-size: 12px;
  color: #334155;
}
.pfc-step.modeful {
  border-radius: 10px;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
  padding: 8px 10px;
}
.pfc-step-main {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}
.pfc-mode :deep(.el-radio-button__inner) {
  padding: 4px 8px;
}
.pfc-step.on {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1e3a8a;
}
.pfc-step.disabled {
  cursor: default;
  opacity: 0.85;
}
.pfc-step input {
  margin: 0;
}
.pfc-step-ord {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: #e2e8f0;
  color: #475569;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 10px;
  font-weight: 700;
}
.pfc-step.on .pfc-step-ord {
  background: #2563eb;
  color: #fff;
}
.pfc-arrow {
  text-align: center;
  color: #94a3b8;
  font-size: 14px;
  line-height: 1;
  margin: 2px 0;
}
.pfc-remark {
  margin-top: 14px;
  max-width: 640px;
}
@media (max-width: 960px) {
  .pfc-body {
    grid-template-columns: 1fr;
  }
  .pfc-side {
    max-height: 280px;
  }
}
</style>
