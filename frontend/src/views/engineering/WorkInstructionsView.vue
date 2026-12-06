<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">作业指导书</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            上传作业视频，按时长拆步并抽取开始/结束帧，编辑步骤说明后导出初稿。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap">
          <el-button v-if="canAdd" type="primary" @click="openCreate">新建</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-form :inline="true" @submit.prevent="onSearch">
          <el-form-item label="关键词">
            <el-input
              v-model="filters.q"
              clearable
              placeholder="标题/机型/工序"
              style="width: 220px"
              @keyup.enter="onSearch"
            />
          </el-form-item>
          <el-form-item label="客户代码">
            <el-input v-model="filters.customer_code" clearable placeholder="如 A061" style="width: 110px" />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="onSearch">查询</el-button>
            <el-button @click="onReset">重置</el-button>
          </el-form-item>
        </el-form>

        <el-table v-loading="loading" :data="rows" border stripe size="small" height="100%">
          <el-table-column prop="customer_code" label="客户" width="80" />
          <el-table-column prop="title" label="标题" min-width="180" show-overflow-tooltip />
          <el-table-column prop="model_name" label="机型" min-width="160" show-overflow-tooltip />
          <el-table-column prop="process_name" label="工序" width="100" show-overflow-tooltip />
          <el-table-column prop="video_duration_sec" label="时长(秒)" width="90" align="right">
            <template #default="{ row }">{{ row.video_duration_sec ?? '—' }}</template>
          </el-table-column>
          <el-table-column prop="step_count" label="步骤" width="70" align="right" />
          <el-table-column prop="status" label="状态" width="80" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="row.status === 'ready' ? 'success' : 'info'" effect="plain">
                {{ row.status === 'ready' ? '已定稿' : '草稿' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="220" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openDetail(row)">打开</el-button>
              <el-button v-if="canExport" link type="primary" @click="onExport(row)">导出</el-button>
              <el-button v-if="canDelete" link type="danger" @click="onDelete(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div style="margin-top: 10px; display: flex; justify-content: flex-end">
          <el-pagination
            v-model:current-page="page"
            :page-size="pageSize"
            :total="total"
            layout="total, prev, pager, next"
            @current-change="load"
          />
        </div>
      </div>
    </div>

    <el-dialog v-model="createOpen" title="新建作业指导书" width="480px" destroy-on-close>
      <el-form label-width="88px">
        <el-form-item label="标题">
          <el-input v-model="createForm.title" placeholder="可空，默认用机型名" />
        </el-form-item>
        <el-form-item label="客户代码">
          <el-input v-model="createForm.customer_code" placeholder="如 A061" />
        </el-form-item>
        <el-form-item label="机型">
          <el-input v-model="createForm.model_name" placeholder="机型名称/料号" />
        </el-form-item>
        <el-form-item label="工序">
          <el-input v-model="createForm.process_name" placeholder="如 组装/插件/后焊" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="doCreate">创建并打开</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="detailOpen"
      :title="detail?.title || '作业指导书'"
      width="96vw"
      top="4vh"
      destroy-on-close
      class="wi-detail-dlg"
      @closed="detail = null"
    >
      <div v-if="detail" class="wi-detail">
        <div class="wi-toolbar">
          <el-form :inline="true" size="small">
            <el-form-item label="标题">
              <el-input v-model="detail.title" style="width: 200px" :disabled="!canEdit" />
            </el-form-item>
            <el-form-item label="客户">
              <el-input v-model="detail.customer_code" style="width: 90px" :disabled="!canEdit" />
            </el-form-item>
            <el-form-item label="机型">
              <el-input v-model="detail.model_name" style="width: 180px" :disabled="!canEdit" />
            </el-form-item>
            <el-form-item label="工序">
              <el-input v-model="detail.process_name" style="width: 110px" :disabled="!canEdit" />
            </el-form-item>
            <el-form-item label="状态">
              <el-select v-model="detail.status" style="width: 100px" :disabled="!canEdit">
                <el-option label="草稿" value="draft" />
                <el-option label="已定稿" value="ready" />
              </el-select>
            </el-form-item>
          </el-form>
          <div class="wi-actions">
            <el-button v-if="canEdit" size="small" :loading="saving" @click="saveMeta">保存信息</el-button>
            <el-button v-if="canEdit" size="small" type="primary" plain @click="pickVideo">上传视频</el-button>
            <el-input-number
              v-model="genSteps"
              size="small"
              :min="2"
              :max="40"
              :controls="false"
              style="width: 64px"
              :disabled="!canEdit"
            />
            <el-button
              v-if="canEdit"
              size="small"
              type="primary"
              :loading="generating"
              :disabled="!detail.video_url"
              @click="doGenerate"
            >
              生成步骤初稿
            </el-button>
            <el-button
              v-if="canEdit"
              size="small"
              type="success"
              :loading="aiFilling"
              :disabled="!(detail.steps && detail.steps.length)"
              @click="doAiFill"
            >
              AI填写步骤说明
            </el-button>
            <el-button v-if="canEdit" size="small" @click="addStep">加一步</el-button>
            <el-button v-if="canExport" size="small" @click="onExport(detail)">导出 Excel</el-button>
            <span class="muted">
              视频：{{ detail.video_name || '未上传' }}
              <template v-if="detail.video_duration_sec != null"> · {{ detail.video_duration_sec }}s</template>
            </span>
          </div>
        </div>

        <el-table :data="detail.steps || []" border stripe size="small" max-height="62vh">
          <el-table-column prop="step_no" label="步骤序" width="70" align="center" />
          <el-table-column label="开始秒" width="90">
            <template #default="{ row }">
              <el-input-number
                v-model="row.start_sec"
                size="small"
                :min="0"
                :step="0.1"
                :controls="false"
                style="width: 72px"
                :disabled="!canEdit"
                @change="() => touchStep(row)"
              />
            </template>
          </el-table-column>
          <el-table-column label="结束秒" width="90">
            <template #default="{ row }">
              <el-input-number
                v-model="row.end_sec"
                size="small"
                :min="0"
                :step="0.1"
                :controls="false"
                style="width: 72px"
                :disabled="!canEdit"
                @change="() => touchStep(row)"
              />
            </template>
          </el-table-column>
          <el-table-column label="用时" width="70" align="right">
            <template #default="{ row }">
              {{ Math.max(0, Number(row.end_sec || 0) - Number(row.start_sec || 0)).toFixed(1) }}
            </template>
          </el-table-column>
          <el-table-column label="步骤标签" min-width="120">
            <template #default="{ row }">
              <el-input v-model="row.step_label" size="small" :disabled="!canEdit" @change="() => touchStep(row)" />
            </template>
          </el-table-column>
          <el-table-column label="步骤说明" min-width="220">
            <template #default="{ row }">
              <el-input
                v-model="row.step_desc"
                size="small"
                type="textarea"
                :rows="2"
                :disabled="!canEdit"
                @change="() => touchStep(row)"
              />
            </template>
          </el-table-column>
          <el-table-column label="关键操作" width="120">
            <template #default="{ row }">
              <el-input v-model="row.key_action" size="small" :disabled="!canEdit" @change="() => touchStep(row)" />
            </template>
          </el-table-column>
          <el-table-column label="开始图面" width="88" align="center">
            <template #default="{ row }">
              <button
                v-if="row.img_start_url"
                type="button"
                class="wi-thumb-btn"
                title="点击查看大图"
                @click="openPreview(row.img_start_url)"
              >
                <img :src="row.img_start_url" alt="" class="wi-thumb" />
              </button>
              <span v-else class="muted">—</span>
              <div v-if="canEdit">
                <el-button link type="primary" size="small" @click="pickStepImg(row, 'start')">换图</el-button>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="结束图面" width="88" align="center">
            <template #default="{ row }">
              <button
                v-if="row.img_end_url"
                type="button"
                class="wi-thumb-btn"
                title="点击查看大图"
                @click="openPreview(row.img_end_url)"
              >
                <img :src="row.img_end_url" alt="" class="wi-thumb" />
              </button>
              <span v-else class="muted">—</span>
              <div v-if="canEdit">
                <el-button link type="primary" size="small" @click="pickStepImg(row, 'end')">换图</el-button>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="参考图" width="88" align="center">
            <template #default="{ row }">
              <button
                v-if="row.img_ref_url"
                type="button"
                class="wi-thumb-btn"
                title="点击查看大图"
                @click="openPreview(row.img_ref_url)"
              >
                <img :src="row.img_ref_url" alt="" class="wi-thumb" />
              </button>
              <span v-else class="muted">—</span>
              <div v-if="canEdit">
                <el-button link type="primary" size="small" @click="pickStepImg(row, 'ref')">换图</el-button>
              </div>
            </template>
          </el-table-column>
          <el-table-column v-if="(canEdit) && canOps" label="操作" width="70" fixed="right">
            <template #default="{ row }">
              <el-button link type="danger" size="small" @click="removeStep(row)">删</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-dialog>

    <input ref="videoRef" type="file" accept="video/*" style="display: none" @change="onVideoPicked" />
    <input ref="imgRef" type="file" accept="image/*" style="display: none" @change="onImgPicked" />

    <!-- 独立大图层，避免嵌在 el-dialog 内预览被遮挡/穿透 -->
    <teleport to="body">
      <div v-if="previewUrl" class="wi-preview-mask" @click.self="previewUrl = ''">
        <button type="button" class="wi-preview-close" @click="previewUrl = ''">关闭</button>
        <img :src="previewUrl" alt="预览" class="wi-preview-img" />
      </div>
    </teleport>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { usePagePerms } from '@/composables/usePagePerms'
import {
  aiFillWorkInstructionSteps,
  createWorkInstruction,
  deleteWorkInstruction,
  deleteWorkInstructionStep,
  exportWorkInstructionBlob,
  fetchWorkInstruction,
  fetchWorkInstructions,
  generateWorkInstructionDraft,
  updateWorkInstruction,
  uploadWorkInstructionStepImage,
  uploadWorkInstructionVideo,
  upsertWorkInstructionStep,
  type WorkInstruction,
  type WorkInstructionStep,
} from '@/api/workInstructions'

const { canAdd, canEdit, canDelete, canExport, canOps } = usePagePerms('eng-work-sop')

const loading = ref(false)
const saving = ref(false)
const generating = ref(false)
const aiFilling = ref(false)
const rows = ref<WorkInstruction[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 30
const filters = reactive({ q: '', customer_code: '' })
const createOpen = ref(false)
const createForm = reactive({ title: '', customer_code: '', model_name: '', process_name: '' })
const detailOpen = ref(false)
const detail = ref<WorkInstruction | null>(null)
const genSteps = ref(6)
const videoRef = ref<HTMLInputElement | null>(null)
const imgRef = ref<HTMLInputElement | null>(null)
const imgTarget = ref<{ stepId: number; side: 'start' | 'end' | 'ref' } | null>(null)
const stepSaveTimers = new Map<number, number>()
const previewUrl = ref('')

function openPreview(url: string) {
  previewUrl.value = (url || '').trim()
}

async function load() {
  loading.value = true
  try {
    const res = await fetchWorkInstructions({
      q: filters.q.trim(),
      customer_code: filters.customer_code.trim(),
      page: page.value,
      page_size: pageSize,
    })
    rows.value = res.items || []
    total.value = res.total || 0
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function onSearch() {
  page.value = 1
  void load()
}

function onReset() {
  filters.q = ''
  filters.customer_code = ''
  page.value = 1
  void load()
}

function openCreate() {
  createForm.title = ''
  createForm.customer_code = ''
  createForm.model_name = ''
  createForm.process_name = ''
  createOpen.value = true
}

async function doCreate() {
  if (!createForm.title.trim() && !createForm.model_name.trim()) {
    ElMessage.warning('请填标题或机型')
    return
  }
  saving.value = true
  try {
    const doc = await createWorkInstruction({ ...createForm })
    createOpen.value = false
    await load()
    await openDetail(doc)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '创建失败')
  } finally {
    saving.value = false
  }
}

async function openDetail(row: WorkInstruction) {
  try {
    detail.value = await fetchWorkInstruction(row.id)
    detailOpen.value = true
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '打开失败')
  }
}

async function saveMeta() {
  if (!detail.value) return
  saving.value = true
  try {
    detail.value = await updateWorkInstruction(detail.value.id, {
      title: detail.value.title,
      customer_code: detail.value.customer_code,
      model_name: detail.value.model_name,
      process_name: detail.value.process_name,
      status: detail.value.status,
      remark: detail.value.remark || '',
    })
    ElMessage.success('已保存')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

function pickVideo() {
  videoRef.value?.click()
}

async function onVideoPicked(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !detail.value) return
  saving.value = true
  try {
    detail.value = await uploadWorkInstructionVideo(detail.value.id, file)
    ElMessage.success('视频已上传')
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '上传失败')
  } finally {
    saving.value = false
  }
}

async function doGenerate() {
  if (!detail.value) return
  try {
    await ElMessageBox.confirm(
      `将按视频时长均分为 ${genSteps.value} 步并抽取关键帧，覆盖现有步骤，继续？`,
      '生成步骤初稿',
      { type: 'warning' },
    )
  } catch {
    return
  }
  generating.value = true
  try {
    detail.value = await generateWorkInstructionDraft(detail.value.id, genSteps.value)
    const mode = (detail.value as { ai_mode?: string }).ai_mode
    ElMessage.success(
      `已生成 ${detail.value.steps?.length || 0} 步` +
        (mode === 'cloud' ? '（云端AI已写说明）' : '（已自动写步骤说明草稿）'),
    )
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '生成失败')
  } finally {
    generating.value = false
  }
}

async function doAiFill() {
  if (!detail.value) return
  aiFilling.value = true
  try {
    const res = await aiFillWorkInstructionSteps(detail.value.id)
    detail.value = res
    ElMessage.success(
      res.ai_mode === 'cloud'
        ? `云端AI已填写 ${res.ai_filled || 0} 步说明`
        : `已用本地视觉草稿填写 ${res.ai_filled || 0} 步（配置视觉模型后可更准）`,
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : 'AI填写失败')
  } finally {
    aiFilling.value = false
  }
}

function touchStep(row: WorkInstructionStep) {
  if (!detail.value || !canEdit.value) return
  const sid = row.id
  const prev = stepSaveTimers.get(sid)
  if (prev) window.clearTimeout(prev)
  const t = window.setTimeout(() => {
    void upsertWorkInstructionStep(detail.value!.id, {
      id: row.id,
      step_no: row.step_no,
      start_sec: row.start_sec,
      end_sec: row.end_sec,
      step_label: row.step_label,
      step_desc: row.step_desc,
      key_action: row.key_action,
    }).catch((e) => ElMessage.error(e instanceof Error ? e.message : '步骤保存失败'))
  }, 450)
  stepSaveTimers.set(sid, t)
}

async function addStep() {
  if (!detail.value) return
  try {
    detail.value = await upsertWorkInstructionStep(detail.value.id, {
      step_label: '新步骤',
      step_desc: '',
      start_sec: 0,
      end_sec: 0,
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '添加失败')
  }
}

async function removeStep(row: WorkInstructionStep) {
  if (!detail.value) return
  try {
    await ElMessageBox.confirm(`删除步骤 ${row.step_no}？`, '删除', { type: 'warning' })
  } catch {
    return
  }
  try {
    detail.value = await deleteWorkInstructionStep(detail.value.id, row.id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  }
}

function pickStepImg(row: WorkInstructionStep, side: 'start' | 'end' | 'ref') {
  imgTarget.value = { stepId: row.id, side }
  imgRef.value?.click()
}

async function onImgPicked(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  const target = imgTarget.value
  input.value = ''
  if (!file || !target || !detail.value) return
  try {
    detail.value = await uploadWorkInstructionStepImage(detail.value.id, target.stepId, target.side, file)
    ElMessage.success('图片已更新')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '图片上传失败')
  }
}

async function onDelete(row: WorkInstruction) {
  try {
    await ElMessageBox.confirm(`删除「${row.title}」及全部步骤？`, '删除', { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteWorkInstruction(row.id)
    ElMessage.success('已删除')
    if (detail.value?.id === row.id) detailOpen.value = false
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  }
}

async function onExport(row: WorkInstruction) {
  try {
    const { blob, filename } = await exportWorkInstructionBlob(row.id)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  }
}

onMounted(() => {
  void load()
})
</script>

<style scoped>
.wi-detail {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.wi-toolbar {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.wi-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.muted {
  color: var(--erp-text-muted);
  font-size: 12px;
}
.wi-thumb-btn {
  border: none;
  padding: 0;
  background: transparent;
  cursor: zoom-in;
  line-height: 0;
}
.wi-thumb {
  width: 56px;
  height: 40px;
  object-fit: cover;
  border-radius: 2px;
  display: block;
}
</style>

<style>
.wi-preview-mask {
  position: fixed;
  inset: 0;
  z-index: 5000;
  background: rgba(0, 0, 0, 0.72);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.wi-preview-img {
  max-width: min(92vw, 1400px);
  max-height: 88vh;
  object-fit: contain;
  border-radius: 4px;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.45);
  background: #111;
}
.wi-preview-close {
  position: fixed;
  top: 18px;
  right: 24px;
  z-index: 5001;
  border: none;
  border-radius: 4px;
  padding: 8px 14px;
  cursor: pointer;
  background: #fff;
  color: #222;
  font-size: 14px;
}
</style>
