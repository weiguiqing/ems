<template>
  <div class="erp-content">
    <div class="erp-page-card mp-page">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">物料进度</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            跟<strong>生产指挥台</strong>同一套节拍备料调拨：库存不够先入库 → 齐套 → 锁料 → SMT/DIP/组装调拨。车间领用在「订单进度」。
          </p>
        </div>
        <div class="mp-actions">
          <el-button size="small" :loading="recalcLoading" @click="onRecalcKit">重算齐套</el-button>
          <el-button size="small" :loading="loading" @click="load">刷新</el-button>
        </div>
      </div>
      <div class="erp-page-body">
        <el-alert
          v-if="beatAlertOpenMo > 0"
          type="warning"
          :closable="false"
          show-icon
          class="mp-beat-alert"
          :title="`指挥台今日优先：${beatAlertOpenMo} 单仍待发/待调拨（共 ${beatAlertOpenDoc} 张单），请按节拍优先跟`"
        >
          <template #default>
            <el-button size="small" type="warning" plain @click="goIssueToday">去发料计划</el-button>
          </template>
        </el-alert>
        <div class="mp-filters">
          <el-input
            v-model="filters.keyword"
            clearable
            size="small"
            placeholder="销售单 / 料号 / 客户"
            style="width: 200px"
            @keyup.enter="onSearch"
          />
          <el-select v-model="filters.workorder_filter" size="small" style="width: 120px" @change="onSearch">
            <el-option label="已下达" value="has" />
            <el-option label="未下达" value="missing" />
            <el-option label="全部" value="all" />
          </el-select>
          <el-select v-model="filters.stuck" size="small" style="width: 130px" @change="onSearch">
            <el-option label="全部卡点" value="all" />
            <el-option label="未齐备" value="open" />
            <el-option label="待入库" value="inbound" />
            <el-option label="待齐套" value="kit" />
            <el-option label="待锁料" value="lock" />
            <el-option label="SMT" value="smt" />
            <el-option label="DIP" value="dip" />
            <el-option label="组装" value="assy" />
            <el-option label="已齐备" value="done" />
          </el-select>
          <el-select v-model="filters.beat" size="small" style="width: 140px" @change="onSearch">
            <el-option label="指挥台节拍" value="command" />
            <el-option label="今日优先" value="today" />
            <el-option label="按下达时间" value="released" />
          </el-select>
          <el-button type="primary" size="small" @click="onSearch">查询</el-button>
          <el-button size="small" @click="onReset">重置</el-button>
          <el-tag v-if="beatTodayOnPage" type="danger" size="small" effect="plain">
            本页今日优先 {{ beatTodayOnPage }}
          </el-tag>
          <el-tag v-if="beatPlannedOnPage" type="success" size="small" effect="plain">
            本页已排 {{ beatPlannedOnPage }}
          </el-tag>
          <el-button size="small" link type="primary" @click="goInbound">物料入库</el-button>
          <el-button size="small" link type="primary" @click="goIssuePlan">发料计划</el-button>
          <el-button size="small" link type="primary" @click="goOrders()">订单进度</el-button>
        </div>

        <el-table
          v-loading="loading"
          :data="rows"
          border
          stripe
          size="small"
          height="calc(100vh - 260px)"
          :row-class-name="beatRowClass"
        >
          <el-table-column type="index" label="序号" width="56" align="center" :index="indexOf" />
          <el-table-column label="节拍" width="120" align="center" fixed>
            <template #default="{ row }">
              <el-tag
                v-if="row.pmc_beat_label"
                :type="beatTagType(row)"
                size="small"
                :effect="Number(row.pmc_beat_plan_today || 0) > 0 ? 'dark' : 'plain'"
              >
                {{ beatText(row) }}
              </el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="下达时间" width="160" show-overflow-tooltip>
            <template #default="{ row }">{{ fmtReleasedAt(row.released_at) }}</template>
          </el-table-column>
          <el-table-column label="销售单" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">
              <SelectableDocLink :text="row.purchase_no || ''" @activate="goSo(row)" />
            </template>
          </el-table-column>
          <el-table-column label="客户" width="88" show-overflow-tooltip>
            <template #default="{ row }">{{ row.customer_code || row.customer_name || '—' }}</template>
          </el-table-column>
          <el-table-column prop="product_goods_no" label="料号" min-width="120" show-overflow-tooltip />
          <el-table-column prop="product_goods_name" label="品名" min-width="120" show-overflow-tooltip />
          <el-table-column label="数量" width="72" align="right">
            <template #default="{ row }">{{ row.batch_pur_qty || 0 }}</template>
          </el-table-column>
          <el-table-column label="卡点" width="120" align="center" fixed>
            <template #default="{ row }">
              <el-tag :type="stuckTag(row.material_stuck)" size="small" effect="plain">
                {{ row.material_stuck_label || '—' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="入库" width="96" align="center">
            <template #default="{ row }">
              <el-button link :type="hubLinkType(row)" @click="goInboundSo(row)">
                {{ row.inbound_hub_status_label || '—' }}
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="齐套" width="88" align="center">
            <template #default="{ row }">
              <el-button link :type="kitLinkType(row)" @click="onKitClick(row)">
                {{ row.mc_kit_status_label || '未运算' }}
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="锁料" width="88" align="center">
            <template #default="{ row }">
              <el-tag :type="lockTag(row)" size="small" effect="plain">
                {{ row.material_lock_status_label || '未锁' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="SMT" width="96" align="center">
            <template #default="{ row }">
              <el-button
                link
                :type="pickLinkType(row.pick_smt)"
                :loading="pickActingKey === actingId(row, 'SMT')"
                @click="onPickClick(row, 'SMT')"
              >
                {{ pickLabel(row, 'SMT') }}
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="DIP" width="96" align="center">
            <template #default="{ row }">
              <el-button
                link
                :type="pickLinkType(row.pick_dip)"
                :loading="pickActingKey === actingId(row, 'DIP')"
                @click="onPickClick(row, 'DIP')"
              >
                {{ pickLabel(row, 'DIP') }}
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="组装" width="96" align="center">
            <template #default="{ row }">
              <el-button
                link
                :type="pickLinkType(row.pick_assy)"
                :loading="pickActingKey === actingId(row, 'ASSY')"
                @click="onPickClick(row, 'ASSY')"
              >
                {{ pickLabel(row, 'ASSY') }}
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="加工单" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.mo_no || '—' }}</template>
          </el-table-column>
        </el-table>

        <div class="mp-pager">
          <el-pagination
            v-model:current-page="page"
            v-model:page-size="pageSize"
            :total="total"
            :page-sizes="[30, 50, 100]"
            layout="total, sizes, prev, pager, next"
            small
            @current-change="load"
            @size-change="onSearch"
          />
        </div>
      </div>
    </div>

    <el-dialog
      v-model="pickOpen"
      :title="pickDialogTitle"
      width="920px"
      destroy-on-close
      @closed="onPickDialogClosed"
    >
      <p v-if="pickHint" class="mp-pick-hint">{{ pickHint }}</p>
      <ScanWarehousePickPanel
        v-if="pickOpen"
        :mount-group="pickGroup"
        :wo-id="pickWoId"
        :wo-barcode="pickWoBarcode"
        :doc-id="pickDocIdRef"
        :auto-open="true"
        @completed="onPickCompleted"
      />
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import ScanWarehousePickPanel from '@/components/scan/ScanWarehousePickPanel.vue'
import SelectableDocLink from '@/components/SelectableDocLink.vue'
import {
  fetchMaterialProgress,
  recalcMaterialProgressKit,
  type MaterialProgressRow,
} from '@/api/materialProgress'
import { fetchPmcBeatAlerts } from '@/api/planning'
import { prepareChainPick } from '@/api/production'
import { useTabsStore } from '@/stores/tabs'
import { fmtDateTimeLocal } from '@/utils/format'

const router = useRouter()
const route = useRoute()
const tabs = useTabsStore()

const loading = ref(false)
const recalcLoading = ref(false)
const rows = ref<MaterialProgressRow[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(50)
const beatAlertOpenMo = ref(0)
const beatAlertOpenDoc = ref(0)
const filters = reactive({
  keyword: '',
  workorder_filter: 'has',
  stuck: 'open',
  completed: 'incomplete',
  beat: 'command',
})

function goIssueToday() {
  void router.push({ path: '/warehouse/material', query: { beat: 'today' } })
}

async function loadBeatAlert() {
  try {
    const s = await fetchPmcBeatAlerts()
    beatAlertOpenMo.value = Number(s.today_open_mo_count || 0)
    beatAlertOpenDoc.value = Number(s.open_doc_count || 0)
  } catch {
    beatAlertOpenMo.value = 0
    beatAlertOpenDoc.value = 0
  }
}

function beatRankNo(row: MaterialProgressRow) {
  const r = Number(row.pmc_beat_rank ?? 10_000_000)
  return r < 10_000_000 ? r + 1 : 0
}

function beatText(row: MaterialProgressRow) {
  const n = beatRankNo(row)
  const lab = row.pmc_beat_label || ''
  if (n > 0 && lab) return `#${n} ${lab}`
  return lab || '—'
}

function beatTagType(row: MaterialProgressRow) {
  if (Number(row.pmc_beat_plan_today || 0) > 0) return 'danger'
  if (row.pmc_beat_planned) return 'success'
  return 'info'
}

function beatRowClass({ row }: { row: MaterialProgressRow }) {
  if (Number(row.pmc_beat_plan_today || 0) > 0) return 'row-beat-today'
  if (row.pmc_beat_planned) return 'row-beat-planned'
  return ''
}

function beatHintPrefix(row: MaterialProgressRow) {
  const t = beatText(row)
  if (!t || t === '—') return ''
  const line = (row.pmc_beat_line_no || '').trim()
  return line ? `【指挥台 ${t} · ${line}】` : `【指挥台 ${t}】`
}

const pickOpen = ref(false)
const pickActingKey = ref('')
const pickGroup = ref<'SMT' | 'DIP' | 'ASSY'>('SMT')
const pickWoId = ref(0)
const pickWoBarcode = ref('')
const pickDocIdRef = ref(0)
const pickHint = ref('')
const pickDialogTitle = computed(() => {
  const g = pickGroup.value === 'ASSY' ? '组装' : pickGroup.value
  return `${g}调拨入线边`
})
const beatTodayOnPage = computed(
  () => rows.value.filter((r) => Number(r.pmc_beat_plan_today || 0) > 0).length,
)
const beatPlannedOnPage = computed(
  () => rows.value.filter((r) => r.pmc_beat_planned).length,
)

function indexOf(i: number) {
  return (page.value - 1) * pageSize.value + i + 1
}

function fmtReleasedAt(v?: string | null) {
  const s = String(v || '').trim()
  if (!s) return '—'
  // 仅日期时原样；含时分用本地北京时间
  if (s.length <= 10) return s.slice(0, 10)
  return fmtDateTimeLocal(s)
}

function stuckTag(code?: string) {
  if (code === 'done') return 'success'
  if (code === 'inbound' || code === 'kit') return 'warning'
  if (code === 'smt' || code === 'dip' || code === 'assy') return 'danger'
  return 'info'
}

function hubLinkType(row: MaterialProgressRow) {
  // 入库列只作入口：欠料强调「去入库」
  if ((row.material_stuck || '') === 'inbound' || row.inbound_hub_status === 'need') return 'warning'
  return 'primary'
}

function kitLinkType(row: MaterialProgressRow) {
  const st = (row.mc_kit_status || '').trim()
  if (st === 'ready') return 'success'
  if (st === 'partial') return 'warning'
  if (st === 'shortage' || st === 'short') return 'danger'
  return 'info'
}

function lockTag(row: MaterialProgressRow) {
  const st = (row.material_lock_status || '').trim().toLowerCase()
  if (st === 'locked' || st === 'active' || st === 'soft') return 'success'
  return 'info'
}

function pickLinkType(status?: string | null) {
  if (status === 'issued') return 'success'
  if (status === 'ready') return 'warning'
  if (status === 'partial') return 'warning'
  return 'danger'
}

function pickStatusOf(row: MaterialProgressRow, group: 'SMT' | 'DIP' | 'ASSY') {
  if (group === 'DIP') return row.pick_dip
  if (group === 'ASSY') return row.pick_assy
  return row.pick_smt
}

function pickLabel(row: MaterialProgressRow, group: 'SMT' | 'DIP' | 'ASSY') {
  const st = (pickStatusOf(row, group) || '').trim()
  const raw =
    group === 'DIP' ? row.pick_dip_label : group === 'ASSY' ? row.pick_assy_label : row.pick_smt_label
  const lab = (raw || '').trim()
  const labOk = !!lab && lab !== '—'
  // 空状态 = 本单无此工艺段，直接「—」，勿因有加工单误显示「调拨」
  if (!st) return '—'
  if (st === 'open') return '调拨'
  if (st === 'partial') return labOk ? lab : '调拨中'
  if (st === 'ready') return '待领用'
  if (st === 'issued') return labOk ? lab : '已领用'
  return labOk ? lab : '—'
}

function pickDocId(row: MaterialProgressRow, group: 'SMT' | 'DIP' | 'ASSY') {
  if (group === 'DIP') return Number(row.pick_dip_doc_id || 0)
  if (group === 'ASSY') return Number(row.pick_assy_doc_id || 0)
  return Number(row.pick_smt_doc_id || 0)
}

function actingId(row: MaterialProgressRow, group: string) {
  return `${row.line_key || row.id}:${group}`
}

function canOpenPick(row: MaterialProgressRow) {
  return Number(row.mo_id || 0) > 0 || !!(row.mo_no || '').trim()
}

function shortageSoIds(list: MaterialProgressRow[]) {
  const ids = new Set<number>()
  for (const row of list || []) {
    const st = (row.mc_kit_status || '').trim().toLowerCase()
    const lab = (row.mc_kit_status_label || '').trim()
    if (st === 'shortage' || st === 'short' || st === 'partial' || lab.includes('欠料') || lab.includes('部分齐')) {
      const sid = Number(row.so_id || 0)
      if (sid > 0) ids.add(sid)
    }
  }
  return [...ids]
}

async function fetchPage() {
  const soId = Number(route.query.so_id || 0) || undefined
  const res = await fetchMaterialProgress({
    keyword: filters.keyword.trim() || undefined,
    workorder_filter: filters.workorder_filter,
    stuck: filters.stuck,
    completed: filters.completed,
    beat: filters.beat,
    so_id: soId,
    page: page.value,
    page_size: pageSize.value,
  })
  rows.value = res.items || []
  total.value = Number(res.total || 0)
}

async function load() {
  loading.value = true
  try {
    // 打开只拉列表；齐套重算改由入库过账触发，需要时点「重算齐套」
    await Promise.all([fetchPage(), loadBeatAlert()])
    const needPick = rows.value.filter(
      (r) =>
        Number(r.pmc_beat_plan_today || 0) > 0 &&
        ['smt', 'dip', 'assy', 'lock', 'kit', 'inbound'].includes(
          String(r.material_stuck || '').toLowerCase(),
        ),
    ).length
    if (needPick > 0) {
      ElMessage.info(`指挥台今日优先：本页 ${needPick} 单仍卡在入库/齐套/调拨，请优先跟`)
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '加载物料进度失败')
  } finally {
    loading.value = false
  }
}

async function onRecalcKit() {
  const ids = shortageSoIds(rows.value)
  recalcLoading.value = true
  try {
    const r = await recalcMaterialProgressKit(ids)
    const n = Number(r?.kit?.lock_updated || 0)
    ElMessage.success(n > 0 ? `已重算 ${n} 张锁单齐套` : '齐套已按当前库存刷新')
    loading.value = true
    try {
      await fetchPage()
    } finally {
      loading.value = false
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '重算齐套失败')
  } finally {
    recalcLoading.value = false
  }
}

function onSearch() {
  page.value = 1
  void load()
}

function onReset() {
  filters.keyword = ''
  filters.workorder_filter = 'has'
  filters.stuck = 'open'
  filters.completed = 'incomplete'
  filters.beat = 'command'
  onSearch()
}

function openTab(path: string, title: string) {
  tabs.openTab(path, title)
  void router.push(path)
}

function goInbound() {
  openTab('/warehouse/material-inbounds', '物料入库')
}

function goIssuePlan(row?: MaterialProgressRow) {
  if (!row) {
    openTab('/warehouse/material', '发料计划')
    return
  }
  const sid = Number(row.so_id || 0)
  const q = String(row.purchase_no || '').trim()
  const parts = [sid ? `so_id=${sid}` : '', q ? `q=${encodeURIComponent(q)}` : ''].filter(Boolean)
  openTab(parts.length ? `/warehouse/material?${parts.join('&')}` : '/warehouse/material', '发料计划')
}

function isKitShortage(row: MaterialProgressRow) {
  const st = (row.mc_kit_status || '').trim().toLowerCase()
  if (st === 'shortage' || st === 'short' || st === 'unkit') return true
  const lab = (row.mc_kit_status_label || '').trim()
  return lab.includes('欠料')
}

function onKitClick(row: MaterialProgressRow) {
  // 欠料/部分齐 → 去入库补料；已齐套去 MC
  if (isKitShortage(row) || (row.mc_kit_status || '').trim().toLowerCase() === 'partial') {
    goInboundSo(row)
    return
  }
  goMc(row)
}

function goOrders(row?: MaterialProgressRow) {
  if (!row) {
    openTab('/orders', '订单进度')
    return
  }
  const sid = Number(row.so_id || 0)
  const q = String(row.purchase_no || '').trim()
  const parts = [sid ? `so_id=${sid}` : '', q ? `q=${encodeURIComponent(q)}` : ''].filter(Boolean)
  openTab(parts.length ? `/orders?${parts.join('&')}` : '/orders', '订单进度')
}

function goInboundSo(row: MaterialProgressRow) {
  const sid = Number(row.so_id || 0)
  const q = String(row.purchase_no || '').trim()
  const parts = [sid ? `so_id=${sid}` : '', q ? `q=${encodeURIComponent(q)}` : ''].filter(Boolean)
  const path = parts.length ? `/warehouse/material-inbounds?${parts.join('&')}` : '/warehouse/material-inbounds'
  openTab(path, '物料入库')
}

function goMc(row: MaterialProgressRow) {
  const sid = Number(row.so_id || 0)
  const q = String(row.purchase_no || '').trim()
  const parts = [sid ? `so_id=${sid}` : '', q ? `q=${encodeURIComponent(q)}` : ''].filter(Boolean)
  const path = parts.length ? `/planning/mc-workbench?${parts.join('&')}` : '/planning/mc-workbench'
  openTab(path, 'MC工作台')
}

function goSo(row: MaterialProgressRow) {
  const sid = Number(row.so_id || 0)
  const q = String(row.purchase_no || '').trim()
  const parts = [sid ? `so_id=${sid}` : '', q ? `q=${encodeURIComponent(q)}` : '', 'open=flow'].filter(Boolean)
  openTab(parts.length ? `/orders?${parts.join('&')}` : '/orders', '订单进度')
}

function patchPick(row: MaterialProgressRow, group: 'SMT' | 'DIP' | 'ASSY', status: string, label: string) {
  const target = rows.value.find((r) => r.line_key === row.line_key) || row
  if (group === 'SMT') {
    target.pick_smt = status
    target.pick_smt_label = label
  } else if (group === 'DIP') {
    target.pick_dip = status
    target.pick_dip_label = label
  } else {
    target.pick_assy = status
    target.pick_assy_label = label
  }
}

async function onPickClick(row: MaterialProgressRow, group: 'SMT' | 'DIP' | 'ASSY') {
  const st = pickStatusOf(row, group)
  const gLabel = group === 'ASSY' ? '组装' : group
  if (st === 'ready') {
    ElMessage.info(`${gLabel}已调入线边，请到「订单进度」点「待领用」完成车间领用`)
    goOrders(row)
    return
  }
  if (st === 'issued') {
    ElMessage.success(`${gLabel}已领用`)
    return
  }
  let moId = Number(row.mo_id || 0)
  const moNo = String(row.mo_no || '').trim()
  // 已有发料进度却无加工单号：数据异常，刷新后再试，勿误导去「下达」
  if (!canOpenPick(row)) {
    if (st === 'partial' || st === 'open') {
      ElMessage.warning('发料状态与加工单不一致，请刷新后再试')
      await load()
      return
    }
    ElMessage.warning('本单尚未关联加工单，请先在生产指挥台下达后再调拨')
    return
  }
  pickActingKey.value = actingId(row, group)
  let docId = pickDocId(row, group)
  try {
    const prep = await prepareChainPick({
      mo_id: moId > 0 ? moId : undefined,
      mo_no: moNo || undefined,
      mount_group: group,
    })
    moId = Number(prep.mo_id || moId || 0)
    docId = Number(prep.doc_id || 0)
    if (prep.ready_for_dept) {
      patchPick(row, group, 'ready', '待领用')
      ElMessage.info(`${gLabel}线边已够，请到「订单进度」点「待领用」`)
      goOrders(row)
      return
    }
    if (!(docId > 0)) {
      ElMessage.warning(`${gLabel}暂无可用发料单`)
      await load()
      return
    }
  } catch (e: any) {
    const msg = String(e?.message || '准备调拨失败')
    if (/无需再发|领用完毕|已发齐|已领齐|线边已够|没有可发|没有可领/.test(msg)) {
      patchPick(row, group, 'ready', '待领用')
      ElMessage.info(`${gLabel}线边已够/已齐，请到「订单进度」领用`)
      goOrders(row)
      return
    }
    ElMessage.error(msg)
    return
  } finally {
    pickActingKey.value = ''
  }
  pickGroup.value = group
  pickWoId.value = moId
  pickWoBarcode.value = moNo || String(row.mo_no || '').trim()
  pickDocIdRef.value = docId
  const so = String(row.purchase_no || '').trim()
  const beat = beatHintPrefix(row)
  pickHint.value = so
    ? `${beat}订单 ${so} · 扫物料码后点「确认调入${gLabel}线边仓」。调拨完成后，请到「订单进度」点「待领用」。`
    : `${beat}扫物料码后点「确认调入${gLabel}线边仓」。调拨完成后，请到「订单进度」点「待领用」。`
  pickOpen.value = true
}

function onPickDialogClosed() {
  pickWoId.value = 0
  pickWoBarcode.value = ''
  pickDocIdRef.value = 0
  pickHint.value = ''
}

async function onPickCompleted() {
  pickOpen.value = false
  await load()
  ElMessage.success('已调入线边仓。请到「订单进度」点「待领用」完成车间领用')
}

onMounted(() => {
  if (route.query.q) filters.keyword = String(route.query.q)
  const beatQ = String(route.query.beat || '').trim().toLowerCase()
  if (beatQ === 'today' || beatQ === 'command' || beatQ === 'released') {
    filters.beat = beatQ
  }
  void load()
})
</script>

<style scoped>
.mp-page {
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.mp-beat-alert {
  margin-bottom: 10px;
}
.mp-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}
:deep(.row-beat-today > td) {
  background: #fef2f2;
}
:deep(.row-beat-planned > td) {
  background: #f0fdf4;
}
.mp-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 12px;
}
.mp-pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
.mp-pick-hint {
  margin: 0 0 10px;
  color: var(--erp-text-muted);
  font-size: 13px;
}
</style>
