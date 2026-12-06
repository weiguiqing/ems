<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div class="toolbar-left">
          <el-date-picker
            v-model="month"
            type="month"
            value-format="YYYY-MM"
            placeholder="指定年月（空=自动扫近月）"
            clearable
            style="width: 200px"
          />
          <el-checkbox v-model="forceAll">强制全量</el-checkbox>
          <el-button type="primary" :loading="running" @click="runSync">立即同步</el-button>
          <el-button :loading="loading" @click="load">刷新状态</el-button>
          <el-button title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">列设置</el-button>
        </div>
      </div>

      <div v-loading="loading" class="erp-page-body">
        <div v-if="status" class="meta">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="根目录">{{ status.config.root_path }}</el-descriptions-item>
            <el-descriptions-item label="可达">
              <el-tag :type="status.config.root_exists ? 'success' : 'danger'" size="small">
                {{ status.config.root_exists ? '是' : '否' }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="自动同步">
              {{ status.config.auto_sync_enabled ? `开 · 每 ${status.config.sync_interval_minutes} 分钟` : '关' }}
            </el-descriptions-item>
            <el-descriptions-item label="回看月数">
              {{ status.config.lookback_months }}（新出现的 10/11/12 月目录会自动纳入）
            </el-descriptions-item>
            <el-descriptions-item label="已发现月份" :span="2">
              <span v-if="(status.months_found || []).length">{{ (status.months_found || []).join('、') }}</span>
              <span v-else class="muted">暂无</span>
            </el-descriptions-item>
            <el-descriptions-item label="上次同步" :span="2">
              <template v-if="status.last_run">
                {{ status.last_run.finished_at || status.last_run.started_at }}
                · {{ status.last_run.trigger }} · {{ status.last_run.message }}
              </template>
              <span v-else class="muted">尚未同步</span>
            </el-descriptions-item>
          </el-descriptions>
        </div>

        <h3 class="section-title">报表类型（点击查看总结）</h3>
        <div class="type-grid">
          <button
            v-for="card in typeCards"
            :key="card.type"
            type="button"
            class="type-card"
            :class="{ ready: card.ready, empty: !card.row_count && !card.file_count }"
            @click="openType(card.type, card.name)"
          >
            <div class="type-head">
              <span class="type-no">{{ card.type }}</span>
              <el-tag :type="card.ready ? 'success' : 'info'" size="small" effect="plain">
                {{ card.ready ? '已接入' : '待接入' }}
              </el-tag>
            </div>
            <div class="type-name">{{ card.name }}</div>
            <div class="type-metrics">
              <span>数据 <b>{{ card.row_count }}</b></span>
              <span>文件 <b>{{ card.file_count }}</b></span>
            </div>
            <div class="type-meta muted">
              <template v-if="card.months?.length">月份 {{ card.months.slice(-4).join(' / ') }}</template>
              <template v-else>尚无入库</template>
            </div>
          </button>
        </div>

        <h3 class="section-title">最近同步文件</h3>
        <el-table :data="status?.recent_files || []" size="small" border>
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            v-bind="colSizeProps(col.key, col.width)"
            :fixed="colFixed(col.key)"
            :align="col.align || 'left'"
            :show-overflow-tooltip="col.tooltip"
          >
            <template #default="{ row }">
              <span>{{ col.prop ? row[col.prop] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="88" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openType(row.report_type)">总结</el-button>
            </template>
          </el-table-column>
        </el-table>

        <TableLayoutDialog
          v-model="layoutDialogOpen"
          :order="layoutOrder"
          :widths="layoutWidths"
          :visible="layoutVisible"
          :frozen="layoutFrozen"
          :order-labels="ORDER_LABELS"
          :default-order="DEFAULT_ORDER"
          :default-widths="DEFAULT_WIDTHS"
          @apply="applyLayout"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  fetchQaMonthlySyncStatus,
  runQaMonthlySync,
  type QaMonthlySyncStatus,
  type QaMonthlyTypeCard,
} from '@/api/quality'
import { useTabsStore } from '@/stores/tabs'
import { usePageReload } from '@/composables/usePageReload'
import { useTableLayout } from '@/composables/useTableLayout'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
const { canOps } = usePagePerms('qc-monthly-sync')


type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'year_month', label: '月份', prop: 'year_month', width: 88 },
  { key: 'report_type', label: '类型', prop: 'report_type', width: 56 },
  { key: 'rel_path', label: '文件', prop: 'rel_path', width: 220, tooltip: true },
  { key: 'row_count', label: '行数', prop: 'row_count', width: 72, align: 'right' },
  { key: 'status', label: '状态', prop: 'status', width: 80 },
  { key: 'message', label: '说明', prop: 'message', width: 120, tooltip: true },
  { key: 'synced_at', label: '同步时间', prop: 'synced_at', width: 160 },
]
const colMeta = Object.fromEntries(COL_DEFS.map((c) => [c.key, c])) as Record<string, ColDef>
const DEFAULT_ORDER = COL_DEFS.map((c) => c.key)
const DEFAULT_WIDTHS = Object.fromEntries(COL_DEFS.map((c) => [c.key, c.width])) as Record<string, number>
const ORDER_LABELS = COL_DEFS.map((c) => ({ key: c.key, label: c.label }))

const {
  order: layoutOrder,
  widths: layoutWidths,
  visible: layoutVisible,
  frozen: layoutFrozen,
  colWidth,
  colSizeProps,
  colFixed,
  isColVisible,
  applyLayout,
} = useTableLayout({
  tableKey: 'quality.sync',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
  flexKeys: ['rel_path', 'message'],
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const router = useRouter()
const tabs = useTabsStore()
const loading = ref(false)
const running = ref(false)
const month = ref('')
const forceAll = ref(false)
const status = ref<QaMonthlySyncStatus | null>(null)

const fallbackCards: QaMonthlyTypeCard[] = [
  { type: 1, name: 'SMT QC / AOI', short: 'SMT AOI', ready: false, file_count: 0, row_count: 0, months: [], last_status: '' },
  { type: 2, name: '插件 QC', short: '插件QC', ready: false, file_count: 0, row_count: 0, months: [], last_status: '' },
  { type: 3, name: '执锡 DIP QC', short: '执锡QC', ready: false, file_count: 0, row_count: 0, months: [], last_status: '' },
  { type: 4, name: 'IPQC 检验', short: 'IPQC', ready: true, file_count: 0, row_count: 0, months: [], last_status: '' },
  { type: 5, name: '制程异常反馈', short: '制程异常', ready: true, file_count: 0, row_count: 0, months: [], last_status: '' },
  { type: 6, name: 'A096 外协', short: '外协', ready: false, file_count: 0, row_count: 0, months: [], last_status: '' },
  { type: 7, name: 'DIP QA 抽检', short: 'QA抽检', ready: true, file_count: 0, row_count: 0, months: [], last_status: '' },
  { type: 8, name: '功能维修', short: '功能维修', ready: true, file_count: 0, row_count: 0, months: [], last_status: '' },
  { type: 9, name: 'IPQC 巡检', short: '巡检', ready: true, file_count: 0, row_count: 0, months: [], last_status: '' },
]

const typeCards = computed(() => status.value?.type_cards?.length ? status.value.type_cards : fallbackCards)

function openType(typeId: number, title?: string) {
  const path = `/quality/sync/type/${typeId}`
  tabs.openTab(path, title || `类型${typeId}总结`)
  void router.push(path)
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  if (!quiet) loading.value = true
  try {
    status.value = await fetchQaMonthlySyncStatus()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

async function runSync() {
  running.value = true
  try {
    const out = await runQaMonthlySync({
      year_month: month.value || undefined,
      force_all: forceAll.value,
    })
    if (out.ok) {
      ElMessage.success(out.message || `解析 ${out.parsed}，跳过 ${out.skipped}`)
    } else {
      ElMessage.warning(out.message || '同步未完成')
    }
    if (out.warnings?.length) {
      ElMessage.info(out.warnings[0])
    }
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '同步失败')
  } finally {
    running.value = false
  }
}

usePageReload(load)
</script>

<style scoped>
.toolbar-left {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  align-items: center;
}
.meta {
  margin-bottom: 16px;
}
.section-title {
  margin: 0 0 10px;
  font-size: 14px;
}
.muted {
  color: var(--el-text-color-secondary);
}
.type-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px;
  margin-bottom: 18px;
}
.type-card {
  text-align: left;
  border: 1px solid var(--el-border-color);
  background: var(--el-bg-color);
  border-radius: 10px;
  padding: 12px 14px;
  cursor: pointer;
}
.type-card.ready {
  border-color: #86efac;
  background: linear-gradient(180deg, #f0fdf4 0%, var(--el-bg-color) 48%);
}
.type-card:hover {
  border-color: var(--el-color-primary);
}
.type-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.type-no {
  font-weight: 700;
  font-size: 18px;
}
.type-name {
  margin-top: 8px;
  font-size: 14px;
  font-weight: 600;
}
.type-metrics {
  display: flex;
  gap: 14px;
  margin-top: 10px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.type-metrics b {
  color: var(--el-text-color-primary);
  font-size: 15px;
}
.type-meta {
  margin-top: 6px;
  font-size: 12px;
}
</style>
