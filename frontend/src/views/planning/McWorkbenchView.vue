<template>
  <div class="erp-content erp-content--flush mc-page">
    <div class="mc-card">
      <div class="mc-toolbar">
        <div class="mc-title">
          <h2>MC 工作台</h2>
          <span class="mc-sub">看见欠料 → 跟料 → 重算锁料 → 关闭通知</span>
        </div>
        <div class="mc-actions">
          <el-input
            v-model="keyword"
            size="small"
            clearable
            placeholder="单号/客户/料号/工单/锁料号"
            style="width: 220px"
            @keyup.enter="reload"
          />
          <el-select v-model="statusFilter" size="small" style="width: 140px" @change="onFilterChange">
            <el-option label="待处理+跟进" value="active" />
            <el-option label="待处理" value="open" />
            <el-option label="跟进中" value="following" />
            <el-option label="仓库已齐料" value="kit_ready" />
            <el-option label="仅超期未关" value="overdue" />
            <el-option label="已关闭" value="closed" />
            <el-option label="全部" value="" />
          </el-select>
          <el-button size="small" :loading="loading" @click="reload">刷新</el-button>
          <el-button size="small" :disabled="!items.length" @click="exportList">导出</el-button>
          <el-button size="small" type="success" plain @click="goMaterial()">下一步：发料</el-button>
          <el-button size="small" type="primary" plain @click="goPool()">待排池</el-button>
          <el-button size="small" @click="goSchedule()">生产指挥台</el-button>
        </div>
      </div>

      <div class="mc-kpi" v-loading="kpiLoading">
        <div class="kpi-item" @click="setFilter('open')">
          <div class="kpi-label">待处理</div>
          <div class="kpi-val">{{ kpi?.open_count ?? '—' }}</div>
        </div>
        <div class="kpi-item" @click="setFilter('following')">
          <div class="kpi-label">跟进中</div>
          <div class="kpi-val">{{ kpi?.following_count ?? '—' }}</div>
        </div>
        <div class="kpi-item kpi-ok" @click="setFilter('kit_ready')">
          <div class="kpi-label">仓库已齐料</div>
          <div class="kpi-val">{{ kpi?.warehouse_ready_count ?? '—' }}</div>
        </div>
        <div class="kpi-item kpi-warn" @click="setFilter('overdue')">
          <div class="kpi-label">超期未关</div>
          <div class="kpi-val">{{ kpi?.overdue_count ?? '—' }}</div>
        </div>
        <div class="kpi-item muted-kpi" @click="setFilter('closed')">
          <div class="kpi-label">已关闭</div>
          <div class="kpi-val">{{ kpi?.closed_count ?? '—' }}</div>
        </div>
      </div>

      <div class="mc-body" v-loading="loading">
        <el-alert
          type="info"
          :closable="false"
          show-icon
          class="mc-tip"
          title="欠料也可下达。仓库入库过账后，缺料够了会自动标「仓库已齐料」；请点齐套重锁后关闭通知，再去发料。"
        />
        <el-table
          :data="items"
          size="small"
          border
          stripe
          height="100%"
          row-key="id"
          empty-text="暂无欠料通知"
          :row-class-name="rowClass"
          @expand-change="onExpand"
        >
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="expand-wrap" v-loading="detailLoadingId === row.id">
                <div class="expand-block">
                  <div class="expand-head">
                    <span>物料明细</span>
                    <el-button
                      size="small"
                      link
                      type="primary"
                      :loading="exportingId === row.id"
                      @click="exportShortageLines(row)"
                    >
                      导出明细
                    </el-button>
                  </div>
                  <el-table
                    v-if="(detailMap[row.id]?.shortage_lines || row.shortage_lines || []).length"
                    :data="detailMap[row.id]?.shortage_lines || row.shortage_lines || []"
                    size="small"
                    border
                    max-height="240"
                  >
                    <el-table-column prop="material_code" label="元件料号" width="130" show-overflow-tooltip />
                    <el-table-column prop="material_name" label="品名" min-width="120" show-overflow-tooltip />
                    <el-table-column prop="need_qty" label="需求" width="80" align="right" />
                    <el-table-column prop="available_qty" label="可用/已发" width="90" align="right" />
                    <el-table-column label="缺量" width="80" align="right">
                      <template #default="{ row: c }">
                        <span class="danger">{{ c.shortage_qty }}</span>
                      </template>
                    </el-table-column>
                    <el-table-column prop="stock_location_label" label="所在仓" min-width="140" show-overflow-tooltip />
                    <el-table-column prop="process" label="工序" width="80" show-overflow-tooltip />
                  </el-table>
                  <div v-else class="muted pad">暂无元件明细（可点「导出明细」拉取，或点齐套查看运算结果）</div>
                </div>
                <div class="expand-block">
                  <div class="expand-head">跟进履历</div>
                  <div v-if="(detailMap[row.id]?.events || row.events || []).length" class="event-list">
                    <div
                      v-for="(ev, idx) in (detailMap[row.id]?.events || row.events || []).slice().reverse()"
                      :key="idx"
                      class="event-row"
                    >
                      <span class="event-at">{{ ev.at }}</span>
                      <el-tag size="small" effect="plain">{{ actionLabel(ev.action) }}</el-tag>
                      <span class="event-by">{{ ev.by || '—' }}</span>
                      <span class="event-note">{{ ev.note || '' }}</span>
                    </div>
                  </div>
                  <div v-else class="muted pad">暂无履历</div>
                </div>
                <div class="expand-links">
                  <el-button size="small" link type="primary" @click="goPool(row)">待排池</el-button>
                  <el-button size="small" link type="primary" @click="goSchedule(row)">指挥台</el-button>
                  <el-button size="small" link type="primary" @click="goMaterial(row)">发料计划</el-button>
                  <el-button size="small" link type="primary" @click="goPurchase(row)">采购计划</el-button>
                </div>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="120" align="center">
            <template #default="{ row }">
              <div class="status-stack">
                <el-tag :type="statusTag(row.status)" size="small" effect="plain">{{ row.status_label }}</el-tag>
                <el-tag v-if="row.warehouse_ready && row.status !== 'closed'" type="success" size="small" effect="dark">
                  仓库已齐料
                </el-tag>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="交期" width="108">
            <template #default="{ row }">
              <span :class="{ 'due-late': row.overdue }">{{ row.due_date || '—' }}</span>
              <el-tag v-if="row.overdue" size="small" type="danger" effect="plain" style="margin-left: 4px">
                超期
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="下达时间" width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ row.released_at || row.created_at || '—' }}</template>
          </el-table-column>
          <el-table-column label="加工单" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.mo_no || '—' }}</template>
          </el-table-column>
          <el-table-column label="锁料单" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.lock_no || '—' }}</template>
          </el-table-column>
          <el-table-column label="客户" width="80" show-overflow-tooltip>
            <template #default="{ row }">{{ row.customer_code || row.customer_name || '—' }}</template>
          </el-table-column>
          <el-table-column label="订单" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.external_po_no || row.so_no || '—' }}</template>
          </el-table-column>
          <el-table-column label="料号" min-width="110" show-overflow-tooltip prop="material_code" />
          <el-table-column label="品名" min-width="120" show-overflow-tooltip prop="material_name" />
          <el-table-column label="数量" width="68" align="right" prop="order_qty" />
          <el-table-column label="缺料" width="72" align="right">
            <template #default="{ row }">
              <span v-if="row.warehouse_ready && row.status !== 'closed'" class="ready-ok">齐</span>
              <span v-else :class="{ danger: row.shortage_count > 0 }">{{ row.shortage_count || 0 }}</span>
            </template>
          </el-table-column>
          <el-table-column label="缺料摘要" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <span :class="{ 'ready-ok': row.warehouse_ready && row.status !== 'closed' }">
                {{ row.shortage_summary || '—' }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="下达人" width="80" show-overflow-tooltip prop="released_by" />
          <el-table-column v-if="canOps" label="操作" width="210" fixed="right" align="center">
            <template #default="{ row }">
              <el-button v-if="row.so_id" type="primary" link size="small" @click="openKit(row)">齐套</el-button>
              <el-button
                v-if="row.status === 'open'"
                type="warning"
                link
                size="small"
                :loading="actingId === row.id"
                @click="markFollowing(row)"
              >
                跟进
              </el-button>
              <el-button
                v-if="row.status !== 'closed'"
                type="success"
                link
                size="small"
                :loading="actingId === row.id"
                @click="markClosed(row)"
              >
                关闭
              </el-button>
              <el-button
                v-else
                type="info"
                link
                size="small"
                :loading="actingId === row.id"
                @click="reopen(row)"
              >
                重开
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <OrderKitDrawer
      v-model="kitOpen"
      :so-id="kitSoId"
      :so-no="kitSoNo"
      :so-line-ids="kitSoLineIds"
      @updated="reload"
    />
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { usePageReload } from '@/composables/usePageReload'
import OrderKitDrawer from '@/components/orders/OrderKitDrawer.vue'
import { downloadExcel } from '@/utils/exportExcel'
import {
  fetchMcShortageNoticeDetail,
  fetchMcShortageNotices,
  fetchMcWorkbenchKpi,
  fetchMcWorkbenchMeta,
  patchMcShortageNotice,
  type McShortageNotice,
  type McWorkbenchKpi,
} from '@/api/mcWorkbench'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
const { canOps } = usePagePerms('plan-mc-workbench')


const router = useRouter()
const loading = ref(false)
const kpiLoading = ref(false)
const actingId = ref(0)
const detailLoadingId = ref(0)
const exportingId = ref(0)
const keyword = ref('')
const statusFilter = ref('active')
const items = ref<McShortageNotice[]>([])
const kpi = ref<McWorkbenchKpi | null>(null)
const detailMap = ref<Record<number, McShortageNotice>>({})
const closeReasons = ref<string[]>(['已到料重锁', '特采', '取消', '外协', '其它'])

const kitOpen = ref(false)
const kitSoId = ref(0)
const kitSoNo = ref('')
const kitSoLineIds = ref<number[]>([])

function statusTag(st: string) {
  if (st === 'closed') return 'info'
  if (st === 'following') return 'warning'
  return 'danger'
}

function actionLabel(act: string) {
  const m: Record<string, string> = {
    release: '欠料下达',
    reopen_release: '再下达重开',
    follow: '跟进',
    close: '关闭',
    reopen: '重开',
    inbound_ready: '仓库已齐料',
    inbound_partial: '入库后仍欠',
  }
  return m[act] || act || '—'
}

function rowClass({ row }: { row: McShortageNotice }) {
  if (row.warehouse_ready && row.status !== 'closed') return 'row-ready'
  return row.overdue && row.status !== 'closed' ? 'row-overdue' : ''
}

function setFilter(st: string) {
  statusFilter.value = st
  void reload()
}

function onFilterChange() {
  void reload()
}

function qForRow(row?: McShortageNotice) {
  return String(row?.external_po_no || row?.so_no || row?.mo_no || '').trim()
}

function goPool(row?: McShortageNotice) {
  const q = qForRow(row)
  void router.push(q ? { path: '/planning/pmc-pool', query: { q } } : '/planning/pmc-pool')
}
function goSchedule(row?: McShortageNotice) {
  const q = qForRow(row)
  const query: Record<string, string> = {}
  if (q) query.q = q
  if (row?.so_id) query.so_id = String(row.so_id)
  void router.push(Object.keys(query).length ? { path: '/planning/pmc-schedule', query } : '/planning/pmc-schedule')
}
function goMaterial(row?: McShortageNotice) {
  const q = String(row?.mo_no || qForRow(row) || '').trim()
  const query: Record<string, string> = {}
  if (q) query.q = q
  if (row?.so_id) query.so_id = String(row.so_id)
  void router.push(Object.keys(query).length ? { path: '/warehouse/material', query } : '/warehouse/material')
}
function goPurchase(row?: McShortageNotice) {
  const q = String(row?.material_code || qForRow(row) || '').trim()
  void router.push(q ? { path: '/planning/purchase-plan', query: { q } } : '/planning/purchase-plan')
}

function openKit(row: McShortageNotice) {
  const sid = Number(row.so_id || 0)
  if (!sid) {
    ElMessage.warning('无销售订单，无法打开齐套')
    return
  }
  kitSoId.value = sid
  kitSoNo.value = String(row.external_po_no || row.so_no || '')
  const lid = Number(row.so_line_id || 0)
  kitSoLineIds.value = lid > 0 ? [lid] : []
  kitOpen.value = true
}

async function onExpand(row: McShortageNotice, expanded: McShortageNotice[]) {
  const open = expanded.some((r) => r.id === row.id)
  if (!open || detailMap.value[row.id]) return
  detailLoadingId.value = row.id
  try {
    detailMap.value[row.id] = await fetchMcShortageNoticeDetail(row.id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载明细失败')
  } finally {
    detailLoadingId.value = 0
  }
}

async function loadKpi() {
  kpiLoading.value = true
  try {
    kpi.value = await fetchMcWorkbenchKpi()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : 'KPI 加载失败')
  } finally {
    kpiLoading.value = false
  }
}

async function reload() {
  loading.value = true
  try {
    await loadKpi()
    const st = statusFilter.value
    const overdueOnly = st === 'overdue'
    const readyOnly = st === 'kit_ready'
    const res = await fetchMcShortageNotices({
      status: overdueOnly || readyOnly ? 'active' : st,
      q: keyword.value.trim(),
      overdue_only: overdueOnly,
      warehouse_ready_only: readyOnly,
      limit: 300,
    })
    items.value = res.items || []
    detailMap.value = {}
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

async function markFollowing(row: McShortageNotice) {
  let note = 'MC跟进中'
  try {
    const { value } = await ElMessageBox.prompt('跟进备注（可选）', '标记跟进', {
      confirmButtonText: '跟进',
      cancelButtonText: '取消',
      inputValue: note,
    })
    note = String(value || note).trim() || note
  } catch {
    return
  }
  actingId.value = row.id
  try {
    await patchMcShortageNotice(row.id, { status: 'following', note })
    ElMessage.success('已标记跟进')
    await reload()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '更新失败')
  } finally {
    actingId.value = 0
  }
}

async function markClosed(row: McShortageNotice) {
  const reasons = closeReasons.value.length ? closeReasons.value : ['已到料重锁', '特采', '取消', '外协', '其它']
  let reason = row.warehouse_ready ? '已到料重锁' : reasons[0]
  try {
    const { value } = await ElMessageBox.prompt(
      `关闭原因（必填）。可选：${reasons.join(' / ')}`,
      '关闭欠料通知',
      {
        confirmButtonText: '关闭',
        cancelButtonText: '取消',
        inputValue: reason,
        inputValidator: (v) => (!!String(v || '').trim() ? true : '请填写关闭原因'),
      },
    )
    reason = String(value || '').trim()
    if (!reason) return
  } catch {
    return
  }
  actingId.value = row.id
  try {
    await patchMcShortageNotice(row.id, { status: 'closed', close_reason: reason, note: reason })
    ElMessage.success('已关闭')
    await reload()
    await offerNextStep(
      router,
      NextStepPresets.afterMcClose({
        q: String(row.external_po_no || row.so_no || row.mo_no || '').trim(),
        so_id: row.so_id,
        mo_no: row.mo_no,
      }),
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '关闭失败')
  } finally {
    actingId.value = 0
  }
}

async function reopen(row: McShortageNotice) {
  actingId.value = row.id
  try {
    await patchMcShortageNotice(row.id, { status: 'open', note: '重开' })
    ElMessage.success('已重开')
    await reload()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '重开失败')
  } finally {
    actingId.value = 0
  }
}

function stampName(prefix: string) {
  const stamp = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${prefix}_${stamp.getFullYear()}${p(stamp.getMonth() + 1)}${p(stamp.getDate())}_${p(stamp.getHours())}${p(stamp.getMinutes())}`
}

async function ensureDetail(row: McShortageNotice) {
  if (detailMap.value[row.id]) return detailMap.value[row.id]
  const detail = await fetchMcShortageNoticeDetail(row.id)
  detailMap.value[row.id] = detail
  return detail
}

async function exportShortageLines(row: McShortageNotice) {
  exportingId.value = row.id
  try {
    const detail = await ensureDetail(row)
    const lines = detail.shortage_lines || row.shortage_lines || []
    if (!lines.length) {
      ElMessage.warning('本单暂无物料明细可导出')
      return
    }
    const so = String(row.external_po_no || row.so_no || '').trim() || '订单'
    const mo = String(row.mo_no || '').trim()
    const fg = String(row.material_code || '').trim()
    const name = stampName(`MC物料明细_${so}${mo ? `_${mo}` : ''}${fg ? `_${fg}` : ''}`)
    downloadExcel(
      name,
      ['订单', '加工单', '成品料号', '成品品名', '数量', '元件料号', '品名', '需求', '可用/已发', '缺量', '所在仓', '工序'],
      lines.map((c) => [
        so,
        mo,
        fg,
        row.material_name || '',
        row.order_qty,
        c.material_code,
        c.material_name,
        c.need_qty,
        c.available_qty,
        c.shortage_qty,
        c.stock_location_label || '',
        c.process || '',
      ]),
    )
    ElMessage.success(`已导出 ${lines.length} 行物料明细`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出明细失败')
  } finally {
    exportingId.value = 0
  }
}

function exportList() {
  if (!items.value.length) {
    ElMessage.warning('没有可导出的数据')
    return
  }
  const name = stampName('MC欠料通知')
  downloadExcel(
    name,
    [
      '状态',
      '交期',
      '超期',
      '下达时间',
      '加工单',
      '计划号',
      '锁料单',
      '客户',
      '订单',
      '料号',
      '品名',
      '数量',
      '缺料项',
      '缺料摘要',
      '下达人',
      '关闭原因',
    ],
    items.value.map((r) => [
      r.status_label,
      r.due_date,
      r.overdue ? '是' : '',
      r.released_at || r.created_at,
      r.mo_no,
      r.plan_no,
      r.lock_no,
      r.customer_code || r.customer_name,
      r.external_po_no || r.so_no,
      r.material_code,
      r.material_name,
      r.order_qty,
      r.shortage_count,
      r.shortage_summary,
      r.released_by,
      r.close_reason,
    ]),
  )
}

usePageReload(() => {
  void reload()
})
onMounted(async () => {
  try {
    const meta = await fetchMcWorkbenchMeta()
    if (meta.close_reasons?.length) closeReasons.value = meta.close_reasons
  } catch {
    /* ignore */
  }
  void reload()
})
</script>

<style scoped>
.mc-page {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: #f3f5f8;
  overflow: hidden;
}
.mc-card {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #fff;
  overflow: hidden;
}
.mc-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 14px;
  border-bottom: 1px solid var(--erp-border, #e5e7eb);
  background: #fafbfc;
  flex-shrink: 0;
}
.mc-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
}
.mc-title h2 {
  margin: 0;
  font-size: 17px;
  font-weight: 650;
}
.mc-sub {
  color: var(--erp-text-muted, #64748b);
  font-size: 12px;
}
.mc-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
.mc-kpi {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
  padding: 8px 14px;
  border-bottom: 1px solid var(--erp-border, #e5e7eb);
  flex-shrink: 0;
}
.kpi-item {
  min-width: 0;
  padding: 6px 10px;
  background: #f5f7fa;
  border-radius: 4px;
  cursor: pointer;
}
.kpi-item:hover {
  background: #e8eef7;
}
.kpi-warn {
  background: #fef0f0;
}
.kpi-ok {
  background: #f0f9eb;
}
.status-stack {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
}
.ready-ok {
  color: #67c23a;
  font-weight: 650;
}
.kpi-label {
  font-size: 11px;
  color: var(--erp-text-muted, #64748b);
}
.kpi-val {
  font-size: 18px;
  font-weight: 650;
  margin-top: 2px;
}
.muted-kpi .kpi-val {
  color: #64748b;
}
.mc-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 8px 14px 10px;
  overflow: hidden;
}
.mc-tip {
  margin-bottom: 8px;
  flex-shrink: 0;
}
.danger,
.due-late {
  color: #c45656;
  font-weight: 600;
}
.expand-wrap {
  padding: 8px 12px 12px;
  background: #fafbfc;
}
.expand-block {
  margin-bottom: 10px;
}
.expand-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-weight: 650;
  font-size: 13px;
  margin-bottom: 6px;
}
.expand-links {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.event-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 160px;
  overflow: auto;
}
.event-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  padding: 4px 0;
  border-bottom: 1px dashed #e5e7eb;
}
.event-at {
  color: #64748b;
  min-width: 140px;
}
.event-by {
  color: #334155;
}
.event-note {
  color: #64748b;
}
.pad {
  padding: 6px 0;
}
.muted {
  color: var(--erp-text-muted, #64748b);
  font-size: 12px;
}
:deep(.row-overdue) {
  --el-table-tr-bg-color: #fff5f5;
}
:deep(.row-ready) {
  --el-table-tr-bg-color: #f0f9eb;
}
@media (max-width: 1200px) {
  .mc-kpi {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
</style>
