<template>
  <div class="erp-content shop-supp-page">
    <div class="erp-page-card shop-supp-card">
      <div class="erp-page-toolbar">
        <div class="toolbar-left">
          <strong>车间申补</strong>
          <span class="muted">生产超损 / 维修坏料 · 一级主管 → 二级PMC/经理 → 推仓</span>
        </div>
        <div class="toolbar-right">
          <el-button type="primary" @click="openCreate">开申补单</el-button>
          <el-button @click="openL1Cfg">一级审核人</el-button>
          <el-button @click="openL2Cfg">二级审核人</el-button>
          <el-button :loading="loading" @click="reload">刷新</el-button>
        </div>
      </div>
      <div class="filters">
        <el-select v-model="filter.status" clearable placeholder="状态" style="width: 130px" @change="reload">
          <el-option label="待一级" value="draft" />
          <el-option label="待二级" value="l1_ok" />
          <el-option label="已推仓" value="audited" />
          <el-option label="已发出" value="received" />
          <el-option label="已入线边" value="confirmed" />
          <el-option label="已作废" value="void" />
        </el-select>
        <el-select v-model="filter.category" clearable placeholder="类别" style="width: 140px" @change="reload">
          <el-option v-for="c in categories" :key="c.code" :label="c.label" :value="c.code" />
        </el-select>
        <el-select v-model="filter.shop_segment" clearable placeholder="工段" style="width: 160px" @change="reload">
          <el-option v-for="s in segments" :key="s.code" :label="s.label" :value="s.code" />
        </el-select>
        <el-input
          v-model="filter.purchase_no"
          clearable
          placeholder="订单号"
          style="width: 160px"
          @keyup.enter="reload"
        />
      </div>
      <div class="table-wrap">
        <el-table
          v-loading="loading"
          :data="items"
          border
          size="small"
          height="100%"
          style="width: 100%"
          :row-class-name="rowClassName"
        >
          <el-table-column prop="doc_no" label="单号" min-width="130" />
          <el-table-column prop="status_label" label="状态" min-width="140" show-overflow-tooltip />
          <el-table-column prop="supplement_category_label" label="类别" min-width="110" />
          <el-table-column prop="shop_segment_label" label="工段" min-width="110" />
          <el-table-column prop="mo_no" label="加工单" min-width="120" show-overflow-tooltip />
          <el-table-column prop="source_so_no" label="订单" min-width="120" show-overflow-tooltip />
          <el-table-column prop="created_by" label="制单" width="90" />
          <el-table-column prop="l1_by" label="一级" width="90" />
          <el-table-column prop="l2_by" label="二级" width="90" />
          <el-table-column v-if="canOps" label="操作" width="380" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openDetail(row)">明细</el-button>
              <el-button v-if="row.status === 'draft'" link type="primary" @click="onL1(row)">一级审</el-button>
              <el-button v-if="row.status === 'l1_ok'" link type="success" @click="onL2(row)">二级推仓</el-button>
              <el-button v-if="row.status === 'l1_ok' || row.status === 'draft'" link @click="onReject(row)">
                退回
              </el-button>
              <el-button
                v-if="row.status === 'draft' || row.status === 'l1_ok' || row.status === 'audited'"
                link
                type="danger"
                @click="onVoid(row)"
              >
                作废
              </el-button>
              <el-button link @click="onPrint(row)">打印</el-button>
              <el-button link @click="onCsv(row)">下载</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <el-drawer
      v-model="detailVisible"
      size="72%"
      destroy-on-close
      append-to-body
      class="shop-supp-detail-drawer"
    >
      <template #header>
        <span>申补明细 {{ detail?.doc_no || '' }}</span>
      </template>
      <template v-if="detail">
        <div class="detail-meta">
          <div class="detail-grid">
            <div><span class="k">状态</span>{{ detail.status_label || detail.status }}</div>
            <div><span class="k">类别</span>{{ detail.supplement_category_label || '—' }}</div>
            <div><span class="k">工段</span>{{ detail.shop_segment_label || '—' }}</div>
            <div><span class="k">加工单</span>{{ detail.mo_no || '—' }}</div>
            <div><span class="k">订单</span>{{ detail.source_so_no || '—' }}</div>
            <div><span class="k">制单</span>{{ detail.created_by || '—' }}</div>
            <div><span class="k">一级</span>{{ detail.l1_by || '—' }}</div>
            <div><span class="k">二级</span>{{ detail.l2_by || '—' }}</div>
          </div>
          <div v-if="detail.remark" class="detail-remark">备注：{{ detail.remark }}</div>
        </div>
        <el-table :data="detail.lines || []" border size="small" style="width: 100%" table-layout="auto">
          <el-table-column prop="material_code" label="料号" min-width="140" />
          <el-table-column prop="material_name" label="名称" min-width="160" show-overflow-tooltip />
          <el-table-column prop="qty" label="数量" width="88" align="right" />
          <el-table-column prop="unit" label="单位" width="72" />
          <el-table-column prop="remark" label="位号/备注" min-width="220" show-overflow-tooltip />
        </el-table>
        <div class="detail-acts">
          <el-button v-if="detail.status === 'draft'" type="primary" @click="onL1(detail)">一级审</el-button>
          <el-button v-if="detail.status === 'l1_ok'" type="success" @click="onL2(detail)">二级推仓</el-button>
          <el-button
            v-if="detail.status === 'draft' || detail.status === 'l1_ok' || detail.status === 'audited'"
            type="danger"
            plain
            @click="onVoid(detail)"
          >
            作废
          </el-button>
          <el-button @click="onPrint(detail)">打印</el-button>
          <el-button @click="onCsv(detail)">下载</el-button>
        </div>
      </template>
    </el-drawer>

    <el-dialog v-model="createVisible" title="开车间申补单" width="720px" destroy-on-close>
      <el-form label-position="top">
        <el-form-item label="类别" required>
          <el-radio-group v-model="form.category">
            <el-radio v-for="c in categories" :key="c.code" :value="c.code">{{ c.label }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="工段" required>
          <el-select v-model="form.shop_segment" style="width: 100%">
            <el-option v-for="s in segments" :key="s.code" :label="s.label" :value="s.code" />
          </el-select>
        </el-form-item>
        <div class="row2">
          <el-form-item label="订单号" :required="form.category === 'loss'">
            <el-input v-model="form.purchase_no" placeholder="销售/进度订单号" />
          </el-form-item>
          <el-form-item label="维修单ID" :required="form.category === 'repair_fail'">
            <el-input-number v-model="form.ticket_id" :min="0" controls-position="right" style="width: 100%" />
          </el-form-item>
        </div>
        <el-form-item label="料号行" required>
          <div v-for="(ln, i) in form.lines" :key="i" class="line-row">
            <el-input v-model="ln.material_code" placeholder="料号" style="width: 140px" />
            <el-input v-model="ln.material_name" placeholder="名称" style="width: 140px" />
            <el-input v-model="ln.refdes" placeholder="位号" style="width: 80px" />
            <el-input-number v-model="ln.qty" :min="0.001" :step="1" controls-position="right" />
            <el-button link type="danger" @click="form.lines.splice(i, 1)">删</el-button>
          </div>
          <el-button size="small" @click="form.lines.push({ material_code: '', material_name: '', refdes: '', qty: 1 })">
            加行
          </el-button>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onCreate">提交制单</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="l1Visible" title="一级审核（角色 + 点名）" width="520px">
      <p class="muted">按角色推给该角色全部活跃账号；点名账号额外推送。任一人一级通过即可。</p>
      <div class="cfg-block">
        <div class="cfg-label">推送角色</div>
        <el-select v-model="l1Roles" multiple filterable placeholder="选择角色" style="width: 100%">
          <el-option v-for="r in roleOptions" :key="r.code" :label="r.label" :value="r.code" />
        </el-select>
      </div>
      <div class="cfg-block">
        <div class="cfg-label">额外点名账号</div>
        <el-select
          v-model="l1Users"
          multiple
          filterable
          allow-create
          default-first-option
          placeholder="输入工号/账号回车添加"
          style="width: 100%"
        />
      </div>
      <template #footer>
        <el-button @click="l1Visible = false">取消</el-button>
        <el-button type="primary" :loading="l1Saving" @click="onSaveL1">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="l2Visible" title="二级审核（角色 + 点名）" width="520px">
      <p class="muted">默认 PMC 角色；可再点名经理账号。任一人二级通过即推仓。</p>
      <div class="cfg-block">
        <div class="cfg-label">推送角色</div>
        <el-select v-model="l2Roles" multiple filterable placeholder="选择角色" style="width: 100%">
          <el-option v-for="r in roleOptions" :key="r.code" :label="r.label" :value="r.code" />
        </el-select>
      </div>
      <div class="cfg-block">
        <div class="cfg-label">额外点名账号</div>
        <el-select
          v-model="l2Users"
          multiple
          filterable
          allow-create
          default-first-option
          placeholder="输入工号/账号回车添加"
          style="width: 100%"
        />
      </div>
      <template #footer>
        <el-button @click="l2Visible = false">取消</el-button>
        <el-button type="primary" :loading="l2Saving" @click="onSaveL2">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
  auditShopSuppL1,
  auditShopSuppL2,
  createShopSupplement,
  fetchShopSuppMeta,
  fetchShopSupplements,
  rejectShopSupp,
  saveL1Approvers,
  saveL2Approvers,
  shopSuppCsvUrl,
  shopSuppPrintUrl,
  voidShopSupp,
  type ShopSupplementDoc,
} from '@/api/shopSupplement'
import { emitEmsDataChanged } from '@/composables/useEmsDataSync'
const { canOps } = usePagePerms('prd-shop-supp')


const route = useRoute()
const router = useRouter()
const loading = ref(false)
const saving = ref(false)
const l1Saving = ref(false)
const l2Saving = ref(false)
const items = ref<ShopSupplementDoc[]>([])
const categories = ref<{ code: string; label: string }[]>([])
const segments = ref<{ code: string; label: string; mount: string }[]>([])
const filter = reactive({ status: '', category: '', shop_segment: '', purchase_no: '' })
const createVisible = ref(false)
const detailVisible = ref(false)
const detail = ref<ShopSupplementDoc | null>(null)
const l1Visible = ref(false)
const l2Visible = ref(false)
const roleOptions = ref<{ code: string; label: string }[]>([])
const l1Roles = ref<string[]>([])
const l2Roles = ref<string[]>([])
const l1Users = ref<string[]>([])
const l2Users = ref<string[]>([])
const highlightDocId = ref(0)

function openDetail(row: ShopSupplementDoc) {
  detail.value = row
  detailVisible.value = true
  highlightDocId.value = row.id
}
const form = reactive({
  category: 'loss',
  shop_segment: 'assy_loss',
  purchase_no: '',
  ticket_id: 0,
  remark: '',
  lines: [{ material_code: '', material_name: '', refdes: '', qty: 1 }],
})

function rowClassName({ row }: { row: ShopSupplementDoc }) {
  return highlightDocId.value && row.id === highlightDocId.value ? 'row-hl' : ''
}

async function reload() {
  loading.value = true
  try {
    const res = await fetchShopSupplements({
      status: filter.status || undefined,
      category: filter.category || undefined,
      shop_segment: filter.shop_segment || undefined,
      purchase_no: filter.purchase_no || undefined,
      limit: 300,
    })
    items.value = res.items || []
    if (highlightDocId.value) {
      const hit = items.value.find((x) => x.id === highlightDocId.value)
      if (hit && detailVisible.value) detail.value = hit
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

function openCreate() {
  form.category = 'loss'
  form.shop_segment = segments.value[0]?.code || 'assy_loss'
  form.purchase_no = ''
  form.ticket_id = 0
  form.remark = ''
  form.lines = [{ material_code: '', material_name: '', refdes: '', qty: 1 }]
  createVisible.value = true
}

async function onCreate() {
  saving.value = true
  try {
    await createShopSupplement({
      category: form.category,
      shop_segment: form.shop_segment,
      purchase_no: form.purchase_no,
      ticket_id: form.category === 'repair_fail' ? form.ticket_id : 0,
      remark: form.remark,
      lines: form.lines,
    })
    ElMessage.success('已制单，待一级审核')
    createVisible.value = false
    emitEmsDataChanged({ source: 'shop-supp' })
    await reload()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '制单失败')
  } finally {
    saving.value = false
  }
}

async function onL1(row: ShopSupplementDoc) {
  try {
    await ElMessageBox.confirm(`一级审核 ${row.doc_no}？`, '部门主管审核')
    await auditShopSuppL1(row.id)
    ElMessage.success('一级已通过，已推二级待办')
    emitEmsDataChanged({ source: 'shop-supp' })
    await reload()
  } catch (e) {
    if (e === 'cancel') return
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  }
}

async function onL2(row: ShopSupplementDoc) {
  try {
    await ElMessageBox.confirm(`二级审核并推仓 ${row.doc_no}？`, 'PMC/经理审核')
    await auditShopSuppL2(row.id)
    ElMessage.success('已推仓，仓库可发料')
    emitEmsDataChanged({ source: 'shop-supp' })
    await reload()
    await offerNextStep(
      router,
      NextStepPresets.afterShopSupplementL2({
        q: row.doc_no || row.source_so_no || row.mo_no || undefined,
      }),
    )
  } catch (e) {
    if (e === 'cancel') return
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  }
}

async function onReject(row: ShopSupplementDoc) {
  try {
    const { value } = await ElMessageBox.prompt('退回原因（可选）', '退回草稿')
    await rejectShopSupp(row.id, value || '')
    ElMessage.success('已退回草稿')
    emitEmsDataChanged({ source: 'shop-supp' })
    await reload()
  } catch (e) {
    if (e === 'cancel') return
    ElMessage.error(e instanceof Error ? e.message : '退回失败')
  }
}

async function onVoid(row: ShopSupplementDoc) {
  try {
    const { value } = await ElMessageBox.prompt('作废原因（可选）', `作废 ${row.doc_no}`)
    await voidShopSupp(row.id, value || '')
    ElMessage.success('已作废')
    if (detail.value?.id === row.id) {
      detailVisible.value = false
      detail.value = null
    }
    emitEmsDataChanged({ source: 'shop-supp' })
    await reload()
  } catch (e) {
    if (e === 'cancel') return
    ElMessage.error(e instanceof Error ? e.message : '作废失败')
  }
}

async function authBlob(url: string, filename?: string) {
  const token = localStorage.getItem('ems_auth_token') || ''
  const res = await fetch(url, {
    headers: token ? { 'X-Auth-Token': token } : {},
    cache: 'no-store',
  })
  if (!res.ok) throw new Error('下载失败')
  const blob = await res.blob()
  const objectUrl = URL.createObjectURL(blob)
  if (filename) {
    const a = document.createElement('a')
    a.href = objectUrl
    a.download = filename
    a.click()
  } else {
    window.open(objectUrl, '_blank')
  }
  setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000)
}

async function onPrint(row: ShopSupplementDoc) {
  try {
    await authBlob(shopSuppPrintUrl(row.id))
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '打开打印失败')
  }
}

async function onCsv(row: ShopSupplementDoc) {
  try {
    await authBlob(shopSuppCsvUrl(row.id), `车间申补_${row.doc_no || row.id}.csv`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下载失败')
  }
}

function openL1Cfg() {
  l1Visible.value = true
}

function openL2Cfg() {
  l2Visible.value = true
}

async function onSaveL1() {
  l1Saving.value = true
  try {
    const res = await saveL1Approvers({ roles: l1Roles.value, usernames: l1Users.value })
    l1Roles.value = res.roles || []
    l1Users.value = res.usernames || []
    ElMessage.success('已保存一级审核配置')
    l1Visible.value = false
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    l1Saving.value = false
  }
}

async function onSaveL2() {
  l2Saving.value = true
  try {
    const res = await saveL2Approvers({ roles: l2Roles.value, usernames: l2Users.value })
    l2Roles.value = res.roles || []
    l2Users.value = res.usernames || []
    ElMessage.success('已保存二级审核配置')
    l2Visible.value = false
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    l2Saving.value = false
  }
}

async function focusDocFromQuery() {
  const qid = Number(route.query.doc_id || 0)
  if (qid <= 0) return
  highlightDocId.value = qid
  await reload()
  const hit = items.value.find((x) => x.id === qid)
  if (hit) openDetail(hit)
}

watch(
  () => route.query.doc_id,
  () => {
    void focusDocFromQuery()
  },
)

onMounted(async () => {
  try {
    const meta = await fetchShopSuppMeta()
    categories.value = meta.categories || []
    segments.value = meta.segments || []
    roleOptions.value = meta.role_options || []
    l1Roles.value = meta.l1_config?.roles || []
    l1Users.value = meta.l1_config?.usernames || meta.l1_approvers || []
    l2Roles.value = meta.l2_config?.roles || []
    l2Users.value = meta.l2_config?.usernames || meta.l2_approvers || []
  } catch {
    /* ignore */
  }
  await reload()
  await focusDocFromQuery()
})
</script>

<style scoped>
.shop-supp-page {
  height: 100%;
  max-height: var(--ems-content-h);
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.shop-supp-card {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.erp-page-toolbar {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: center;
  margin-bottom: 12px;
  flex: 0 0 auto;
}
.toolbar-left {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.toolbar-right {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 0 14px 12px;
  flex: 0 0 auto;
}
.table-wrap {
  flex: 1;
  min-height: 0;
  width: 100%;
  padding: 0 14px 14px;
  box-sizing: border-box;
}
.muted {
  color: #94a3b8;
  font-size: 12px;
}
.row2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.line-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
  align-items: center;
}
:deep(.row-hl) > td {
  background: #eff6ff !important;
}
.cfg-block {
  margin-bottom: 14px;
}
.cfg-label {
  font-size: 13px;
  color: #334155;
  margin-bottom: 6px;
}
.detail-meta {
  font-size: 13px;
  color: #334155;
  margin-bottom: 14px;
}
.detail-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px 16px;
  margin-bottom: 10px;
}
.detail-grid .k {
  display: inline-block;
  min-width: 3em;
  margin-right: 6px;
  color: #94a3b8;
}
.detail-remark {
  color: #64748b;
  word-break: break-all;
  line-height: 1.5;
}
.detail-acts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 16px;
}
@media (max-width: 1100px) {
  .detail-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>

<style>
/* append-to-body 抽屉：保证宽屏可读 */
.shop-supp-detail-drawer.el-drawer.rtl {
  min-width: 720px;
  max-width: 1100px;
}
</style>
