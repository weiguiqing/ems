<template>
  <div class="erp-content">
    <div class="erp-page-card">
      <div class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">{{ pageTitle }}</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            按销售单全链路跟踪：勾选几行就运算几行机型；单机型请点本行「运算」。点单号看主链；点 SMT/DIP/组装 调拨发料；点箭头展开过站。
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <el-badge :value="newOrderCount" :hidden="!newOrderCount" :max="99">
            <el-button type="warning" plain @click="openNewOrdersDialog()">新订单</el-button>
          </el-badge>
          <el-button v-if="canManage" type="primary" :loading="syncing" @click="onSync">立即同步</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-alert
          v-if="soInfoBanner"
          type="info"
          :closable="false"
          show-icon
          style="margin-bottom: 12px"
          :title="soInfoBanner"
        />
        <el-form :inline="true" class="orders-filter" @submit.prevent="onSearch">
          <el-form-item label="客户">
            <el-select v-model="filters.customer_id" clearable placeholder="全部客户" style="width: 140px" @change="onCustomerChange">
              <el-option v-for="c in customers" :key="c.id" :label="c.name" :value="c.id" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-input
              v-model="filters.keyword"
              placeholder="销售单号 / 料号 / 品名"
              clearable
              style="width: 260px"
              @keyup.enter="onSearch"
            />
          </el-form-item>
          <el-form-item label="结案">
            <el-select v-model="filters.completed" style="width: 120px">
              <el-option label="全部" value="all" />
              <el-option label="进行中" value="incomplete" />
              <el-option label="已结案" value="completed" />
            </el-select>
          </el-form-item>
          <el-form-item label="测试数据">
            <el-select v-model="filters.device_data" style="width: 130px" @change="onSearch">
              <el-option label="全部" value="all" />
              <el-option label="有 ATE" value="has_ate" />
              <el-option label="有 ICT" value="has_ict" />
              <el-option label="有 AOI" value="has_aoi" />
              <el-option label="无 ATE" value="no_ate" />
              <el-option label="无 ICT" value="no_ict" />
              <el-option label="无 AOI" value="no_aoi" />
            </el-select>
          </el-form-item>
          <el-form-item label="日期">
            <el-select v-model="filters.date_field" size="small" style="width: 86px; margin-right: 4px">
              <el-option label="下单" value="purchase" />
              <el-option label="交期" value="expect" />
            </el-select>
            <el-date-picker
              v-model="dateRange"
              type="daterange"
              size="small"
              value-format="YYYY-MM-DD"
              start-placeholder="起"
              end-placeholder="止"
              unlink-panels
              clearable
              style="width: 200px"
              @change="onSearch"
            />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="onSearch">查询</el-button>
            <el-button @click="onReset">重置</el-button>
            <el-button link type="primary" @click="filtersMore = !filtersMore">
              {{ filtersMore ? '收起筛选' : '更多筛选' }}
            </el-button>
            <el-button @click="onExport">导出</el-button>
            <el-button
              type="warning"
              :loading="batchKitRunning"
              :disabled="!selectedOrders.length"
              @click="onBatchKitCompute"
            >
              批量运算欠料{{ selectedOrders.length ? ` (${selectedOrders.length})` : '' }}
            </el-button>
            <el-button
              v-if="batchKitResult"
              type="primary"
              plain
              @click="openLastBatchKitResult"
            >
              查看欠料明细
            </el-button>
          </el-form-item>
          <template v-if="filtersMore">
            <el-form-item label="订单状态">
              <el-select v-model="filters.srm_status" clearable placeholder="全部" style="width: 150px">
                <el-option v-for="s in statusOptions" :key="s.name" :label="`${s.name} (${s.count})`" :value="s.name" />
              </el-select>
            </el-form-item>
            <el-form-item label="收货">
              <el-select v-model="filters.receive_filter" style="width: 130px">
                <el-option label="全部" value="all" />
                <el-option label="有未收货" value="unreceived" />
                <el-option label="有已收货" value="received" />
                <el-option label="未交货" value="undelivered" />
              </el-select>
            </el-form-item>
            <el-form-item label="加工单">
              <el-select v-model="filters.workorder_filter" style="width: 120px">
                <el-option label="全部" value="all" />
                <el-option label="有加工单" value="has" />
                <el-option label="无加工单" value="missing" />
              </el-select>
            </el-form-item>
            <el-form-item label="管制">
              <el-select v-model="filters.controlled" style="width: 120px">
                <el-option label="全部" value="all" />
                <el-option label="仅管制" value="yes" />
                <el-option label="非管制" value="no" />
              </el-select>
            </el-form-item>
            <el-form-item label="新订单">
              <el-select v-model="newOnlyFilter" style="width: 140px" @change="onNewOnlyChange">
                <el-option label="全部" value="all" />
                <el-option label="近3天新订单" value="yes" />
              </el-select>
            </el-form-item>
          </template>
        </el-form>

        <el-table
          v-loading="loading"
          :data="orders"
          class="orders-table"
          stripe
          border
          size="small"
          style="width: 100%"
          row-key="line_key"
          :expand-row-keys="expandedRowKeys"
          :row-class-name="rowClassName"
          max-height="calc(100vh - 300px)"
          @expand-change="onExpandChange"
          @selection-change="onOrdersSelectionChange"
        >
          <!-- 展开列不要 fixed：固定列会克隆一份，点击容易开合各一次像「弹回去」 -->
          <el-table-column type="expand" width="40">
            <template #default="{ row }">
              <div class="order-expand order-expand-floor">
                <StationHubPanel
                  embedded
                  :so-id="soIdFromRow(row) || undefined"
                  :q="row.purchase_no || ''"
                  :model-code="row.product_goods_no || ''"
                  :stuck-station="row.stuck_station || ''"
                  :stuck-label="row.stuck_label || ''"
                  :stuck-path="row.stuck_path || ''"
                />
              </div>
            </template>
          </el-table-column>
          <el-table-column type="selection" width="42" fixed="left" reserve-selection />
          <el-table-column prop="purchase_no" label="销售单" width="150" fixed="left" show-overflow-tooltip>
            <template #default="{ row }">
              <SelectableDocLink :text="row.purchase_no" @activate="openOrderFlow(row)" />
              <el-tag v-if="row.is_new_order" type="danger" size="small" effect="dark" class="new-order-tag">新</el-tag>
              <el-tag v-if="dueBadge(row) === 'overdue'" type="danger" size="small" effect="plain">超期</el-tag>
              <el-tag v-else-if="dueBadge(row) === 'due_soon'" type="warning" size="small" effect="plain">临期</el-tag>
            </template>
          </el-table-column>
          <el-table-column ems-prop="customer_code" label="客户" width="78" show-overflow-tooltip>
            <template #default="{ row }">
              <span :title="row.customer_name || ''">{{ row.customer_code || customerCodeOf(row) || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="product_goods_no" label="料号" width="128" show-overflow-tooltip />
          <el-table-column prop="product_goods_name" label="品名" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">
              <div class="orders-name-cell">
                <span class="orders-name-main">{{ row.product_goods_name || '—' }}</span>
                <span v-if="row.product_spec" class="orders-name-spec">{{ row.product_spec }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="batch_pur_qty" label="数量" width="70" align="right">
            <template #default="{ row }">{{ orderQty(row) }}</template>
          </el-table-column>
          <el-table-column prop="expect_arrival_date" label="交期" width="96" align="center">
            <template #default="{ row }">{{ fmtDay(row.expect_arrival_date) }}</template>
          </el-table-column>

          <el-table-column label="料" align="center">
            <el-table-column prop="mc_kit_status_label" label="齐套" width="148" align="center">
              <template #default="{ row }">
                <div class="kit-cell">
                  <el-tag :type="mcKitTagType(row)" size="small" effect="plain">
                    {{ mcKitLabel(row) }}
                  </el-tag>
                  <el-tag
                    v-if="row.material_lock_status === 'posted'"
                    type="warning"
                    size="small"
                    effect="plain"
                    :title="row.material_lock_no || row.material_lock_status_label || '已锁料（占库未扣账）'"
                  >
                    已锁
                  </el-tag>
                  <el-button link type="primary" size="small" @click="openOrderKit(row)">
                    {{ row.material_lock_status === 'posted' ? '明细' : '运算' }}
                  </el-button>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="mo_issued_sets" label="已领" width="64" align="right">
              <template #default="{ row }">
                <span v-if="(row.mo_issued_sets || 0) > 0">{{ fmtQty(row.mo_issued_sets) }}</span>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="pick_smt_label" label="SMT" width="88" align="center">
              <template #default="{ row }">
                <el-button
                  v-if="row.pick_smt"
                  link
                  :type="pickLinkType(row.pick_smt)"
                  size="small"
                  :title="canOpenPick(row) ? '点击扫码发出' : '无关联加工单，无法发料'"
                  :disabled="!canOpenPick(row)"
                  @click="openPickDialog(row, 'SMT')"
                >
                  {{ pickActionLabel(row.pick_smt, row.pick_smt_label) }}
                </el-button>
                <span v-else class="cell-muted">—</span>
              </template>
            </el-table-column>
            <el-table-column prop="pick_dip_label" label="DIP" width="88" align="center">
              <template #default="{ row }">
                <el-button
                  v-if="row.pick_dip"
                  link
                  :type="pickLinkType(row.pick_dip)"
                  size="small"
                  :title="canOpenPick(row) ? '点击扫码发出' : '无关联加工单，无法发料'"
                  :disabled="!canOpenPick(row)"
                  @click="openPickDialog(row, 'DIP')"
                >
                  {{ pickActionLabel(row.pick_dip, row.pick_dip_label) }}
                </el-button>
                <span v-else class="cell-muted">—</span>
              </template>
            </el-table-column>
            <el-table-column prop="pick_assy_label" label="组装" width="88" align="center">
              <template #default="{ row }">
                <el-button
                  v-if="row.pick_assy"
                  link
                  :type="pickLinkType(row.pick_assy)"
                  size="small"
                  :title="canOpenPick(row) ? '点击扫码发出' : '无关联加工单，无法发料'"
                  :disabled="!canOpenPick(row)"
                  @click="openPickDialog(row, 'ASSY')"
                >
                  {{ pickActionLabel(row.pick_assy, row.pick_assy_label) }}
                </el-button>
                <span v-else class="cell-muted">—</span>
              </template>
            </el-table-column>
          </el-table-column>

          <el-table-column prop="stuck_label" label="进度" width="96" align="center" show-overflow-tooltip>
            <template #default="{ row }">
              <el-button v-if="row.stuck_path" link type="warning" @click="router.push(row.stuck_path)">
                {{ row.stuck_label }}
              </el-button>
              <el-button v-else-if="row.mo_id" link type="primary" @click="openFusion(row)">链路</el-button>
              <span v-else class="cell-muted">—</span>
            </template>
          </el-table-column>

          <el-table-column label="工序产出" align="center">
            <el-table-column prop="prep_qty" label="预加" width="68" align="right" :title="'预加工'">
              <template #default="{ row }">
                <el-button v-if="(row.prep_qty || 0) > 0" link type="primary" @click="openProcessList(row, 'prep')">
                  <strong>{{ row.prep_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="aoi_test_qty" label="AOI" width="68" align="right" :title="'W07 SMT-AOI'">
              <template #default="{ row }">
                <el-button
                  v-if="(row.aoi_test_qty || 0) > 0"
                  link
                  type="primary"
                  title="点击查看板码明细"
                  @click="openBoards(row)"
                >
                  <strong>{{ row.aoi_test_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="plugin_qty" label="插件" width="68" align="right" :title="'W10 DIP插件；点击进入插件扫码'">
              <template #default="{ row }">
                <el-button
                  link
                  type="primary"
                  title="进入 DIP 插件扫码"
                  @click="goPluginScan(row)"
                >
                  <strong :class="{ 'cell-muted': !(row.plugin_qty || 0) }">{{ row.plugin_qty || 0 }}</strong>
                </el-button>
              </template>
            </el-table-column>
            <el-table-column prop="pre_oven_aoi_qty" label="炉前" width="68" align="right" :title="'炉前AOI'">
              <template #default="{ row }">
                <el-button
                  v-if="(row.pre_oven_aoi_qty || 0) > 0"
                  link
                  type="primary"
                  @click="openStationProgress(row, 'pre_oven', openPreOvenAoiBoards)"
                >
                  <strong>{{ row.pre_oven_aoi_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="post_solder_qty" label="后焊" width="68" align="right">
              <template #default="{ row }">
                <el-button
                  v-if="(row.post_solder_qty || 0) > 0"
                  link
                  type="primary"
                  @click="openProcessList(row, 'post_solder')"
                >
                  <strong>{{ row.post_solder_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="ict_test_qty" label="ICT" width="68" align="right" :title="'W13 ICT测试'">
              <template #default="{ row }">
                <el-button
                  v-if="(row.ict_test_qty || 0) > 0"
                  link
                  type="primary"
                  @click="openIctBoards(row)"
                >
                  <strong>{{ row.ict_test_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="burn_qty" label="烧录" width="68" align="right" :title="'W15 软件烧录'">
              <template #default="{ row }">
                <el-button v-if="(row.burn_qty || 0) > 0" link type="primary" @click="openProcessList(row, 'burn')">
                  <strong>{{ row.burn_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="ate_test_qty" label="ATE" width="68" align="right" :title="'W16 ATE测试'">
              <template #default="{ row }">
                <el-button
                  v-if="(row.ate_test_qty || 0) > 0"
                  link
                  type="primary"
                  title="ATE 测试数；点击查看扫码/测试明细"
                  @click="openStationProgress(row, 'ate', openAteBoards)"
                >
                  <strong>{{ row.ate_test_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="coating_qty" label="涂覆" width="68" align="right" :title="'W17 涂覆'">
              <template #default="{ row }">
                <el-button
                  v-if="(row.coating_qty || 0) > 0"
                  link
                  type="primary"
                  @click="openProcessList(row, 'coating')"
                >
                  <strong>{{ row.coating_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="assy_qty" label="组装" width="68" align="right" :title="'W21 组装投入'">
              <template #default="{ row }">
                <el-button v-if="(row.assy_qty || 0) > 0" link type="primary" @click="openProcessList(row, 'assy')">
                  <strong>{{ row.assy_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="assy_fct_qty" label="整测" width="68" align="right" :title="'W24 整机初测'">
              <template #default="{ row }">
                <el-button v-if="(row.assy_fct_qty || 0) > 0" link type="primary" @click="openProcessList(row, 'assy_fct')">
                  <strong>{{ row.assy_fct_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="pending_ship_qty" label="入库" width="68" align="right" :title="'入库=待发+待审+已发'">
              <template #default="{ row }">
                <el-button
                  v-if="inboundQty(row) > 0"
                  link
                  type="primary"
                  :title="`入库 ${inboundQty(row)} = 待发 ${row.pending_ship_qty || 0} + 待审 ${row.awaiting_ship_qty || 0} + 已发 ${row.shipped_local_qty || 0}；今日发 ${row.shipped_today_qty || 0}；点击查看/导出编码`"
                  @click="openInboundDetail(row)"
                >
                  <strong>{{ inboundQty(row) }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="shipped_today_qty" label="今日" width="68" align="right" :title="'今日发'">
              <template #default="{ row }">
                <el-button
                  v-if="(row.shipped_today_qty || 0) > 0"
                  link
                  type="primary"
                  title="查看今日已发板码并可导出"
                  @click="openShipDetail(row, 'today')"
                >
                  <strong>{{ row.shipped_today_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
            <el-table-column prop="shipped_local_qty" label="累计" width="68" align="right" :title="'累计发'">
              <template #default="{ row }">
                <el-button
                  v-if="(row.shipped_local_qty || 0) > 0"
                  link
                  type="primary"
                  title="查看出货板码并可导出"
                  @click="openShipDetail(row, 'shipped')"
                >
                  <strong>{{ row.shipped_local_qty }}</strong>
                </el-button>
                <span v-else class="cell-muted">0</span>
              </template>
            </el-table-column>
          </el-table-column>

          <el-table-column prop="internal_status_label" label="状态" width="76" align="center">
            <template #default="{ row }">
              <el-button
                v-if="canOpenShipDetail(row)"
                link
                type="primary"
                title="查看出货板码并可导出"
                @click="openShipDetail(row, 'shipped')"
              >
                <el-tag type="warning" size="small" :title="row.srm_status_name || row.internal_status_label || ''">
                  {{ shortStatus(row) }}
                </el-tag>
              </el-button>
              <el-tag
                v-else
                :type="row.is_completed ? 'success' : 'warning'"
                size="small"
                :title="row.srm_status_name || row.internal_status_label || ''"
              >
                {{ shortStatus(row) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column ems-prop="has_control" label="管制" width="72" align="center" ems-tools="off">
            <template #default="{ row }">
              <template v-if="row.is_controlled || (row.control_nos && row.control_nos.length)">
                <el-button link type="danger" size="small" @click="openControlDetail(row)">管制</el-button>
              </template>
              <template v-else-if="row.has_control || (row.control_draft_nos && row.control_draft_nos.length)">
                <el-button link type="warning" size="small" @click="openControlDetail(row)">草稿</el-button>
              </template>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="remark" label="备注" width="120" show-overflow-tooltip>
            <template #default="{ row }">
              <el-input
                v-model="row.remark"
                size="small"
                placeholder="备注"
                :disabled="savingRemarkKey === row.line_key"
                @blur="saveRemark(row)"
                @keyup.enter="($event.target as HTMLInputElement)?.blur()"
              />
            </template>
          </el-table-column>
        </el-table>

        <div class="orders-pagination">
          <el-pagination
            v-model:current-page="page"
            v-model:page-size="pageSize"
            :total="total"
            :page-sizes="[50, 100, 200, 500]"
            layout="total, sizes, prev, pager, next"
            background
            @current-change="onPageChange"
            @size-change="onPageSizeChange"
          />
        </div>
      </div>
    </div>

    <el-drawer v-model="processListOpen" :title="processListTitle" size="560px">
      <div v-loading="processListLoading">
        <el-input
          v-model="processListKeyword"
          placeholder="条码搜索"
          clearable
          style="margin-bottom: 12px"
          @keyup.enter="reloadProcessList"
          @clear="reloadProcessList"
        >
          <template #append>
            <el-button @click="reloadProcessList">搜索</el-button>
          </template>
        </el-input>
        <div class="boards-summary">合计 {{ processListTotal }}</div>
        <el-table :data="processListItems" size="small" border stripe max-height="520" empty-text="暂无扫码记录">
          <el-table-column prop="barcode" label="条码" min-width="180" show-overflow-tooltip />
          <el-table-column prop="operator" label="操作人" width="90" />
          <el-table-column prop="scanned_at" label="时间" width="160" />
        </el-table>
      </div>
    </el-drawer>

    <el-drawer v-model="inboundOpen" :title="inboundTitle" size="780px">
      <div v-loading="inboundLoading">
        <div class="boards-summary">
          <span>合计 {{ inboundTotal }}</span>
          <el-tag
            type="warning"
            size="small"
            class="boards-result-tag"
            :class="{ active: inboundStatusFilter === 'pending' }"
            @click="onInboundStatusFilter('pending')"
          >
            待发 {{ inboundPendingCount }}
          </el-tag>
          <el-tag
            type="success"
            size="small"
            class="boards-result-tag"
            :class="{ active: inboundStatusFilter === 'shipped' }"
            @click="onInboundStatusFilter('shipped')"
          >
            已出库 {{ inboundShippedCount }}
          </el-tag>
          <el-tag
            type="info"
            size="small"
            class="boards-result-tag"
            :class="{ active: inboundStatusFilter === 'all' }"
            @click="onInboundStatusFilter('all')"
          >
            全部
          </el-tag>
          <el-button type="primary" plain size="small" :loading="inboundExporting" @click="onExportInbound">
            {{ inboundExportLabel }}
          </el-button>
          <el-button size="small" :disabled="!inboundItems.length" @click="onCopyInboundCodes">
            复制编码
          </el-button>
        </div>
        <p v-if="inboundShipDay" style="margin: 0 0 8px; font-size: 13px; color: var(--erp-text-muted)">
          只看发货日 {{ inboundShipDay }}（共 {{ inboundItems.length }} 张）
        </p>
        <h4 class="inbound-box-h">
          包装入箱（板码批次，不是 ERP 发货单）
          <el-button link type="primary" size="small" @click="openPackRecords">
            包装批次(板码)
          </el-button>
          <el-button link type="warning" size="small" @click="openSalesIssue">
            去销售出库
          </el-button>
          <el-button link type="success" size="small" @click="openSalesDelivery">
            去发货单
          </el-button>
        </h4>
        <el-table
          :data="inboundBoxes"
          size="small"
          border
          stripe
          empty-text="本单还没有包装入箱。请在「包装扫码」里先填每箱数量再扫板；ERP 发货请点「去发货单」。"
          style="margin-bottom: 14px"
        >
          <el-table-column prop="box_no" label="箱号" min-width="160" />
          <el-table-column label="数量" width="110" align="right">
            <template #default="{ row }">{{ row.qty }} / {{ row.qty_target || row.qty }}</template>
          </el-table-column>
          <el-table-column label="状态" width="100" align="center">
            <template #default="{ row }">{{ inboundBoxStatus(row.status) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="120" align="center">
            <template #default="{ row }">
              <span v-if="isBoxLabelPrinted(row)" class="muted">已打印</span>
              <el-button
                v-else-if="row.status && row.status !== 'open'"
                link
                type="primary"
                size="small"
                @click="printInboundBox(row.box_no)"
              >
                打印二维码
              </el-button>
              <span v-else class="muted">装箱中</span>
            </template>
          </el-table-column>
        </el-table>
        <el-input
          v-model="inboundKeyword"
          placeholder="条码 / 箱号 BX-…"
          clearable
          style="margin: 8px 0 12px"
          @keyup.enter="reloadInboundDetail"
          @clear="reloadInboundDetail"
        >
          <template #append>
            <el-button @click="reloadInboundDetail">搜索</el-button>
          </template>
        </el-input>
        <el-table
          :data="inboundItems"
          size="small"
          border
          stripe
          max-height="520"
          empty-text="暂无入库编码"
        >
          <el-table-column prop="barcode" label="条码/编码" min-width="180" show-overflow-tooltip />
          <el-table-column label="箱号" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <el-button
                v-if="row.box_no"
                link
                type="primary"
                size="small"
                @click="openBoxTrace(row.box_no)"
              >
                {{ row.box_no }}
              </el-button>
              <span v-else class="muted">未装箱</span>
            </template>
          </el-table-column>
          <el-table-column prop="status_label" label="状态" width="80" align="center">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="row.status === 'pending' ? 'warning' : row.status === 'shipped' ? 'success' : 'info'"
              >
                {{ row.status_label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="operator" label="操作人" width="90" show-overflow-tooltip />
          <el-table-column prop="scanned_at" label="入库时间" width="160" show-overflow-tooltip />
          <el-table-column prop="shipped_at" label="出库时间" width="160" show-overflow-tooltip />
          <el-table-column prop="code_type" label="码类型" width="80" show-overflow-tooltip />
        </el-table>
      </div>
    </el-drawer>

    <el-drawer v-model="controlDrawerOpen" title="管制详情" size="860px">
      <div v-loading="controlLoading">
        <template v-if="controlRows.length">
          <div v-for="c in controlRows" :key="c.id" class="control-block">
            <el-descriptions :column="1" border size="small">
              <el-descriptions-item label="管制单号">{{ c.control_no }}</el-descriptions-item>
              <el-descriptions-item label="本工单机型">
                {{ groupsForPurchase(c).map((g) => g.model_code).join('、') || '—' }}
              </el-descriptions-item>
              <el-descriptions-item label="状态">
                <el-tag size="small" :type="c.status === 'active' ? 'success' : c.status === 'draft' ? 'warning' : 'info'">
                  {{ c.status === 'active' ? '已生效' : c.status === 'draft' ? '草稿（待确认）' : c.status }}
                </el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="录入帐号">{{ c.created_by || '—' }}</el-descriptions-item>
              <el-descriptions-item label="录入时间">{{ formatControlDt(c.created_at) }}</el-descriptions-item>
              <el-descriptions-item label="确认帐号">{{ c.confirmed_by || '—' }}</el-descriptions-item>
              <el-descriptions-item label="确认时间">{{ formatControlDt(c.confirmed_at) }}</el-descriptions-item>
              <el-descriptions-item label="放入的料">{{ controlAddSummary(c) }}</el-descriptions-item>
              <el-descriptions-item label="ECN">{{ c.ecn_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="原因">{{ c.reason || '—' }}</el-descriptions-item>
              <el-descriptions-item label="原件">
                <a
                  v-if="c.attachment_path"
                  :href="controlAttachmentHref(c.id)"
                  target="_blank"
                  rel="noopener"
                >{{ c.attachment_name || '查看附件' }}</a>
                <span v-else>—</span>
              </el-descriptions-item>
            </el-descriptions>
            <template v-if="groupsForPurchase(c).length">
              <div v-for="(g, gi) in groupsForPurchase(c)" :key="`${c.id}-${gi}`" class="control-group">
                <h4 style="margin: 12px 0 6px">换料明细（删掉 → 放入）· {{ g.model_code }} · 共 {{ g.changes?.length || 0 }} 行</h4>
                <el-table :data="g.changes" size="small" border class="control-change-table">
                  <el-table-column prop="remove_code" label="删掉的料" min-width="120" />
                  <el-table-column prop="remove_qty" label="删量" width="64" />
                  <el-table-column label="删位号" min-width="160">
                    <template #default="{ row }">
                      <span class="control-refdes">{{ row.remove_refdes || '—' }}</span>
                    </template>
                  </el-table-column>
                  <el-table-column prop="add_code" label="放入的料" min-width="120" />
                  <el-table-column prop="add_qty" label="放量" width="64" />
                  <el-table-column label="放位号" min-width="160">
                    <template #default="{ row }">
                      <span class="control-refdes">{{ row.add_refdes || '—' }}</span>
                    </template>
                  </el-table-column>
                </el-table>
                <h4 style="margin: 12px 0 6px">管制数量（本工单）</h4>
                <el-table
                  :data="g.orders.filter((o) => o.purchase_no === controlPurchaseNo)"
                  size="small"
                  border
                >
                  <el-table-column prop="purchase_no" label="订单号" />
                  <el-table-column prop="control_qty" label="管制数量" width="100" />
                </el-table>
              </div>
            </template>
            <el-empty v-else description="本工单未匹配到机型分组换料" :image-size="64" />
          </div>
        </template>
        <el-empty v-else-if="!controlLoading" description="暂无管制记录" />
      </div>
    </el-drawer>

    <el-drawer v-model="boardsOpen" :title="boardsResultFilter === 'FAIL' ? 'SMT-AOI 待修板' : 'SMT-AOI测试数据'" size="92%">
      <div v-loading="boardsLoading">
        <div v-if="boardsSummary" class="boards-summary">
          <span>合计 {{ boardsSummary.total }}</span>
          <el-tag
            type="success"
            size="small"
            class="boards-result-tag boards-pass-tag"
            :class="{ active: boardsResultFilter === 'PASS' }"
            @click="onClickPass"
          >
            PASS {{ boardsSummary.pass_count }}
          </el-tag>
          <el-tag
            type="danger"
            size="small"
            class="boards-result-tag boards-fail-tag"
            :class="{ active: boardsResultFilter === 'FAIL' }"
            @click="onClickFail"
          >
            待修 {{ boardsSummary.fail_count }}
          </el-tag>
          <el-tag type="info" size="small">其他 {{ boardsSummary.unknown_count }}</el-tag>
          <el-button
            type="primary"
            plain
            size="small"
            :loading="boardsYieldExporting"
            @click="onExportAoiYield"
          >
            导出良率统计
          </el-button>
          <el-button
            v-if="(boardsSummary.fail_count || 0) > 0"
            type="danger"
            plain
            size="small"
            :loading="boardsExporting"
            @click="onExportFail"
          >
            导出待修
          </el-button>
        </div>
        <el-input
          v-model="boardsKeyword"
          placeholder="输入条码查询明细"
          clearable
          style="margin: 8px 0 12px"
          @keyup.enter="onSearchBoards"
          @clear="onClearBoardsSearch"
        >
          <template #append>
            <el-button @click="onSearchBoards">搜索</el-button>
          </template>
        </el-input>
        <div v-if="boardsSummary?.laser_batches?.length && boardsResultFilter !== 'FAIL'" class="boards-batches">
          <div v-for="b in boardsSummary.laser_batches" :key="b.id" class="boards-batch-line">
            镭雕 {{ b.laser_date }} · {{ b.model_code }} · 流水
            {{ String(b.seq_from).padStart(5, '0') }}-{{ String(b.seq_to).padStart(5, '0') }}
          </div>
        </div>
        <div class="boards-detail-bar">
          <span v-if="boardsResultFilter === 'PASS'">PASS 明细（{{ boardsSummary?.items?.length || 0 }}）</span>
          <span v-else-if="boardsResultFilter === 'FAIL'">
            待修板 {{ boardsSummary?.items?.length || 0 }} 块 · 点编码登记维修
          </span>
          <span v-else-if="boardsKeyword.trim()">搜索结果（{{ boardsSummary?.items?.length || 0 }}）</span>
          <span v-else>编码明细（{{ boardsSummary?.items?.length || 0 }} / 合计 {{ boardsSummary?.total || 0 }}）</span>
          <el-button
            v-if="boardsResultFilter === 'PASS' || boardsKeyword.trim()"
            link
            type="primary"
            @click="onClearBoardsDetail"
          >
            显示全部
          </el-button>
        </div>

        <!-- 待修清单：只列 FAIL，点编码弹窗留档 -->
        <el-table
          v-if="boardsResultFilter === 'FAIL'"
          :data="boardsSummary?.items || []"
          size="small"
          border
          stripe
          max-height="560"
          empty-text="本单暂无待修板"
        >
          <el-table-column type="index" label="序号" width="56" align="center" />
          <el-table-column prop="barcode" label="PCBA编码" min-width="200" show-overflow-tooltip>
            <template #default="{ row }">
              <el-button link type="primary" @click="openAoiRepairDialog(row)">{{ row.barcode }}</el-button>
            </template>
          </el-table-column>
          <el-table-column prop="model_code" label="料号" width="120" show-overflow-tooltip />
          <el-table-column label="不良（位号+现象）" min-width="220" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.defect_pairs" class="aoi-defect-text">{{ row.defect_pairs }}</span>
              <span
                v-else-if="row.defect_summary || row.defect_detail || row.aoi_remark"
                class="aoi-defect-text"
              >
                {{ row.defect_summary || row.defect_detail || row.aoi_remark }}
                <template v-if="row.defect_phenomenon"> · {{ row.defect_phenomenon }}</template>
              </span>
              <span v-else class="aoi-defect-missing">机台未上报</span>
            </template>
          </el-table-column>
          <el-table-column prop="side" label="面" width="56" />
          <el-table-column prop="tested_at" label="测试时间" width="160" show-overflow-tooltip />
          <el-table-column label="操作" width="100" fixed="right">
            <template #default="{ row }">
              <el-button type="primary" link @click="openAoiRepairDialog(row)">登记维修</el-button>
            </template>
          </el-table-column>
        </el-table>

        <el-table
          v-else
          :data="boardsSummary?.items || []"
          size="small"
          border
          stripe
          max-height="560"
          empty-text="未找到匹配板码"
        >
          <el-table-column type="index" label="序号" width="56" fixed align="center" />
          <el-table-column prop="barcode" label="PCBA编码" min-width="170" fixed show-overflow-tooltip />
          <el-table-column prop="prod_no" label="工单号" width="110" show-overflow-tooltip />
          <el-table-column prop="model_code" label="机型" width="110" show-overflow-tooltip />
          <el-table-column prop="program_name" label="程序名" min-width="200" show-overflow-tooltip />
          <el-table-column prop="result" label="判定" width="72">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="row.result === 'PASS' ? 'success' : row.result === 'FAIL' ? 'danger' : 'info'"
              >
                {{ row.result }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="ori_result" label="原始判定" width="84">
            <template #default="{ row }">
              <el-tag
                v-if="row.ori_result"
                size="small"
                :type="row.ori_result === 'PASS' ? 'success' : row.ori_result === 'FAIL' ? 'danger' : 'info'"
              >
                {{ row.ori_result }}
              </el-tag>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="defect_pairs" label="不良（位号+现象）" min-width="200" show-overflow-tooltip>
            <template #default="{ row }">
              <span v-if="row.defect_pairs" class="aoi-defect-text">{{ row.defect_pairs }}</span>
              <span v-else-if="row.defect_summary || row.defect_phenomenon">
                {{ row.defect_summary }}
                <template v-if="row.defect_phenomenon"> · {{ row.defect_phenomenon }}</template>
              </span>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="side" label="面别" width="56" />
          <el-table-column prop="machine" label="机台" width="70" show-overflow-tooltip />
          <el-table-column prop="site_no" label="站点" min-width="140" show-overflow-tooltip />
          <el-table-column prop="tested_at" label="测试时间" width="150" show-overflow-tooltip />
        </el-table>
      </div>
    </el-drawer>

    <RepairRecordDialog
      v-model="aoiRepairOpen"
      :barcode="aoiRepairRow?.barcode || ''"
      :purchase-no="boardsPurchaseNo"
      :model-code="aoiRepairRow?.model_code || ''"
      fail-station="W07"
      :hint-pairs="aoiRepairRow?.defect_pairs || ''"
      :preset-symptom="aoiRepairRow?.defect_phenomenon || ''"
      :preset-refdes="aoiRepairRefdes"
      @saved="onAoiRepairSaved"
    />

    <el-drawer v-model="preOvenOpen" title="炉前AOI测试数据" size="720px">
      <div v-loading="preOvenLoading">
        <div v-if="preOvenSummary" class="boards-summary">
          <span>合计 {{ preOvenSummary.total }}</span>
          <el-tag
            type="success"
            size="small"
            class="boards-result-tag boards-pass-tag"
            :class="{ active: preOvenResultFilter === 'PASS' }"
            @click="onClickPreOvenPass"
          >
            PASS {{ preOvenSummary.pass_count }}
          </el-tag>
          <el-tag
            type="danger"
            size="small"
            class="boards-result-tag boards-fail-tag"
            :class="{ active: preOvenResultFilter === 'FAIL' }"
            @click="onClickPreOvenFail"
          >
            FAIL {{ preOvenSummary.fail_count }}
          </el-tag>
          <el-tag type="info" size="small">其他 {{ preOvenSummary.unknown_count }}</el-tag>
          <el-button
            v-if="(preOvenSummary.fail_count || 0) > 0"
            type="danger"
            plain
            size="small"
            :loading="preOvenExporting"
            @click="onExportPreOvenFail"
          >
            导出 FAIL
          </el-button>
        </div>
        <el-input
          v-model="preOvenKeyword"
          placeholder="输入条码查询明细"
          clearable
          style="margin: 8px 0 12px"
          @keyup.enter="onSearchPreOven"
          @clear="onClearPreOvenSearch"
        >
          <template #append>
            <el-button @click="onSearchPreOven">搜索</el-button>
          </template>
        </el-input>
        <div v-if="preOvenModelCode" class="boards-batches">
          <div class="boards-batch-line">料号 {{ preOvenModelCode }}</div>
        </div>
        <div v-if="!showPreOvenTable" class="boards-empty-hint">
          默认不展示明细。搜索条码可查单板；点击上方 <strong>PASS</strong> / <strong>FAIL</strong> 可查看本单对应板码。
        </div>
        <template v-else>
          <div class="boards-detail-bar">
            <span v-if="preOvenResultFilter === 'PASS'">PASS 明细（{{ preOvenSummary?.items?.length || 0 }}）</span>
            <span v-else-if="preOvenResultFilter === 'FAIL'">不良明细（{{ preOvenSummary?.items?.length || 0 }}）</span>
            <span v-else>搜索结果（{{ preOvenSummary?.items?.length || 0 }}）</span>
            <el-button link type="primary" @click="onClearPreOvenDetail">收起明细</el-button>
          </div>
          <el-table
            :data="preOvenSummary?.items || []"
            size="small"
            border
            stripe
            max-height="520"
            empty-text="未找到匹配板码"
          >
            <el-table-column prop="barcode" label="PCBA编码" min-width="180" show-overflow-tooltip />
            <el-table-column prop="result" label="AOI" width="80">
              <template #default="{ row }">
                <el-tag
                  size="small"
                  :type="row.result === 'PASS' ? 'success' : row.result === 'FAIL' ? 'danger' : 'info'"
                >
                  {{ row.result }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="side" label="面" width="50" />
            <el-table-column prop="laser_date" label="日期" width="80" />
            <el-table-column prop="seq" label="流水" width="70" />
            <el-table-column prop="tested_at" label="测试时间" width="150" show-overflow-tooltip />
          </el-table>
        </template>
      </div>
    </el-drawer>

    <el-drawer v-model="ictOpen" title="ICT测试数据" size="92%">
      <div v-loading="ictLoading">
        <div v-if="ictSummary" class="boards-summary">
          <span>合计 {{ ictSummary.total }}</span>
          <el-tag
            type="success"
            size="small"
            class="boards-result-tag boards-pass-tag"
            :class="{ active: ictResultFilter === 'PASS' }"
            @click="onClickIctPass"
          >
            PASS {{ ictSummary.pass_count }}
          </el-tag>
          <el-tag
            type="danger"
            size="small"
            class="boards-result-tag boards-fail-tag"
            :class="{ active: ictResultFilter === 'FAIL' }"
            @click="onClickIctFail"
          >
            FAIL {{ ictSummary.fail_count }}
          </el-tag>
          <el-tag type="info" size="small">其他 {{ ictSummary.unknown_count }}</el-tag>
          <el-button
            v-if="(ictSummary.fail_count || 0) > 0"
            type="danger"
            plain
            size="small"
            :loading="ictExporting"
            @click="onExportIctFail"
          >
            导出 FAIL
          </el-button>
        </div>
        <el-input
          v-model="ictKeyword"
          placeholder="输入条码查询明细"
          clearable
          style="margin: 8px 0 12px"
          @keyup.enter="onSearchIctBoards"
          @clear="onClearIctSearch"
        >
          <template #append>
            <el-button @click="onSearchIctBoards">搜索</el-button>
          </template>
        </el-input>
        <div v-if="ictModelCode" class="boards-batches">
          <div class="boards-batch-line">料号 {{ ictModelCode }}</div>
        </div>
        <div class="boards-detail-bar">
          <span v-if="ictResultFilter === 'PASS'">PASS 明细（{{ ictSummary?.items?.length || 0 }}）</span>
          <span v-else-if="ictResultFilter === 'FAIL'">不良明细（{{ ictSummary?.items?.length || 0 }}）</span>
          <span v-else-if="ictKeyword.trim()">搜索结果（{{ ictSummary?.items?.length || 0 }}）</span>
          <span v-else>编码明细（{{ ictSummary?.items?.length || 0 }} / 合计 {{ ictSummary?.total || 0 }}）</span>
          <el-button
            v-if="ictResultFilter || ictKeyword.trim()"
            link
            type="primary"
            @click="onClearIctDetail"
          >
            显示全部
          </el-button>
        </div>
        <el-table
          :data="ictSummary?.items || []"
          size="small"
          border
          stripe
          max-height="560"
          empty-text="未找到匹配板码"
        >
          <el-table-column prop="barcode" label="条码" min-width="180" fixed show-overflow-tooltip />
          <el-table-column prop="model_code" label="料号" width="120" show-overflow-tooltip />
          <el-table-column prop="board_name" label="板名" min-width="160" show-overflow-tooltip />
          <el-table-column prop="result" label="判定" width="72">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="row.result === 'PASS' ? 'success' : row.result === 'FAIL' ? 'danger' : 'info'"
              >
                {{ row.result }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="machine_id" label="机台" width="110" show-overflow-tooltip />
          <el-table-column prop="ict_id" label="ICT编号" width="90" show-overflow-tooltip />
          <el-table-column prop="laser_date" label="日期" width="80" />
          <el-table-column prop="seq" label="流水" width="70" />
          <el-table-column prop="tested_at" label="测试时间" width="160" show-overflow-tooltip />
          <el-table-column prop="source_file" label="源文件" min-width="200" show-overflow-tooltip />
          <el-table-column prop="source_host" label="来源" min-width="140" show-overflow-tooltip />
        </el-table>
      </div>
    </el-drawer>

    <el-drawer v-model="ateOpen" title="ATE测试数据" size="780px">
      <div v-loading="ateLoading">
        <div v-if="ateSummary" class="boards-summary">
          <span>合计 {{ ateSummary.total }}</span>
          <el-tag
            type="success"
            size="small"
            class="boards-fail-tag"
            :class="{ active: ateResultFilter === 'PASS' }"
            @click="onClickAtePass"
          >
            PASS {{ ateSummary.pass_count }}
          </el-tag>
          <el-tag
            type="danger"
            size="small"
            class="boards-fail-tag"
            :class="{ active: ateResultFilter === 'FAIL' }"
            @click="onClickAteFail"
          >
            FAIL {{ ateSummary.fail_count }}
          </el-tag>
          <el-tag type="info" size="small">其他 {{ ateSummary.unknown_count }}</el-tag>
        </div>
        <el-input
          v-model="ateKeyword"
          placeholder="输入序列号查询"
          clearable
          style="margin: 8px 0 12px"
          @keyup.enter="reloadAteBoards({ includeItems: true })"
          @clear="reloadAteBoards({ includeItems: true })"
        >
          <template #append>
            <el-button @click="reloadAteBoards({ includeItems: true })">搜索</el-button>
          </template>
        </el-input>
        <el-table
          :data="ateSummary?.items || []"
          size="small"
          border
          stripe
          max-height="520"
          empty-text="暂无 ATE 记录"
        >
          <el-table-column label="序列号" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">
              <el-button link type="primary" @click="openAteReport(row)">{{ row.barcode }}</el-button>
            </template>
          </el-table-column>
          <el-table-column prop="result" label="结果" width="80">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="row.result === 'PASS' ? 'success' : row.result === 'FAIL' ? 'danger' : 'info'"
              >
                {{ row.result }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="part_no" label="料号" width="100" show-overflow-tooltip />
          <el-table-column prop="program_name" label="程序" min-width="120" show-overflow-tooltip />
          <el-table-column prop="tested_at" label="测试时间" width="150" show-overflow-tooltip />
        </el-table>
      </div>
    </el-drawer>

    <el-dialog v-model="codeOpen" :title="`订单 ${codeOrder} 工序编码`" width="860px" destroy-on-close @opened="focusCodeQuery">
      <div style="display: flex; gap: 8px; margin-bottom: 12px; flex-wrap: wrap; align-items: center">
        <el-input
          ref="codeInputRef"
          v-model="codeQ"
          placeholder="扫或输入编码查询"
          clearable
          style="width: 280px"
          @keyup.enter="noop"
          @clear="noop"
        />
        <el-button :disabled="!codeScanShown.length" @click="exportCodeScans">导出本表</el-button>
      </div>
      <div style="display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px">
        <el-button size="small" :type="codeStation === '' ? 'primary' : 'default'" @click="codeStation = ''">
          全部 {{ codeAllCount }}
        </el-button>
        <el-button
          v-for="tab in codeStationTabs"
          :key="tab.code"
          size="small"
          :type="codeStation === tab.code ? 'primary' : 'default'"
          @click="codeStation = tab.code"
        >
          {{ tab.label }} {{ tab.count }}
        </el-button>
      </div>
      <p v-if="codeHitMsg" style="margin: 0 0 12px; font-weight: 600" :style="{ color: codeHitMsg.ok ? '#047857' : '#b91c1c' }">
        {{ codeHitMsg.text }}
      </p>
      <div style="margin-bottom: 8px; font-size: 13px; color: var(--erp-text-muted)">当前列表 {{ codeScanShown.length }} 张</div>
      <el-table v-loading="codeLoading" :data="codeScanShown" border size="small" max-height="420" empty-text="这张订单还没有工序扫码">
        <el-table-column prop="station_label" label="工序" width="100" />
        <el-table-column prop="barcode" label="编码" min-width="200" show-overflow-tooltip />
        <el-table-column prop="model_code" label="料号" width="130" show-overflow-tooltip />
        <el-table-column prop="operator" label="操作人" width="90" />
        <el-table-column prop="scanned_at" label="时间" width="160" />
      </el-table>
    </el-dialog>

    <el-dialog v-model="ateReportOpen" title="ATE测试报告" width="860px" destroy-on-close>
      <div v-loading="ateReportLoading">
        <template v-if="ateReport">
          <el-descriptions :column="2" border size="small" style="margin-bottom: 12px">
            <el-descriptions-item label="序列号">{{ ateReport.barcode }}</el-descriptions-item>
            <el-descriptions-item label="测试结果">
              <el-tag
                size="small"
                :type="ateReport.result === 'PASS' ? 'success' : ateReport.result === 'FAIL' ? 'danger' : 'info'"
              >
                {{ ateReport.result }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item
              v-if="ateReport.work_order_no || ateReport.purchase_no || ateReport.mo_no"
              label="工单号"
            >
              {{ ateReport.work_order_no || ateReport.mo_no || ateReport.purchase_no }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.fixture_no" label="治具号">
              {{ ateReport.fixture_no }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.part_no" label="料号">
              {{ ateReport.part_no }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.program_name" label="测试程序">
              {{ ateReport.program_name }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.started_at" label="开始时间">
              {{ ateReport.started_at }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.ended_at || ateReport.tested_at" label="结束时间">
              {{ ateReport.ended_at || ateReport.tested_at }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.operator" label="测试人员">
              {{ ateReport.operator }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.duration" label="测试耗时">
              {{ ateReport.duration }}
            </el-descriptions-item>
            <el-descriptions-item
              v-if="ateReport.source_folder || ateReport.source_file"
              label="来源文件夹"
              :span="2"
            >
              {{ ateReport.source_folder || '—' }}
            </el-descriptions-item>
            <el-descriptions-item v-if="ateReport.source_file" label="源文件路径" :span="2">
              {{ ateReport.source_file }}
            </el-descriptions-item>
          </el-descriptions>
          <el-table :data="ateReport.items || []" size="small" border stripe max-height="420">
            <el-table-column prop="seq" label="序号" width="56" />
            <el-table-column prop="content" label="内容" min-width="160" show-overflow-tooltip />
            <el-table-column prop="lo" label="下限值" width="100" show-overflow-tooltip />
            <el-table-column prop="meas" label="测量值" width="100" show-overflow-tooltip />
            <el-table-column prop="hi" label="上限值" width="100" show-overflow-tooltip />
            <el-table-column prop="result" label="结果" width="80">
              <template #default="{ row }">
                <el-tag
                  size="small"
                  :type="row.result === 'PASS' ? 'success' : row.result === 'FAIL' ? 'danger' : 'info'"
                >
                  {{ row.result || '—' }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
        </template>
      </div>
      <template #footer>
        <el-button @click="ateReportOpen = false">关闭</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="newOrdersOpen"
      :title="newOrdersDialogTitle"
      width="860px"
      destroy-on-close
    >
      <p style="margin: 0 0 12px; color: var(--erp-text-muted); font-size: 13px">
        客户下单日期在近 {{ newOrdersDays }} 个自然日内（自 {{ newOrdersDateFrom || '—' }} 起）视为新订单。
        <template v-if="newOrdersSyncHint">{{ newOrdersSyncHint }}</template>
      </p>
      <el-table v-loading="newOrdersLoading" :data="newOrdersList" size="small" border stripe max-height="420">
        <el-table-column prop="customer_name" label="客户" width="100" show-overflow-tooltip />
        <el-table-column prop="purchase_no" label="订单号" width="140" show-overflow-tooltip />
        <el-table-column prop="product_goods_no" label="料号" width="110" show-overflow-tooltip />
        <el-table-column prop="product_goods_name" label="品名" min-width="120" show-overflow-tooltip />
        <el-table-column label="数量" width="70" align="right">
          <template #default="{ row }">{{ orderQty(row) }}</template>
        </el-table-column>
        <el-table-column prop="purchase_date" label="下单日期" width="100" />
        <el-table-column prop="expect_arrival_date" label="交期" width="100" />
      </el-table>
      <template #footer>
        <el-button @click="newOrdersOpen = false">关闭</el-button>
        <el-button type="primary" @click="filterToNewOrders">在列表中只看新订单</el-button>
      </template>
    </el-dialog>

    <MoFusionDrawer v-model="fusionOpen" :mo-id="fusionMoId" :title="fusionTitle" />

    <el-dialog
      v-model="pickOpen"
      :title="pickDialogTitle"
      width="720px"
      destroy-on-close
      append-to-body
      @closed="onPickDialogClosed"
    >
      <ScanWarehousePickPanel
        v-if="pickOpen"
        :mount-group="pickGroup"
        lock-group
        :wo-id="pickWoId"
        :wo-barcode="pickWoBarcode"
        auto-open
        :hint="pickHint"
        @completed="onPickCompleted"
      />
    </el-dialog>

    <OrderKitDrawer
      v-model="kitOpen"
      :so-id="kitSoId"
      :so-no="kitSoNo"
      :so-line-ids="kitSoLineIds"
      :initial-result="kitInitialResult"
      @updated="onKitUpdated"
    />

    <el-dialog
      v-model="batchKitResultOpen"
      title="齐套运算明细"
      width="92vw"
      top="4vh"
      destroy-on-close
      append-to-body
      class="batch-kit-result-dialog"
    >
      <div class="batch-kit-result">
        <div class="batch-kit-result-bar">
          <el-tag size="small" type="info" effect="plain">订单 {{ batchKitResult?.order_count || 0 }}</el-tag>
          <el-tag size="small" type="info" effect="plain">成品行 {{ batchKitResult?.line_count || 0 }}</el-tag>
          <el-tag size="small" type="success" effect="plain">齐套 {{ batchKitResult?.ready_count || 0 }}</el-tag>
          <el-tag size="small" type="danger" effect="plain">
            缺料项 {{ batchKitShortCount }}
          </el-tag>
          <span v-if="batchKitResult?.run_at" class="muted">
            运算 {{ String(batchKitResult.run_at).replace('T', ' ').slice(0, 19) }}
          </span>
          <div style="flex: 1" />
          <el-radio-group v-model="batchKitFilter" size="small">
            <el-radio-button value="short">仅缺料</el-radio-button>
            <el-radio-button value="all">全部</el-radio-button>
          </el-radio-group>
          <el-button
            type="primary"
            size="small"
            :disabled="!batchKitFlatRows.length"
            @click="exportBatchKitResult"
          >
            导出明细
          </el-button>
        </div>
        <el-empty
          v-if="!batchKitFlatRows.length"
          :description="batchKitFilter === 'short' ? '本次无缺料项' : '暂无运算明细'"
        />
        <el-table
          v-else
          :data="batchKitShownRows"
          border
          stripe
          size="small"
          max-height="62vh"
        >
          <el-table-column prop="so_no" label="销售单" width="140" show-overflow-tooltip />
          <el-table-column prop="fg_code" label="成品料号" width="130" show-overflow-tooltip />
          <el-table-column prop="fg_name" label="成品名称" min-width="120" show-overflow-tooltip />
          <el-table-column prop="material_code" label="元件料号" width="130" show-overflow-tooltip />
          <el-table-column prop="material_name" label="元件名称" min-width="140" show-overflow-tooltip />
          <el-table-column prop="qty_per" label="单位用量" width="80" align="right" />
          <el-table-column prop="required_qty" label="需求" width="80" align="right" />
          <el-table-column prop="available_qty" label="可用" width="80" align="right" />
          <el-table-column prop="stock_location_label" label="所在仓" min-width="160" show-overflow-tooltip />
          <el-table-column prop="issued_qty" label="已领" width="72" align="right" />
          <el-table-column prop="shortage_qty" label="缺料" width="80" align="right">
            <template #default="{ row }">
              <span :class="{ 'kit-short-qty': Number(row.shortage_qty) > 0 }">{{ row.shortage_qty }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="72" align="center">
            <template #default="{ row }">
              <el-tag
                size="small"
                :type="Number(row.shortage_qty) > 0 ? 'danger' : 'success'"
                effect="plain"
              >
                {{ Number(row.shortage_qty) > 0 ? '缺料' : '够料' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="process" label="工序" width="80" show-overflow-tooltip />
        </el-table>
      </div>
      <template #footer>
        <el-button @click="batchKitResultOpen = false">关闭</el-button>
        <el-button type="primary" :disabled="!batchKitFlatRows.length" @click="exportBatchKitResult">
          导出明细
        </el-button>
      </template>
    </el-dialog>

    <el-drawer
      v-model="flowOpen"
      :title="`订单流程 · ${flowSoNo || (flowSoId ? '#' + flowSoId : '')}`"
      size="720px"
      destroy-on-close
      append-to-body
    >
      <div v-loading="flowLoading" class="order-flow-drawer">
        <SoFlowPanel
          v-if="flowSoId > 0"
          :so-id="flowSoId"
          @need-bom="goBindBomFromFlow"
          @updated="onFlowUpdated"
        />
        <el-empty v-else-if="!flowLoading" description="未关联本系统销售订单，无法显示主链" />
        <div class="order-flow-drawer-foot">
          <el-button size="small" :disabled="!flowSoNo" @click="openCodeQueryFromFlow">工序编码</el-button>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { useEmsDataSync } from '@/composables/useEmsDataSync'
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, ElNotification } from 'element-plus'
import {
  exportOrdersBlob,
  fetchNewOrders,
  fetchOrderCount,
  fetchOrders,
  fetchStatusOptions,
  mergeCustomers,
  updateOrderRemark,
} from '@/api/orders'
import SelectableDocLink from '@/components/SelectableDocLink.vue'
import MoFusionDrawer from '@/components/production/MoFusionDrawer.vue'
import RepairRecordDialog from '@/components/production/RepairRecordDialog.vue'
import ScanWarehousePickPanel from '@/components/scan/ScanWarehousePickPanel.vue'
import { fetchMaterialControlsByPurchase, materialControlAttachmentUrl } from '@/api/materialControls'
import {
  exportOrderAoiYieldExcel,
  fetchAteReport,
  fetchOrderAteBoards,
  fetchOrderBoards,
  fetchOrderIctBoards,
  fetchOrderPreOvenAoiBoards,
  type AteReportDetail,
  type OrderAteBoardSummary,
  type OrderBoardSummary,
  type OrderIctBoardSummary,
  type OrderPreOvenAoiSummary,
} from '@/api/laser'
import { fetchProcessScans, type ProcessScanList, type ProcessStation } from '@/api/processScan'
import { exportInboundDetailBlob, fetchInboundDetail, fetchPackBoxCurrent, isBoxLabelPrinted, onBoxLabelPrinted, openBoxLabelPrint, type InboundScanItem, type PackBoxInfo } from '@/api/packing'
import { fetchSalesIssues } from '@/api/shipping'
import { runSync } from '@/api/sync'
import { fetchFlowOrders } from '@/api/flow'
import { salesOrdersBindPath } from '@/api/sales'
import SoFlowPanel from '@/components/sales/SoFlowPanel.vue'
import StationHubPanel from '@/components/production/StationHubPanel.vue'
import OrderKitDrawer from '@/components/orders/OrderKitDrawer.vue'
import { runMcKitting, type McKittingItem, type McKittingResult } from '@/api/planning'
import { useAuthStore } from '@/stores/auth'
import type { MaterialControl, MaterialControlGroup } from '@/types/materialControl'
import type { CustomerOption, OrderFilters, SrmOrder, StatusOption } from '@/types/order'
import { fmtDay, fmtQty, orderQty } from '@/utils/format'
import { downloadExcel } from '@/utils/exportExcel'

const NOTIFY_KEY = 'ems_last_notified_sync_log_id'

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || route.query.highlight || 0)
  return n > 0 ? n : 0
})
const soInfoBanner = ref('')
const auth = useAuthStore()

const pageTitle = computed(() => '全链路跟踪')
const filtersMore = ref(false)
const canManage = computed(() => {
  const role = auth.user?.role
  return role === 'admin' || role === 'planner' || role === 'pmc'
})

/** 主表/展开共用：工序数量定义（与现场过站 W 站对齐；数量字段仍用现有汇总） */
type StationQtyDef = {
  key: string
  code: string
  short: string
  full: string
  field: keyof SrmOrder
  kind: 'process' | 'device'
  station?: ProcessStation
  device?: 'smt' | 'pre_oven' | 'ict' | 'ate'
}

const stationQtyDefs: StationQtyDef[] = [
  { key: 'prep', code: '预加', short: '预加工', full: '预加工', field: 'prep_qty', kind: 'process', station: 'prep' },
  { key: 'aoi', code: 'AOI', short: 'AOI', full: 'W07 SMT-AOI', field: 'aoi_test_qty', kind: 'device', device: 'smt' },
  { key: 'plugin', code: '插件', short: '插件', full: 'W10 DIP插件', field: 'plugin_qty', kind: 'process', station: 'plugin' },
  {
    key: 'pre_oven',
    code: '炉前',
    short: '炉前AOI',
    full: '炉前AOI',
    field: 'pre_oven_aoi_qty',
    kind: 'device',
    device: 'pre_oven',
  },
  {
    key: 'post_solder',
    code: '后焊',
    short: '后焊',
    full: '后焊/执锡',
    field: 'post_solder_qty',
    kind: 'process',
    station: 'post_solder',
  },
  { key: 'ict', code: 'ICT', short: 'ICT', full: 'W13 ICT测试', field: 'ict_test_qty', kind: 'device', device: 'ict' },
  { key: 'burn', code: '烧录', short: '烧录', full: 'W15 软件烧录', field: 'burn_qty', kind: 'process', station: 'burn' },
  { key: 'ate', code: 'ATE', short: 'ATE', full: 'W16 ATE测试', field: 'ate_test_qty', kind: 'device', device: 'ate' },
  { key: 'coating', code: '涂覆', short: '涂覆', full: 'W17 涂覆', field: 'coating_qty', kind: 'process', station: 'coating' },
  { key: 'assy', code: '组装', short: '组装', full: 'W21 组装投入', field: 'assy_qty', kind: 'process', station: 'assy' },
  {
    key: 'assy_fct',
    code: '整测',
    short: '整测',
    full: 'W24 整机初测',
    field: 'assy_fct_qty',
    kind: 'process',
    station: 'assy_fct',
  },
]

function stationQty(row: SrmOrder, st: StationQtyDef): number {
  return Number(row[st.field] ?? 0) || 0
}

function onStationChip(row: SrmOrder, st: StationQtyDef) {
  // 插件：直接进 DIP 扫码页（勿弹空明细抽屉）
  if (st.key === 'plugin' || st.station === 'plugin') {
    goPluginScan(row)
    return
  }
  if (st.kind === 'process' && st.station) {
    void openProcessList(row, st.station)
    return
  }
  if (st.device === 'smt') void openBoards(row)
  else if (st.device === 'pre_oven') void openStationProgress(row, 'pre_oven', openPreOvenAoiBoards)
  else if (st.device === 'ict') void openIctBoards(row)
  else if (st.device === 'ate') void openStationProgress(row, 'ate', openAteBoards)
}

function goMatPath(row: SrmOrder, path: string) {
  const so = soIdFromStuck(row.stuck_path || '')
  const q = so ? `so_id=${so}` : row.purchase_no ? `q=${encodeURIComponent(row.purchase_no)}` : ''
  router.push(q ? `${path}?${q}` : path)
}

const loading = ref(false)
const syncing = ref(false)
const newOrderCount = ref(0)
const orders = ref<SrmOrder[]>([])
const customers = ref<CustomerOption[]>([])
const statusOptions = ref<StatusOption[]>([])
const page = ref(1)
const pageSize = ref(50)
const total = ref(0)
const newOnlyFilter = ref('all')

const newOrdersOpen = ref(false)
const newOrdersLoading = ref(false)
const newOrdersList = ref<SrmOrder[]>([])
const newOrdersDays = ref(3)
const newOrdersDateFrom = ref('')
const newOrdersSyncHint = ref('')
const newOrdersDialogTitle = computed(() => {
  const n = newOrdersList.value.length
  const totalN = newOrderCount.value
  return totalN ? `新订单（${totalN}）` : n ? `新订单（${n}）` : '新订单'
})

const filters = reactive<OrderFilters>({
  customer_id: '',
  keyword: '',
  completed: 'incomplete',
  srm_status: '',
  receive_filter: 'all',
  workorder_filter: 'all',
  device_data: 'all',
  date_field: 'purchase',
  date_from: '',
  date_to: '',
  controlled: 'all',
  new_only: '',
})

/** 日期范围 ↔ date_from / date_to */
const dateRange = computed({
  get(): [string, string] | null {
    if (filters.date_from && filters.date_to) return [filters.date_from, filters.date_to]
    if (filters.date_from) return [filters.date_from, filters.date_from]
    return null
  },
  set(v: [string, string] | null) {
    if (v && v.length === 2) {
      filters.date_from = v[0] || ''
      filters.date_to = v[1] || ''
    } else {
      filters.date_from = ''
      filters.date_to = ''
    }
  },
})

const processListOpen = ref(false)
const processListLoading = ref(false)
const processListPurchaseNo = ref('')
const processListStation = ref<ProcessStation | ''>('plugin')
const processListKeyword = ref('')
const processListTotal = ref(0)

const inboundOpen = ref(false)
const inboundLoading = ref(false)
const inboundExporting = ref(false)
const inboundLineKey = ref('')
const inboundPurchaseNo = ref('')
const inboundStuckPath = ref('')
const inboundSoId = ref('')
const inboundModel = ref('')
const inboundKeyword = ref('')
const inboundStatusFilter = ref<'all' | 'pending' | 'shipped'>('all')
const inboundPendingCount = ref(0)
const inboundShippedCount = ref(0)
const inboundTotal = ref(0)
const inboundItems = ref<InboundScanItem[]>([])
const inboundBoxes = ref<PackBoxInfo[]>([])
let stopBoxPrintedWatch: (() => void) | undefined
const inboundTitle = computed(() => {
  const head = inboundStatusFilter.value === 'shipped' ? '出货编码' : '入库明细'
  const parts = [head]
  if (inboundPurchaseNo.value) parts.push(inboundPurchaseNo.value)
  if (inboundModel.value) parts.push(inboundModel.value)
  return parts.join(' · ')
})
const inboundExportLabel = computed(() =>
  inboundStatusFilter.value === 'shipped' ? '导出出货明细' : '导出入库明细',
)
const inboundShipDay = ref('')

const processListItems = ref<
  Array<{ id: number; barcode: string; operator?: string | null; scanned_at?: string | null }>
>([])
const processListTitle = computed(() => {
  const names: Record<string, string> = {
    prep: '预加工',
    plugin: '插件',
    post_solder: '后焊',
    coating: '三防',
    burn: '烧录',
    assy: '组装',
    assy_fct: '整机测试',
  }
  const label = names[processListStation.value] || '工序'
  return `${label}扫码 · ${processListPurchaseNo.value || ''}`
})
const savingRemarkKey = ref('')
const remarkDraft = new Map<string, string>()

const controlDrawerOpen = ref(false)
const boardsOpen = ref(false)
const aoiRepairOpen = ref(false)
const aoiRepairRow = ref<{
  barcode: string
  model_code?: string | null
  defect_pairs?: string | null
  defect_phenomenon?: string | null
  defect_summary?: string | null
  defect_detail?: string | null
  aoi_remark?: string | null
} | null>(null)
const aoiRepairRefdes = computed(() => {
  const raw =
    aoiRepairRow.value?.defect_summary ||
    aoiRepairRow.value?.defect_detail ||
    aoiRepairRow.value?.aoi_remark ||
    ''
  // U8(13)、U6(4) / U8_13,U6_4 → U8,U6
  const refs = String(raw)
    .split(/[,;，；、|]/)
    .map((p) => p.trim())
    .map((p) => {
      const m = p.match(/^([A-Za-z]+[0-9A-Za-z]*?)(?:_\d+|\(\d+\))?$/)
      return m ? m[1] : ''
    })
    .filter(Boolean)
  return [...new Set(refs)].join(',')
})
const boardsLoading = ref(false)
const boardsPurchaseNo = ref('')
const boardsCustomerId = ref('')
const boardsKeyword = ref('')
const boardsResultFilter = ref('')
const boardsSummary = ref<OrderBoardSummary | null>(null)
const boardsExporting = ref(false)
const boardsYieldExporting = ref(false)
const preOvenOpen = ref(false)
const preOvenLoading = ref(false)
const preOvenPurchaseNo = ref('')
const preOvenCustomerId = ref('')
const preOvenModelCode = ref('')
const preOvenKeyword = ref('')
const preOvenResultFilter = ref('')
const preOvenSummary = ref<OrderPreOvenAoiSummary | null>(null)
const preOvenExporting = ref(false)
const showPreOvenTable = computed(
  () =>
    !!preOvenKeyword.value.trim() ||
    preOvenResultFilter.value === 'FAIL' ||
    preOvenResultFilter.value === 'PASS',
)
const ictOpen = ref(false)
const ictLoading = ref(false)
const ictPurchaseNo = ref('')
const ictCustomerId = ref('')
const ictModelCode = ref('')
const ictKeyword = ref('')
const ictResultFilter = ref('')
const ictSummary = ref<OrderIctBoardSummary | null>(null)
const ictExporting = ref(false)
const ateOpen = ref(false)
const ateLoading = ref(false)
const atePurchaseNo = ref('')
const ateCustomerId = ref('')
const ateKeyword = ref('')
const ateResultFilter = ref('')
const ateSummary = ref<OrderAteBoardSummary | null>(null)
const ateReportOpen = ref(false)
const ateReportLoading = ref(false)
const ateReport = ref<AteReportDetail | null>(null)
const controlLoading = ref(false)
const controlRows = ref<MaterialControl[]>([])
const controlPurchaseNo = ref('')

let notifyTimer: ReturnType<typeof setInterval> | null = null
let ordersRefreshTimer: ReturnType<typeof setInterval> | null = null
const ORDERS_AUTO_REFRESH_MS = 30_000

const expandedRowKeys = ref<string[]>([])

function onExpandChange(row: SrmOrder, expandedRows: SrmOrder[]) {
  // 受控展开：避免列表静默刷新/重渲染后箭头自动收回
  const keys = (expandedRows || [])
    .map((r) => String(r.line_key || '').trim())
    .filter(Boolean)
  // 兜底：部分 Element Plus 版本 expandedRows 不可靠，按当前行切换
  const lk = String(row?.line_key || '').trim()
  if (lk && keys.length === 0 && !expandedRowKeys.value.includes(lk)) {
    expandedRowKeys.value = [...expandedRowKeys.value, lk]
    return
  }
  if (lk && keys.length === 0 && expandedRowKeys.value.includes(lk)) {
    expandedRowKeys.value = expandedRowKeys.value.filter((k) => k !== lk)
    return
  }
  expandedRowKeys.value = keys
}

const ordersOverlayOpen = computed(
  () =>
    processListOpen.value ||
    inboundOpen.value ||
    controlDrawerOpen.value ||
    boardsOpen.value ||
    preOvenOpen.value ||
    ictOpen.value ||
    ateOpen.value ||
    ateReportOpen.value ||
    newOrdersOpen.value ||
    kitOpen.value ||
    batchKitResultOpen.value ||
    expandedRowKeys.value.length > 0,
)

function startOrdersAutoRefresh() {
  stopOrdersAutoRefresh()
  ordersRefreshTimer = setInterval(() => {
    if (document.visibilityState === 'hidden') return
    if (ordersOverlayOpen.value || loading.value || savingRemarkKey.value) return
    void loadOrders({ quiet: true })
  }, ORDERS_AUTO_REFRESH_MS)
}

function stopOrdersAutoRefresh() {
  if (ordersRefreshTimer) {
    clearInterval(ordersRefreshTimer)
    ordersRefreshTimer = null
  }
}

function kitTagType(status?: string | null) {
  if (status === 'ready') return 'success'
  if (status === 'partial') return 'warning'
  if (status === 'unkit' || status === 'shortage') return 'danger'
  return 'info'
}

function pickTagType(status?: string | null) {
  if (status === 'issued') return 'success'
  if (status === 'partial') return 'warning'
  return 'danger'
}

function pickLinkType(status?: string | null) {
  if (status === 'issued') return 'success'
  if (status === 'partial') return 'warning'
  return 'danger'
}

function pickActionLabel(status?: string | null, label?: string | null) {
  if (status === 'open') return '发料'
  if (status === 'partial') return label || '发料中'
  if (status === 'issued') return label || '已发'
  return label || '发料'
}

const pickOpen = ref(false)
const pickGroup = ref<'SMT' | 'DIP' | 'ASSY'>('SMT')
const pickWoId = ref(0)
const pickWoBarcode = ref('')
const pickHint = ref('')
const pickDialogTitle = computed(() => {
  const g = pickGroup.value === 'ASSY' ? '组装' : pickGroup.value
  return `${g}扫码发出`
})

function canOpenPick(row: SrmOrder) {
  return Number(row.mo_id || 0) > 0 || !!(row.mo_no || row.workorder_no || '').trim()
}

function openPickDialog(row: SrmOrder, group: 'SMT' | 'DIP' | 'ASSY') {
  if (!canOpenPick(row)) {
    ElMessage.warning('本单尚未关联加工单，请先在生产计划下达后再发料')
    return
  }
  pickGroup.value = group
  pickWoId.value = Number(row.mo_id || 0)
  pickWoBarcode.value = String(row.mo_no || row.workorder_no || '').trim()
  const so = String(row.purchase_no || '').trim()
  pickHint.value = so
    ? `订单 ${so} · 发料计划审核后扫物料码，确认后调入${group === 'ASSY' ? '组装' : group}线边仓`
    : `发料计划审核后扫物料码，确认后调入${group === 'ASSY' ? '组装' : group}线边仓`
  pickOpen.value = true
}

function onPickDialogClosed() {
  pickWoId.value = 0
  pickWoBarcode.value = ''
  pickHint.value = ''
}

async function onPickCompleted() {
  pickOpen.value = false
  await loadOrders({ quiet: true })
}

function mcKitLabel(row: SrmOrder) {
  const lab = String(row.mc_kit_status_label || '').trim()
  if (lab && lab !== '—') return lab
  const st = String(row.mc_kit_status || '').trim()
  if (st === 'ready') return '齐套'
  if (st === 'partial') return '部分齐'
  if (st === 'shortage') return '欠料'
  if (st === 'no_bom') return '无BOM'
  if (st === 'empty_bom') return 'BOM空'
  return '未运算'
}

function mcKitTagType(row: SrmOrder) {
  const st = String(row.mc_kit_status || '').trim()
  if (st === 'ready') return 'success'
  if (st === 'partial') return 'warning'
  if (st === 'shortage' || st === 'unkit') return 'danger'
  if (st === 'no_bom' || st === 'empty_bom') return 'info'
  return kitTagType(st || 'pending')
}

const fusionOpen = ref(false)
const fusionMoId = ref(0)
const fusionTitle = ref('全链路')

function openFusion(row: SrmOrder) {
  const id = Number(row.mo_id || 0)
  if (!id) {
    ElMessage.warning('该行还没有关联加工单')
    return
  }
  fusionMoId.value = id
  fusionTitle.value = `全链路 · ${row.purchase_no || ''} ${row.product_goods_no || ''}`
  fusionOpen.value = true
}

/** 入库数 = 待发 + 待审 + 已出库（本地包装扫码） */
function inboundQty(row: SrmOrder) {
  return (
    Number(row.pending_ship_qty || 0) +
    Number(row.awaiting_ship_qty || 0) +
    Number(row.shipped_local_qty || 0)
  )
}

function shortStatus(row: SrmOrder) {
  const internal = (row.internal_status_label || '').trim()
  if (internal) return internal.length > 4 ? `${internal.slice(0, 4)}…` : internal
  const name = (row.srm_status_name || '').trim()
  if (name) return name.length > 4 ? `${name.slice(0, 4)}…` : name
  return row.is_completed ? '结案' : '进行'
}

/** 列表兜底：从 customer_id（如 ems:A139）取客户代码 */
function customerCodeOf(row: SrmOrder) {
  const code = (row.customer_code || '').trim()
  if (code) return code
  const cid = (row.customer_id || '').trim()
  if (!cid) return ''
  const i = cid.indexOf(':')
  return (i >= 0 ? cid.slice(i + 1) : cid).trim().toUpperCase()
}

const highlightKeyword = ref('')

function rowClassName({ row }: { row: SrmOrder }) {
  const classes: string[] = []
  if ((row.pick_smt === 'open' || row.pick_dip === 'open' || row.pick_assy === 'open') && !row.is_completed) {
    classes.push('row-kit-unkit')
  }
  if (row.is_new_order) classes.push('row-new-order')
  const hk = highlightKeyword.value.trim().toLowerCase()
  if (
    hk &&
    [row.purchase_no, row.line_key, row.workorder_no, row.product_goods_no].some((x) =>
      String(x || '')
        .toLowerCase()
        .includes(hk),
    )
  ) {
    classes.push('row-hub-inbox')
  }
  const due = dueBadge(row)
  if (due === 'overdue') classes.push('row-due-overdue')
  else if (due === 'due_soon') classes.push('row-due-soon')
  return classes.join(' ')
}

/** 深链用完后清 URL 时，避免紧跟着的空参数回调把刚填的筛选清掉 */
const suppressDeepLinkClear = ref(false)

async function applyRouteDeepLink() {
  const q = String(route.query.q || route.query.keyword || '').trim()
  const sid = Number(route.query.so_id || route.query.highlight || 0)
  const openMode = String(route.query.open || '')
  const hasDeepLink = !!(q || sid > 0 || openMode)

  // 菜单/页签进入干净 /orders：清掉上次深链残留的单号（keep-alive 会留着）
  if (!hasDeepLink) {
    if (suppressDeepLinkClear.value) {
      suppressDeepLinkClear.value = false
      await loadOrders()
      return
    }
    if (filters.keyword || highlightKeyword.value || soInfoBanner.value) {
      filters.keyword = ''
      highlightKeyword.value = ''
      soInfoBanner.value = ''
    }
    await loadOrders()
    return
  }

  let kw = q
  soInfoBanner.value = ''
  if (sid > 0) {
    try {
      const { fetchSalesOrder } = await import('@/api/sales')
      const so = await fetchSalesOrder(sid)
      kw = kw || (so.external_po_no || so.so_no || '').trim()
      const bits = [
        so.customer_name || '',
        so.so_no ? `销售单 ${so.so_no}` : '',
        so.external_po_no ? `外部PO ${so.external_po_no}` : '',
        so.status_name || so.status || '',
      ].filter(Boolean)
      soInfoBanner.value = bits.length ? `本单：${bits.join(' · ')}` : `本单 #${sid}`
    } catch {
      soInfoBanner.value = `本单销售订单 #${sid}`
    }
  }
  if (kw && filters.keyword !== kw) filters.keyword = kw
  highlightKeyword.value = kw || (sid > 0 ? String(sid) : '')
  // 无深链时也必须拉列表；此前 early return 会导致页面一直空白
  await loadOrders()
  await nextTick()
  const hit = orders.value.find(
    (r) =>
      (kw &&
        [r.purchase_no, r.line_key, r.workorder_no, r.remark].some((x) =>
          String(x || '')
            .toLowerCase()
            .includes(kw.toLowerCase()),
        )) ||
      (sid > 0 && String(r.line_key || '').startsWith(`ems_so|${sid}|`)) ||
      false,
  )
  if (hit) {
    const el = document.querySelector('.row-hub-inbox')
    el?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }
  // open=flow：主链抽屉；open=kit：齐套锁料抽屉；否则只筛本单
  if (sid > 0 && openMode === 'flow') {
    await openOrderFlowBySoId(sid, kw || undefined)
  } else if (sid > 0 && openMode === 'kit') {
    await openOrderKitBySoId(sid, kw || undefined)
  }

  // 一次性深链：用完后从地址栏去掉 q/so_id，避免再切回订单进度又自动带上单号
  const cleaned: Record<string, string> = {}
  for (const [k, v] of Object.entries(route.query)) {
    if (k === 'q' || k === 'keyword' || k === 'so_id' || k === 'highlight' || k === 'open') continue
    if (v == null || Array.isArray(v)) continue
    const s = String(v).trim()
    if (s) cleaned[k] = s
  }
  const same =
    Object.keys(cleaned).length === Object.keys(route.query).length &&
    Object.keys(cleaned).every((k) => String(route.query[k] ?? '') === cleaned[k])
  if (!same) {
    suppressDeepLinkClear.value = true
    await router.replace({ path: route.path, query: cleaned })
  }
}

function dueBadge(row: SrmOrder): '' | 'overdue' | 'due_soon' {
  if (row.is_completed) return ''
  const s = String(row.expect_arrival_date || '').slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return ''
  const due = new Date(`${s}T00:00:00`)
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const diff = Math.round((due.getTime() - today.getTime()) / 86400000)
  if (diff < 0) return 'overdue'
  if (diff <= 2) return 'due_soon'
  return ''
}

const codeOpen = ref(false)
const codeLoading = ref(false)
const codeOrder = ref('')
const codeQ = ref('')
const codeStation = ref<ProcessStation | ''>('')
const codeScanItems = ref<ProcessScanList['items']>([])
const codeInputRef = ref<{ focus?: () => void } | null>(null)

const CODE_STATION_ORDER: Array<{ code: ProcessStation; label: string }> = [
  { code: 'prep', label: '预加工' },
  { code: 'smt', label: 'SMT-AOI' },
  { code: 'plugin', label: '插件' },
  { code: 'pre_oven', label: '炉前AOI' },
  { code: 'post_solder', label: '后焊' },
  { code: 'ict', label: 'ICT' },
  { code: 'burn', label: '烧录' },
  { code: 'ate', label: 'ATE' },
  { code: 'coating', label: '三防' },
  { code: 'assy', label: '组装' },
  { code: 'assy_fct', label: '整机测试' },
]

const codeScanShown = computed(() => {
  const st = codeStation.value
  const q = codeQ.value.trim().toUpperCase()
  return codeScanItems.value.filter((r) => {
    if (st && r.station !== st) return false
    if (q && !(r.barcode || '').toUpperCase().includes(q)) return false
    return true
  })
})

const codeAllCount = computed(() => {
  const q = codeQ.value.trim().toUpperCase()
  if (!q) return codeScanItems.value.length
  return codeScanItems.value.filter((r) => (r.barcode || '').toUpperCase().includes(q)).length
})

const codeStationTabs = computed(() => {
  const q = codeQ.value.trim().toUpperCase()
  const counts = new Map<string, number>()
  for (const row of codeScanItems.value) {
    if (q && !(row.barcode || '').toUpperCase().includes(q)) continue
    const st = row.station || ''
    counts.set(st, (counts.get(st) || 0) + 1)
  }
  return CODE_STATION_ORDER.filter((s) => (counts.get(s.code) || 0) > 0).map((s) => ({
    ...s,
    count: counts.get(s.code) || 0,
  }))
})

const codeHitMsg = computed(() => {
  const q = codeQ.value.trim()
  if (!q || codeLoading.value) return null
  const upper = q.toUpperCase()
  const hits = codeScanItems.value.filter((r) => (r.barcode || '').toUpperCase().includes(upper))
  if (!hits.length) return { ok: false, text: '本单工序扫码里没有这个编码' }
  const stations = [...new Set(hits.map((r) => r.station_label || r.station).filter(Boolean))]
  return { ok: true, text: `本单已扫 · ${stations.join('、')}` }
})

function noop() {
  /* 本地过滤，不重新请求 */
}

function focusCodeQuery() {
  void nextTick(() => codeInputRef.value?.focus?.())
}

const flowOpen = ref(false)
const flowLoading = ref(false)
const flowSoId = ref(0)
const flowSoNo = ref('')

const kitOpen = ref(false)
const kitSoId = ref(0)
/** 行内/勾选运算：限定销售订单行，避免同单其它机型一并运算 */
const kitSoLineIds = ref<number[]>([])
const kitSoNo = ref('')
/** 批量运算结果传入抽屉，避免打开再算一次 */
const kitInitialResult = ref<McKittingResult | null>(null)
/** 打开锁料/运算后记住 line_key→so_id，避免列表重载丢关联 */
const soIdByLineKey = ref<Record<string, number>>({})
type KitLinePatch = {
  mc_kit_status: string
  mc_kit_status_label: string
  material_lock_status: string
  material_lock_status_label: string
  material_lock_no: string
}
/** 按销售订单行(line_id)覆盖齐套列；未锁纯运算刷新后清掉，已锁保留 */
const kitPatchByLineId = ref<Record<number, KitLinePatch>>({})

function clearUnlockedKitPatches() {
  const next: Record<number, KitLinePatch> = {}
  for (const [k, p] of Object.entries(kitPatchByLineId.value)) {
    if (p.material_lock_status === 'posted') next[Number(k)] = p
  }
  kitPatchByLineId.value = next
}

function soIdFromRow(row: SrmOrder): number {
  const sid = Number(row.so_id || 0)
  if (sid > 0) return sid
  const lk = String(row.line_key || '')
  if (lk && soIdByLineKey.value[lk] > 0) return soIdByLineKey.value[lk]
  const m = lk.match(/^ems_so\|(\d+)\|/)
  if (m) return Number(m[1]) || 0
  const stuck = String(row.stuck_path || '')
  const m2 = stuck.match(/so_id=(\d+)/)
  if (m2) return Number(m2[1]) || 0
  return 0
}

/** ems_so|{so_id}|{line_id} → 销售订单行 id */
function soLineIdFromRow(row: SrmOrder): number {
  const lk = String(row.line_key || '').trim()
  const m = lk.match(/^ems_so\|(\d+)\|(\d+)$/)
  if (m) return Number(m[2]) || 0
  const any = Number((row as { so_line_id?: number }).so_line_id || 0)
  return any > 0 ? any : 0
}

function rememberSoIdForRow(row: SrmOrder, sid: number) {
  if (!(sid > 0)) return
  row.so_id = sid
  const lk = String(row.line_key || '').trim()
  if (lk) soIdByLineKey.value[lk] = sid
}

function applyKitPatchesToOrders() {
  const patches = kitPatchByLineId.value
  const soMap = soIdByLineKey.value
  if (!Object.keys(patches).length && !Object.keys(soMap).length) return
  for (const row of orders.value) {
    const lk = String(row.line_key || '').trim()
    if (lk && soMap[lk] > 0 && !(Number(row.so_id || 0) > 0)) {
      row.so_id = soMap[lk]
    }
    const sid = soIdFromRow(row)
    if (sid > 0) row.so_id = sid
    const lid = soLineIdFromRow(row)
    const patch = lid > 0 ? patches[lid] : undefined
    if (!patch) continue
    // 锁料以服务端为准：服务端未锁时丢掉前端「已锁」覆盖，避免误涂同单其它机型
    if (patch.material_lock_status === 'posted' && row.material_lock_status !== 'posted') {
      delete kitPatchByLineId.value[lid]
      continue
    }
    row.mc_kit_status = patch.mc_kit_status
    row.mc_kit_status_label = patch.mc_kit_status_label
    row.material_lock_status = patch.material_lock_status
    row.material_lock_status_label = patch.material_lock_status_label
    row.material_lock_no = patch.material_lock_no
  }
}

async function resolveSoId(row: SrmOrder): Promise<number> {
  const local = soIdFromRow(row)
  if (local > 0) return local
  const pn = String(row.purchase_no || '').trim()
  if (!pn) return 0
  try {
    const res = await fetchFlowOrders({ q: pn, page_size: 20 })
    const items = res.items || []
    const hit =
      items.find((x) => x.so_no === pn) ||
      items.find((x) => pn.includes(x.so_no) || x.so_no.includes(pn))
    return hit?.id || 0
  } catch {
    return 0
  }
}

async function openOrderFlow(row: SrmOrder) {
  flowSoNo.value = row.purchase_no || ''
  flowSoId.value = 0
  flowOpen.value = true
  flowLoading.value = true
  try {
    const sid = await resolveSoId(row)
    flowSoId.value = sid
    if (!sid) ElMessage.warning('未找到本系统销售订单，无法显示主链')
  } finally {
    flowLoading.value = false
  }
}

async function openOrderKit(row: SrmOrder) {
  kitSoNo.value = row.purchase_no || ''
  kitSoId.value = 0
  kitSoLineIds.value = []
  kitInitialResult.value = null
  const sid = await resolveSoId(row)
  kitSoId.value = sid
  if (!sid) {
    ElMessage.warning('未找到本系统销售订单，无法齐套锁料')
    return
  }
  rememberSoIdForRow(row, sid)
  const lineId = soLineIdFromRow(row)
  if (lineId > 0) kitSoLineIds.value = [lineId]
  // 仅当缓存结果正好覆盖本行机型时带入，避免把同单其它机型结果塞进本行抽屉
  const cached = batchKitResult.value
  if (cached?.mode === 'run') {
    const items = (cached.items || []).filter((x) => Number(x.so_id) === sid)
    const focused =
      lineId > 0 ? items.filter((x) => Number(x.line_id) === lineId) : items
    if (focused.length) {
      kitInitialResult.value = { ...cached, items: focused, line_count: focused.length }
    }
  }
  kitOpen.value = true
}

const selectedOrders = ref<SrmOrder[]>([])
const batchKitRunning = ref(false)
const batchKitResultOpen = ref(false)
const batchKitResult = ref<McKittingResult | null>(null)
const batchKitFilter = ref<'all' | 'short'>('short')

type BatchKitFlatRow = {
  so_no: string
  customer_name: string
  fg_code: string
  fg_name: string
  due_date: string
  material_code: string
  material_name: string
  qty_per: number
  required_qty: number
  available_qty: number
  stock_location_label: string
  issued_qty: number
  shortage_qty: number
  process: string
}

function onOrdersSelectionChange(rows: SrmOrder[]) {
  selectedOrders.value = rows || []
}

const batchKitFlatRows = computed((): BatchKitFlatRow[] => {
  const items = batchKitResult.value?.items || []
  const out: BatchKitFlatRow[] = []
  for (const row of items) {
    for (const c of row.components || []) {
      out.push({
        so_no: row.so_no || '',
        customer_name: row.customer_name || '',
        fg_code: row.material_code || '',
        fg_name: row.material_name || '',
        due_date: row.due_date || '',
        material_code: c.material_code || '',
        material_name: c.material_name || '',
        qty_per: Number(c.qty_per) || 0,
        required_qty: Number(c.required_qty) || 0,
        available_qty: Number(c.available_qty) || 0,
        stock_location_label: c.stock_location_label || '',
        issued_qty: Number(c.issued_qty) || 0,
        shortage_qty: Number(c.shortage_qty) || 0,
        process: c.process || '',
      })
    }
  }
  return out
})

const batchKitShownRows = computed(() => {
  if (batchKitFilter.value === 'short') {
    return batchKitFlatRows.value.filter((r) => Number(r.shortage_qty) > 0)
  }
  return batchKitFlatRows.value
})

const batchKitShortCount = computed(
  () => batchKitFlatRows.value.filter((r) => Number(r.shortage_qty) > 0).length,
)

function openLastBatchKitResult() {
  if (!batchKitResult.value) {
    ElMessage.warning('请先批量运算欠料')
    return
  }
  batchKitFilter.value = 'short'
  batchKitResultOpen.value = true
}

function exportBatchKitResult() {
  const rows = batchKitShownRows.value
  if (!rows.length) {
    ElMessage.warning(batchKitFilter.value === 'short' ? '当前无缺料可导出' : '没有可导出的运算明细')
    return
  }
  const stamp = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  const name = `齐套运算明细_${stamp.getFullYear()}${p(stamp.getMonth() + 1)}${p(stamp.getDate())}_${p(stamp.getHours())}${p(stamp.getMinutes())}`
  downloadExcel(
    name,
    [
      '销售单号',
      '客户',
      '成品料号',
      '成品名称',
      '交期',
      '元件料号',
      '元件名称',
      '单位用量',
      '需求',
      '可用库存',
      '所在仓',
      '已领',
      '缺料',
      '状态',
      '工序',
    ],
    rows.map((r) => [
      r.so_no,
      r.customer_name,
      r.fg_code,
      r.fg_name,
      r.due_date,
      r.material_code,
      r.material_name,
      r.qty_per,
      r.required_qty,
      r.available_qty,
      r.stock_location_label,
      r.issued_qty,
      r.shortage_qty,
      Number(r.shortage_qty) > 0 ? '缺料' : '够料',
      r.process,
    ]),
  )
  ElMessage.success(`已导出 ${rows.length} 行`)
}

function aggregateKitFromItems(items: McKittingItem[]) {
  const first = items[0]
  const shortageCount = items.reduce((n, r) => n + (Number(r.shortage_count) || 0), 0)
  let status = first?.kitting_status || ''
  let statusLabel = first?.kitting_status_label || ''
  if (items.length > 1) {
    if (items.every((r) => r.kitting_status === 'ready' || (r.shortage_count || 0) === 0)) {
      status = 'ready'
      statusLabel = '齐套'
    } else if (items.some((r) => (r.shortage_count || 0) > 0 || r.kitting_status === 'shortage')) {
      status = 'partial'
      statusLabel = '部分齐'
    } else if (items.some((r) => r.kitting_status === 'partial')) {
      status = 'partial'
      statusLabel = '部分齐'
    }
  }
  if (!status || status === 'pending') {
    status = shortageCount > 0 ? 'partial' : 'ready'
    statusLabel = shortageCount > 0 ? '部分齐' : '齐套'
  }
  if (!items.length) {
    status = 'no_bom'
    statusLabel = '无运算行'
  }
  const locked = items.some((r) => r.material_lock_status === 'posted')
  return {
    mc_kit_status: status,
    mc_kit_status_label: statusLabel,
    material_lock_status: locked ? 'posted' : first?.material_lock_status || 'none',
    material_lock_status_label: locked
      ? first?.material_lock_status_label || '已锁料'
      : first?.material_lock_status_label || '未锁',
    material_lock_no: first?.material_lock_no || '',
  }
}

/** 勾选几行 → 只运算这几行机型（不因同属一张销售单而把其它机型一并算上） */
async function onBatchKitCompute() {
  const picked = selectedOrders.value
  if (!picked.length) {
    ElMessage.warning('请先勾选要运算的行')
    return
  }
  batchKitRunning.value = true
  try {
    const runnable: SrmOrder[] = []
    const skippedLocked: SrmOrder[] = []
    const bySo = new Map<number, { soNo: string; rows: SrmOrder[]; lineIds: number[] }>()

    for (const row of picked) {
      if (row.material_lock_status === 'posted') {
        skippedLocked.push(row)
        continue
      }
      const sid = await resolveSoId(row)
      if (!(sid > 0)) continue
      rememberSoIdForRow(row, sid)
      const lid = soLineIdFromRow(row)
      if (!(lid > 0)) {
        ElMessage.warning(
          `行 ${row.product_goods_no || row.line_key || '—'} 缺少销售订单行标识，已跳过`,
        )
        continue
      }
      runnable.push(row)
      const cur = bySo.get(sid) || {
        soNo: String(row.purchase_no || '').trim(),
        rows: [] as SrmOrder[],
        lineIds: [] as number[],
      }
      cur.rows.push(row)
      cur.lineIds.push(lid)
      if (!cur.soNo) cur.soNo = String(row.purchase_no || '').trim()
      bySo.set(sid, cur)
    }

    if (skippedLocked.length) {
      ElMessage.warning(`已跳过 ${skippedLocked.length} 行已锁料`)
    }
    if (!runnable.length) {
      ElMessage.warning('没有可运算的勾选行（需关联本系统销售订单行）')
      return
    }

    const alreadyComputed = runnable.filter((r) => {
      const st = String(r.mc_kit_status || '').trim()
      return !!st && st !== 'pending' && r.material_lock_status !== 'posted'
    })
    let rowsToRun = runnable.filter((r) => !alreadyComputed.includes(r))
    if (alreadyComputed.length && !rowsToRun.length) {
      try {
        await ElMessageBox.confirm(
          `勾选的 ${alreadyComputed.length} 行本页已运算过。是否按当前 BOM（含已生效替代料）重新运算？`,
          '按BOM重算',
          { type: 'warning', confirmButtonText: '重算', cancelButtonText: '打开上次明细' },
        )
        rowsToRun = [...alreadyComputed]
      } catch {
        const first = alreadyComputed[0]
        const sid = await resolveSoId(first)
        const lids = alreadyComputed.map(soLineIdFromRow).filter((x) => x > 0)
        kitSoId.value = sid
        kitSoNo.value = String(first.purchase_no || '').trim()
        kitSoLineIds.value = lids
        const cached = batchKitResult.value
        if (cached?.mode === 'run') {
          const focused = (cached.items || []).filter((x) => lids.includes(Number(x.line_id)))
          kitInitialResult.value = focused.length
            ? { ...cached, items: focused, line_count: focused.length }
            : cached
        }
        kitOpen.value = true
        return
      }
    } else if (alreadyComputed.length) {
      try {
        await ElMessageBox.confirm(
          `另有 ${alreadyComputed.length} 行本页已运算过。是否一并按当前 BOM 重算？`,
          '按BOM重算',
          { type: 'info', confirmButtonText: '一并重算', cancelButtonText: '只算未运算' },
        )
        rowsToRun = [...runnable]
      } catch {
        /* 只算未运算 */
      }
    }
    if (!rowsToRun.length) {
      ElMessage.warning('没有可运算的行')
      return
    }

    const toRunSoIds = [
      ...new Set(
        (await Promise.all(rowsToRun.map(async (r) => await resolveSoId(r)))).filter((x) => x > 0),
      ),
    ]
    const toRunLineIds = rowsToRun.map(soLineIdFromRow).filter((x) => x > 0)
    const result = await runMcKitting({
      so_ids: toRunSoIds,
      so_line_ids: toRunLineIds,
    })
    batchKitResult.value = result
    batchKitFilter.value = 'short'
    await nextTick()

    if (toRunSoIds.length === 1) {
      const sid = toRunSoIds[0]
      const meta = bySo.get(sid)
      kitSoId.value = sid
      kitSoNo.value = meta?.soNo || ''
      kitSoLineIds.value = toRunLineIds
      kitInitialResult.value = result
      kitOpen.value = true
    } else {
      kitSoLineIds.value = toRunLineIds
      batchKitResultOpen.value = true
    }

    const pickedKeys = new Set(rowsToRun.map((r) => String(r.line_key || '').trim()).filter(Boolean))
    for (const row of orders.value) {
      const lk = String(row.line_key || '').trim()
      if (!pickedKeys.has(lk)) continue
      const sid = soIdFromRow(row)
      const lid = soLineIdFromRow(row)
      const code = String(row.product_goods_no || '').trim()
      const lineHit =
        (result.items || []).find(
          (it) =>
            (lid > 0 && Number(it.line_id) === lid) ||
            (sid > 0 &&
              Number(it.so_id) === sid &&
              code &&
              String(it.material_code || '').trim() === code),
        ) || undefined
      if (!lineHit) continue
      rememberSoIdForRow(row, Number(lineHit.so_id) || sid)
      row.mc_kit_status = lineHit.kitting_status
      row.mc_kit_status_label = lineHit.kitting_status_label
      row.material_lock_status = lineHit.material_lock_status || 'none'
      row.material_lock_status_label = lineHit.material_lock_status_label || '未锁'
      row.material_lock_no = lineHit.material_lock_no || ''
    }

    const msg = result.cached
      ? `命中缓存：${toRunLineIds.length} 个机型行（勾选范围）`
      : `运算完成：${result.line_count || toRunLineIds.length} 个机型行（勾选 ${toRunLineIds.length}）`
    ElMessage.success(msg)
    if (result.truncated) {
      ElMessage.warning(`已按上限 ${result.order_cap || 40} 张单截断，请缩小勾选`)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '批量运算失败')
  } finally {
    batchKitRunning.value = false
  }
}

async function openOrderKitBySoId(sid: number, soNo?: string) {
  if (!(sid > 0)) return
  kitSoId.value = sid
  kitSoNo.value = soNo || `#${sid}`
  kitSoLineIds.value = []
  kitInitialResult.value = null
  kitOpen.value = true
}

function onKitUpdated(patch?: {
  soId: number
  soNo?: string
  soLineIds?: number[]
  linePatches?: Array<{
    lineId: number
    mc_kit_status: string
    mc_kit_status_label: string
    material_lock_status: string
    material_lock_status_label: string
    material_lock_no: string
  }>
  mc_kit_status: string
  mc_kit_status_label: string
  material_lock_status: string
  material_lock_status_label: string
  material_lock_no: string
}) {
  if (patch?.soId) {
    const sid = Number(patch.soId)
    const soNo = String(patch.soNo || kitSoNo.value || '').trim()
    const focusFromProp = new Set(
      [...(patch.soLineIds || []), ...kitSoLineIds.value].map((x) => Number(x) || 0).filter((x) => x > 0),
    )

    const writeLine = (lineId: number, p: KitLinePatch) => {
      if (!(lineId > 0)) return
      if (p.mc_kit_status === 'pending' && p.material_lock_status !== 'posted') {
        delete kitPatchByLineId.value[lineId]
        return
      }
      kitPatchByLineId.value[lineId] = { ...p }
    }

    if (patch.linePatches?.length) {
      for (const lp of patch.linePatches) {
        writeLine(Number(lp.lineId), {
          mc_kit_status: lp.mc_kit_status,
          mc_kit_status_label: lp.mc_kit_status_label,
          material_lock_status: lp.material_lock_status,
          material_lock_status_label: lp.material_lock_status_label,
          material_lock_no: lp.material_lock_no,
        })
      }
    } else {
      const agg: KitLinePatch = {
        mc_kit_status: patch.mc_kit_status,
        mc_kit_status_label: patch.mc_kit_status_label,
        material_lock_status: patch.material_lock_status || 'none',
        material_lock_status_label: patch.material_lock_status_label || '未锁',
        material_lock_no: patch.material_lock_no || '',
      }
      // 未带分行结果：有焦点行只写焦点行；否则才写同单全部行（整单运算/解锁）
      const targetLids = focusFromProp.size
        ? [...focusFromProp]
        : orders.value
            .filter((row) => {
              const rowSid = soIdFromRow(row)
              const pn = String(row.purchase_no || '').trim()
              return (
                (rowSid > 0 && rowSid === sid) ||
                (soNo && (pn === soNo || pn.includes(soNo) || soNo.includes(pn)))
              )
            })
            .map(soLineIdFromRow)
            .filter((x) => x > 0)
      for (const lid of targetLids) writeLine(lid, agg)
    }

    for (const row of orders.value) {
      const lid = soLineIdFromRow(row)
      const p = lid > 0 ? kitPatchByLineId.value[lid] : undefined
      if (!p) {
        // 回未运算且本行在清理范围内：显式清列
        if (
          patch.mc_kit_status === 'pending' &&
          patch.material_lock_status !== 'posted' &&
          lid > 0 &&
          (focusFromProp.size ? focusFromProp.has(lid) : soIdFromRow(row) === sid)
        ) {
          row.mc_kit_status = 'pending'
          row.mc_kit_status_label = '未运算'
          row.material_lock_status = 'none'
          row.material_lock_status_label = '未锁'
          row.material_lock_no = ''
        }
        continue
      }
      rememberSoIdForRow(row, sid)
      row.mc_kit_status = p.mc_kit_status
      row.mc_kit_status_label = p.mc_kit_status_label
      row.material_lock_status = p.material_lock_status
      row.material_lock_status_label = p.material_lock_status_label
      row.material_lock_no = p.material_lock_no
    }
    applyKitPatchesToOrders()
  }
  void loadOrders({ quiet: true })
}

async function openOrderFlowBySoId(sid: number, soNo?: string) {
  if (!(sid > 0)) return
  flowSoId.value = sid
  flowSoNo.value = soNo || `#${sid}`
  flowOpen.value = true
  flowLoading.value = false
}

function goBindBomFromFlow() {
  if (!(flowSoId.value > 0)) return
  flowOpen.value = false
  router.push(salesOrdersBindPath(flowSoId.value))
}

function onFlowUpdated() {
  void loadOrders({ quiet: true })
}

function openCodeQueryFromFlow() {
  if (!flowSoNo.value) return
  void openCodeQuery({ purchase_no: flowSoNo.value } as SrmOrder)
}

async function openCodeQuery(row: SrmOrder) {
  codeOrder.value = row.purchase_no || ''
  codeQ.value = ''
  codeStation.value = ''
  codeScanItems.value = []
  codeOpen.value = true
  codeLoading.value = true
  try {
    const data = await fetchProcessScans(codeOrder.value, { limit: 10000 })
    codeScanItems.value = data.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载工序编码失败')
  } finally {
    codeLoading.value = false
    focusCodeQuery()
  }
}

function exportCodeScans() {
  if (!codeScanShown.value.length) {
    ElMessage.warning('没有可导出的编码')
    return
  }
  downloadExcel(
    `订单${codeOrder.value}-工序编码.xls`,
    ['工序', '编码', '料号', '操作人', '时间'],
    codeScanShown.value.map((r) => [
      r.station_label || r.station || '',
      r.barcode || '',
      r.model_code || '',
      r.operator || '',
      r.scanned_at || '',
    ]),
    '工序编码',
  )
}

async function loadCustomers() {
  customers.value = await mergeCustomers()
}

async function loadStatusOptions() {
  statusOptions.value = await fetchStatusOptions(filters.customer_id || '')
}

function buildFilterPayload(): OrderFilters {
  const f: OrderFilters = { ...filters }
  if (newOnlyFilter.value === 'yes') f.new_only = 'true'
  else delete f.new_only
  if (routeSoId.value > 0) f.so_id = routeSoId.value
  else delete f.so_id
  return f
}

async function refreshNewOrderCount() {
  try {
    const data = await fetchNewOrders(1)
    newOrderCount.value = data.count || 0
    newOrdersDays.value = data.days || 3
    newOrdersDateFrom.value = data.date_from || ''
  } catch {
    /* ignore */
  }
}

async function openNewOrdersDialog(opts?: { syncHint?: string; items?: SrmOrder[] }) {
  newOrdersOpen.value = true
  newOrdersSyncHint.value = opts?.syncHint || ''
  if (opts?.items?.length) {
    newOrdersList.value = opts.items
    return
  }
  newOrdersLoading.value = true
  try {
    const data = await fetchNewOrders(200)
    newOrdersList.value = data.items || []
    newOrderCount.value = data.count || 0
    newOrdersDays.value = data.days || 3
    newOrdersDateFrom.value = data.date_from || ''
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载新订单失败')
  } finally {
    newOrdersLoading.value = false
  }
}

function filterToNewOrders() {
  newOnlyFilter.value = 'yes'
  newOrdersOpen.value = false
  page.value = 1
  loadOrders()
}

function onNewOnlyChange() {
  page.value = 1
  loadOrders()
}

/** 列表加载代数：翻页/筛选时作废进行中的「补汇总」请求，避免旧数据盖新表 */
let ordersLoadSeq = 0
/** 设备汇总代数：与静默刷新解耦。AOI 入库会推高 rev→静默刷，不能冲掉补汇总 */
let deviceEnrichSeq = 0

function applyOrderRows(rows: SrmOrder[], opts?: { quiet?: boolean; keepDeviceFrom?: Map<string, SrmOrder> }) {
  const quiet = !!opts?.quiet
  const keepFrom = opts?.keepDeviceFrom
  orders.value = rows.map((o) => {
    const drafting = quiet && savingRemarkKey.value !== o.line_key && remarkDraft.has(o.line_key)
    const keepRemark = drafting ? (remarkDraft.get(o.line_key) ?? o.remark ?? '') : o.remark || ''
    remarkDraft.set(o.line_key, keepRemark)
    const prev = keepFrom?.get(o.line_key)
    if (prev) {
      return {
        ...o,
        remark: keepRemark,
        aoi_test_qty: prev.aoi_test_qty ?? o.aoi_test_qty,
        pre_oven_aoi_qty: prev.pre_oven_aoi_qty ?? o.pre_oven_aoi_qty,
        ict_test_qty: prev.ict_test_qty ?? o.ict_test_qty,
        ate_test_qty: prev.ate_test_qty ?? o.ate_test_qty,
        plugin_qty: prev.plugin_qty ?? o.plugin_qty,
        post_solder_qty: prev.post_solder_qty ?? o.post_solder_qty,
        coating_qty: prev.coating_qty ?? o.coating_qty,
        prep_qty: prev.prep_qty ?? o.prep_qty,
        burn_qty: prev.burn_qty ?? o.burn_qty,
        assy_qty: prev.assy_qty ?? o.assy_qty,
        assy_fct_qty: prev.assy_fct_qty ?? o.assy_fct_qty,
        tooling_registered_count: prev.tooling_registered_count ?? o.tooling_registered_count,
        tooling_complete: prev.tooling_complete ?? o.tooling_complete,
        tooling_status: prev.tooling_status ?? o.tooling_status,
        tooling_status_label: prev.tooling_status_label ?? o.tooling_status_label,
      }
    }
    return { ...o, remark: keepRemark }
  })
  applyKitPatchesToOrders()
}

function mergeDeviceStats(richByKey: Map<string, SrmOrder>) {
  orders.value = orders.value.map((o) => {
    const rich = richByKey.get(o.line_key)
    if (!rich) return o
    return {
      ...o,
      aoi_test_qty: rich.aoi_test_qty,
      pre_oven_aoi_qty: rich.pre_oven_aoi_qty,
      ict_test_qty: rich.ict_test_qty,
      ate_test_qty: rich.ate_test_qty,
      plugin_qty: rich.plugin_qty,
      post_solder_qty: rich.post_solder_qty,
      coating_qty: rich.coating_qty,
      prep_qty: rich.prep_qty,
      burn_qty: rich.burn_qty,
      assy_qty: rich.assy_qty,
      assy_fct_qty: rich.assy_fct_qty,
      tooling_registered_count: rich.tooling_registered_count,
      tooling_complete: rich.tooling_complete,
      tooling_status: rich.tooling_status,
      tooling_status_label: rich.tooling_status_label,
      control_nos: rich.control_nos,
      control_draft_nos: rich.control_draft_nos,
      is_controlled: rich.is_controlled,
      has_control: rich.has_control,
      in_plan: rich.in_plan,
      plan_status: rich.plan_status,
      plan_status_label: rich.plan_status_label,
      stuck_label: rich.stuck_label,
      stuck_path: rich.stuck_path,
      stuck_station: rich.stuck_station,
      mo_id: rich.mo_id,
      mo_no: rich.mo_no,
      mo_issued_sets: rich.mo_issued_sets,
      mo_fg_qty: rich.mo_fg_qty,
      mo_qty: rich.mo_qty,
      customer_kit_status: rich.customer_kit_status ?? o.customer_kit_status,
      customer_kit_status_label: rich.customer_kit_status_label ?? o.customer_kit_status_label,
      collected_sets_qty: rich.collected_sets_qty ?? o.collected_sets_qty,
      pick_smt: rich.pick_smt,
      pick_smt_label: rich.pick_smt_label,
      pick_dip: rich.pick_dip,
      pick_dip_label: rich.pick_dip_label,
      pick_assy: rich.pick_assy,
      pick_assy_label: rich.pick_assy_label,
    }
  })
}

async function loadOrders(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet
  // 静默刷新不递增 loadSeq，避免冲掉正在进行的设备汇总（AOI 入库频繁推 rev）
  const seq = quiet ? ordersLoadSeq : ++ordersLoadSeq
  if (!quiet) {
    deviceEnrichSeq += 1
    loading.value = true
    // 主动翻页/筛选/刷新：收起展开；清掉未锁的临时齐套覆盖
    expandedRowKeys.value = []
    clearUnlockedKitPatches()
  }
  const enrichSeq = deviceEnrichSeq
  try {
    const f = buildFilterPayload()
    const pageNow = page.value
    const sizeNow = pageSize.value
    // 始终带 AOI/ICT 等设备汇总（不含齐套现算）。静默刷新若关掉 device_stats，
    // 会用 keepDeviceFrom 把旧 AOI 钉死，机台已进库页面仍不涨。
    const [rows, countRes] = await Promise.all([
      fetchOrders({
        ...f,
        page: pageNow,
        page_size: sizeNow,
        include_device_stats: true,
        include_live_kit: false,
      } as any),
      fetchOrderCount(f),
    ])
    if (!quiet && seq !== ordersLoadSeq) return
    applyOrderRows(rows, { quiet })
    total.value = countRes.total
    if (!quiet) loading.value = false

    // 齐套仍用订单存值，不在列表自动现算
    if (!quiet) {
      void refreshNewOrderCount()
    }
  } catch (e) {
    if (!quiet && seq === ordersLoadSeq) {
      ElMessage.error(e instanceof Error ? e.message : '加载失败')
    }
  } finally {
    if (!quiet && seq === ordersLoadSeq) loading.value = false
  }
}

function onSearch() {
  page.value = 1
  expandedRowKeys.value = []
  loadOrders()
}

function onReset() {
  filters.customer_id = ''
  filters.keyword = ''
  filters.completed = 'incomplete'
  filters.srm_status = ''
  filters.receive_filter = 'all'
  filters.workorder_filter = 'all'
  filters.device_data = 'all'
  filters.date_field = 'purchase'
  filters.date_from = ''
  filters.date_to = ''
  filters.controlled = 'all'
  filters.new_only = ''
  newOnlyFilter.value = 'all'
  page.value = 1
  loadStatusOptions()
  loadOrders()
}

function controlAttachmentHref(id: number) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const base = materialControlAttachmentUrl(id)
  return token ? `${base}?access_token=${encodeURIComponent(token)}` : base
}

/** 订单详情只展示「本工单所在机型组」的换料，避免串入同单其他机型 */
function groupsForPurchase(c: MaterialControl): MaterialControlGroup[] {
  const pn = controlPurchaseNo.value
  if (c.groups?.length) {
    return c.groups.filter((g) => (g.orders || []).some((o) => o.purchase_no === pn))
  }
  // 旧数据无 groups：仅当本工单在 orders 里时展示扁平换料
  const hit = (c.orders || []).some((o) => o.purchase_no === pn)
  if (!hit) return []
  return [
    {
      model_code: c.model_code || '—',
      orders: c.orders || [],
      changes: c.changes || [],
    },
  ]
}

function controlAddSummary(c: MaterialControl) {
  const groups = c.groups?.length ? c.groups : [{ changes: c.changes || [] }]
  const codes = new Set<string>()
  for (const g of groups) {
    for (const ch of g.changes || []) {
      const code = (ch.add_code || '').trim()
      if (code) codes.add(code)
    }
  }
  return [...codes].join('、') || '—'
}

function formatControlDt(v?: string | null) {
  if (!v) return '—'
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return String(v).replace('T', ' ').slice(0, 19)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

async function openControlDetail(row: SrmOrder) {
  controlPurchaseNo.value = row.purchase_no
  controlDrawerOpen.value = true
  controlLoading.value = true
  controlRows.value = []
  try {
    controlRows.value = await fetchMaterialControlsByPurchase(
      row.purchase_no,
      row.product_goods_no || undefined,
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载管制详情失败')
  } finally {
    controlLoading.value = false
  }
}

async function openBoards(row: SrmOrder) {
  boardsPurchaseNo.value = row.purchase_no
  boardsCustomerId.value = row.customer_id || filters.customer_id || ''
  boardsKeyword.value = ''
  // 默认只看待修板；点编码登记维修
  boardsResultFilter.value = 'FAIL'
  boardsOpen.value = true
  await reloadBoards()
  if (!(boardsSummary.value?.fail_count || 0)) {
    ElMessage.info('本单暂无待修板，可点 PASS 看合格明细')
  }
}

function openAoiRepairDialog(row: {
  barcode: string
  model_code?: string | null
  defect_pairs?: string | null
  defect_phenomenon?: string | null
  defect_summary?: string | null
  defect_detail?: string | null
  aoi_remark?: string | null
}) {
  aoiRepairRow.value = row
  aoiRepairOpen.value = true
}

async function onAoiRepairSaved() {
  await reloadBoards()
}

async function reloadBoards(_opts: { includeItems?: boolean } = {}) {
  if (!boardsPurchaseNo.value) return
  const filter = boardsResultFilter.value
  boardsLoading.value = true
  try {
    boardsSummary.value = await fetchOrderBoards(
      boardsPurchaseNo.value,
      boardsCustomerId.value,
      boardsKeyword.value,
      {
        result: filter,
        includeItems: true,
        // 明细默认上限 500，避免一次渲染数千行卡死抽屉
        limit: 500,
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载板码失败')
  } finally {
    boardsLoading.value = false
  }
}

async function onSearchBoards() {
  const kw = boardsKeyword.value.trim()
  if (!kw) {
    ElMessage.warning('请输入要查询的条码')
    return
  }
  boardsResultFilter.value = ''
  await reloadBoards({ includeItems: true })
}

async function onClickPass() {
  if (!boardsSummary.value?.pass_count) {
    ElMessage.info('本单暂无 PASS 板码')
    return
  }
  boardsKeyword.value = ''
  boardsResultFilter.value = boardsResultFilter.value === 'PASS' ? '' : 'PASS'
  if (!boardsResultFilter.value) {
    await reloadBoards({ includeItems: false })
    return
  }
  await reloadBoards({ includeItems: true })
}

async function onClickFail() {
  if (!boardsSummary.value?.fail_count) {
    ElMessage.info('本单暂无待修板')
    return
  }
  boardsKeyword.value = ''
  // 待修清单：保持 FAIL 过滤，再点一次仍刷新待修（不切回全部混显）
  boardsResultFilter.value = 'FAIL'
  await reloadBoards({ includeItems: true })
}

async function onClearBoardsSearch() {
  boardsKeyword.value = ''
  if (boardsResultFilter.value !== 'FAIL' && boardsResultFilter.value !== 'PASS') {
    await reloadBoards({ includeItems: false })
  }
}

async function onClearBoardsDetail() {
  boardsKeyword.value = ''
  boardsResultFilter.value = ''
  await reloadBoards({ includeItems: false })
}

async function onExportAoiYield() {
  if (!boardsPurchaseNo.value) return
  if (!(boardsSummary.value?.total || 0)) {
    ElMessage.info('本单暂无 AOI 数据可导出')
    return
  }
  boardsYieldExporting.value = true
  try {
    const { blob, filename } = await exportOrderAoiYieldExcel(boardsPurchaseNo.value)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success('已导出良率统计表')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    boardsYieldExporting.value = false
  }
}

async function onExportFail() {
  if (!boardsPurchaseNo.value) return
  if (!(boardsSummary.value?.fail_count || 0)) {
    ElMessage.info('本单暂无不良板码可导出')
    return
  }
  boardsExporting.value = true
  try {
    let items = boardsSummary.value?.items || []
    const needFetch =
      boardsResultFilter.value !== 'FAIL' || !items.length || items.some((x) => x.result !== 'FAIL')
    if (needFetch) {
      const data = await fetchOrderBoards(boardsPurchaseNo.value, boardsCustomerId.value, '', {
        result: 'FAIL',
        includeItems: true,
        limit: 20000,
      })
      items = data.items || []
    }
    if (!items.length) {
      ElMessage.info('未找到不良明细')
      return
    }
    const headers = ['采购订单号', 'PCBA编码', 'AOI', '面', '日期', '流水', '测试时间', '机台', '源文件']
    const lines = [
      headers.join(','),
      ...items.map((r) =>
        [
          boardsPurchaseNo.value,
          r.barcode || '',
          r.result || '',
          r.side || '',
          r.laser_date || '',
          r.seq ?? '',
          r.tested_at || '',
          r.machine || '',
          r.source_file || '',
        ]
          .map((c) => `"${String(c).replace(/"/g, '""')}"`)
          .join(','),
      ),
    ]
    const blob = new Blob(['\uFEFF' + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `SMT-AOI-FAIL_${boardsPurchaseNo.value}.csv`
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success(`已导出 ${items.length} 条 FAIL`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    boardsExporting.value = false
  }
}

async function openPreOvenAoiBoards(row: SrmOrder) {
  preOvenPurchaseNo.value = row.purchase_no
  preOvenCustomerId.value = row.customer_id || filters.customer_id || ''
  preOvenModelCode.value = (row.product_goods_no || '').trim()
  preOvenKeyword.value = ''
  preOvenResultFilter.value = ''
  preOvenOpen.value = true
  await reloadPreOvenBoards({ includeItems: false })
}

async function reloadPreOvenBoards(opts: { includeItems?: boolean } = {}) {
  if (!preOvenPurchaseNo.value) return
  const filter = preOvenResultFilter.value
  const wantItems =
    opts.includeItems === true ||
    !!preOvenKeyword.value.trim() ||
    filter === 'FAIL' ||
    filter === 'PASS'
  preOvenLoading.value = true
  try {
    preOvenSummary.value = await fetchOrderPreOvenAoiBoards(
      preOvenPurchaseNo.value,
      preOvenCustomerId.value,
      preOvenKeyword.value,
      {
        result: filter,
        includeItems: wantItems,
        limit: 5000,
        modelCode: preOvenModelCode.value,
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载炉前AOI板码失败')
  } finally {
    preOvenLoading.value = false
  }
}

async function onSearchPreOven() {
  const kw = preOvenKeyword.value.trim()
  if (!kw) {
    ElMessage.warning('请输入要查询的条码')
    return
  }
  preOvenResultFilter.value = ''
  await reloadPreOvenBoards({ includeItems: true })
}

async function onClickPreOvenPass() {
  if (!preOvenSummary.value?.pass_count) {
    ElMessage.info('本单暂无 PASS 板码')
    return
  }
  preOvenKeyword.value = ''
  preOvenResultFilter.value = preOvenResultFilter.value === 'PASS' ? '' : 'PASS'
  if (!preOvenResultFilter.value) {
    await reloadPreOvenBoards({ includeItems: false })
    return
  }
  await reloadPreOvenBoards({ includeItems: true })
}

async function onClickPreOvenFail() {
  if (!preOvenSummary.value?.fail_count) {
    ElMessage.info('本单暂无不良板码')
    return
  }
  preOvenKeyword.value = ''
  preOvenResultFilter.value = preOvenResultFilter.value === 'FAIL' ? '' : 'FAIL'
  if (!preOvenResultFilter.value) {
    await reloadPreOvenBoards({ includeItems: false })
    return
  }
  await reloadPreOvenBoards({ includeItems: true })
}

async function onClearPreOvenSearch() {
  preOvenKeyword.value = ''
  if (preOvenResultFilter.value !== 'FAIL' && preOvenResultFilter.value !== 'PASS') {
    await reloadPreOvenBoards({ includeItems: false })
  }
}

async function onClearPreOvenDetail() {
  preOvenKeyword.value = ''
  preOvenResultFilter.value = ''
  await reloadPreOvenBoards({ includeItems: false })
}

async function onExportPreOvenFail() {
  if (!preOvenPurchaseNo.value) return
  if (!(preOvenSummary.value?.fail_count || 0)) {
    ElMessage.info('本单暂无不良板码可导出')
    return
  }
  preOvenExporting.value = true
  try {
    let items = preOvenSummary.value?.items || []
    const needFetch =
      preOvenResultFilter.value !== 'FAIL' || !items.length || items.some((x) => x.result !== 'FAIL')
    if (needFetch) {
      const data = await fetchOrderPreOvenAoiBoards(
        preOvenPurchaseNo.value,
        preOvenCustomerId.value,
        '',
        {
          result: 'FAIL',
          includeItems: true,
          limit: 20000,
          modelCode: preOvenModelCode.value,
        },
      )
      items = data.items || []
    }
    if (!items.length) {
      ElMessage.info('未找到不良明细')
      return
    }
    const headers = ['采购订单号', '料号', 'PCBA编码', 'AOI', '面', '日期', '流水', '测试时间', '机台', '源文件']
    const lines = [
      headers.join(','),
      ...items.map((r) =>
        [
          preOvenPurchaseNo.value,
          r.model_code || preOvenModelCode.value,
          r.barcode || '',
          r.result || '',
          r.side || '',
          r.laser_date || '',
          r.seq ?? '',
          r.tested_at || '',
          r.machine || '',
          r.source_file || '',
        ]
          .map((c) => `"${String(c).replace(/"/g, '""')}"`)
          .join(','),
      ),
    ]
    const blob = new Blob(['\uFEFF' + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `炉前AOI-FAIL_${preOvenPurchaseNo.value}.csv`
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success(`已导出 ${items.length} 条 FAIL`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    preOvenExporting.value = false
  }
}

async function openIctBoards(row: SrmOrder) {
  ictPurchaseNo.value = row.purchase_no
  ictCustomerId.value = row.customer_id || filters.customer_id || ''
  ictModelCode.value = (row.product_goods_no || '').trim()
  ictKeyword.value = ''
  ictResultFilter.value = ''
  ictOpen.value = true
  await reloadIctBoards()
}

async function reloadIctBoards(_opts: { includeItems?: boolean } = {}) {
  if (!ictPurchaseNo.value) return
  ictLoading.value = true
  try {
    ictSummary.value = await fetchOrderIctBoards(
      ictPurchaseNo.value,
      ictCustomerId.value,
      ictKeyword.value,
      {
        result: ictResultFilter.value,
        includeItems: true,
        // 明细默认上限 500，避免一次渲染数千行卡死抽屉
        limit: 500,
        modelCode: ictModelCode.value,
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载 ICT 板码失败')
  } finally {
    ictLoading.value = false
  }
}

async function onSearchIctBoards() {
  const kw = ictKeyword.value.trim()
  if (!kw) {
    ElMessage.warning('请输入要查询的条码')
    return
  }
  ictResultFilter.value = ''
  await reloadIctBoards()
}

async function onClickIctPass() {
  if (!ictSummary.value?.pass_count) {
    ElMessage.info('本单暂无 PASS 板码')
    return
  }
  ictKeyword.value = ''
  ictResultFilter.value = ictResultFilter.value === 'PASS' ? '' : 'PASS'
  await reloadIctBoards()
}

async function onClickIctFail() {
  if (!ictSummary.value?.fail_count) {
    ElMessage.info('本单暂无不良板码')
    return
  }
  ictKeyword.value = ''
  ictResultFilter.value = ictResultFilter.value === 'FAIL' ? '' : 'FAIL'
  await reloadIctBoards()
}

async function onClearIctSearch() {
  ictKeyword.value = ''
  await reloadIctBoards()
}

async function onClearIctDetail() {
  ictKeyword.value = ''
  ictResultFilter.value = ''
  await reloadIctBoards()
}

async function openAteBoards(row: SrmOrder) {
  atePurchaseNo.value = row.purchase_no
  ateCustomerId.value = row.customer_id || filters.customer_id || ''
  ateKeyword.value = ''
  ateResultFilter.value = ''
  ateOpen.value = true
  await reloadAteBoards({ includeItems: true })
}

async function reloadAteBoards(opts: { includeItems?: boolean } = {}) {
  if (!atePurchaseNo.value) return
  ateLoading.value = true
  try {
    ateSummary.value = await fetchOrderAteBoards(
      atePurchaseNo.value,
      ateCustomerId.value,
      ateKeyword.value,
      {
        result: ateResultFilter.value,
        includeItems: opts.includeItems !== false,
        limit: 5000,
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载 ATE 数据失败')
  } finally {
    ateLoading.value = false
  }
}

async function onClickAtePass() {
  ateResultFilter.value = ateResultFilter.value === 'PASS' ? '' : 'PASS'
  await reloadAteBoards({ includeItems: true })
}

async function onClickAteFail() {
  if (!ateSummary.value?.fail_count && ateResultFilter.value !== 'FAIL') {
    ElMessage.info('本单暂无 FAIL')
    return
  }
  ateResultFilter.value = ateResultFilter.value === 'FAIL' ? '' : 'FAIL'
  await reloadAteBoards({ includeItems: true })
}

async function openAteReport(row: { id: number; barcode: string }) {
  ateReportOpen.value = true
  ateReportLoading.value = true
  ateReport.value = null
  try {
    ateReport.value = await fetchAteReport(row.id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载报告失败')
    ateReportOpen.value = false
  } finally {
    ateReportLoading.value = false
  }
}

async function onExportIctFail() {
  if (!ictPurchaseNo.value) return
  if (!(ictSummary.value?.fail_count || 0)) {
    ElMessage.info('本单暂无不良板码可导出')
    return
  }
  ictExporting.value = true
  try {
    let items = ictSummary.value?.items || []
    const needFetch =
      ictResultFilter.value !== 'FAIL' || !items.length || items.some((x) => x.result !== 'FAIL')
    if (needFetch) {
      const data = await fetchOrderIctBoards(ictPurchaseNo.value, ictCustomerId.value, '', {
        result: 'FAIL',
        includeItems: true,
        limit: 20000,
        modelCode: ictModelCode.value,
      })
      items = data.items || []
    }
    if (!items.length) {
      ElMessage.info('未找到不良明细')
      return
    }
    const headers = ['采购订单号', '料号', '条码', 'ICT', '板名', '机台', '测试时间', '主机', '源文件']
    const lines = [
      headers.join(','),
      ...items.map((r) =>
        [
          ictPurchaseNo.value,
          r.model_code || ictModelCode.value,
          r.barcode || '',
          r.result || '',
          r.board_name || '',
          r.machine_id || '',
          r.tested_at || '',
          r.source_host || '',
          r.source_file || '',
        ]
          .map((c) => `"${String(c).replace(/"/g, '""')}"`)
          .join(','),
      ),
    ]
    const blob = new Blob(['\uFEFF' + lines.join('\n')], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `ICT-FAIL_${ictPurchaseNo.value}.csv`
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success(`已导出 ${items.length} 条 FAIL`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    ictExporting.value = false
  }
}

async function onCustomerChange() {
  page.value = 1
  await loadStatusOptions()
  loadOrders()
}

function onPageChange() {
  expandedRowKeys.value = []
  loadOrders()
}

function onPageSizeChange() {
  page.value = 1
  expandedRowKeys.value = []
  loadOrders()
}

async function onExport() {
  try {
    const { blob, filename } = await exportOrdersBlob(buildFilterPayload())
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

async function onSync() {
  syncing.value = true
  try {
    const res = await runSync()
    if (res.status === 'failed' || res.status === 'running') {
      ElMessage.error(res.message || '同步失败')
    } else if (res.status === 'partial') {
      ElMessage.warning(res.message || '部分同步成功')
    } else {
      ElMessage.success(res.message || '同步完成')
    }
    if (res.sync_log_id) {
      localStorage.setItem(NOTIFY_KEY, String(res.sync_log_id))
    }
    await loadCustomers()
    await loadOrders()
    const n = Number(res.new_orders_count || 0)
    if (n > 0) {
      ElNotification({
        title: '新订单提醒',
        message: `本次同步新增 ${n} 条，点击「新订单」查看近3天列表`,
        type: 'warning',
        duration: 8000,
        onClick: () => openNewOrdersDialog({ syncHint: `（含本次同步新增 ${n} 条）` }),
      })
      await openNewOrdersDialog({ syncHint: `（含本次同步新增 ${n} 条）` })
    } else {
      await refreshNewOrderCount()
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '同步失败')
  } finally {
    syncing.value = false
  }
}

function canOpenShipDetail(row: SrmOrder) {
  if ((row.shipped_local_qty || 0) > 0) return true
  const name = (row.srm_status_name || '').trim()
  return name.includes('部分出货') || name.includes('出货')
}

function soIdFromStuck(path: string): string {
  const m = (path || '').match(/[?&]so_id=(\d+)/)
  return m?.[1] || ''
}

async function openInboundDetail(row: SrmOrder) {
  inboundLineKey.value = row.line_key
  inboundPurchaseNo.value = row.purchase_no || ''
  inboundStuckPath.value = row.stuck_path || ''
  inboundSoId.value = soIdFromStuck(row.stuck_path || '')
  inboundModel.value = row.product_goods_no || ''
  inboundKeyword.value = ''
  inboundStatusFilter.value = 'all'
  inboundShipDay.value = ''
  inboundOpen.value = true
  await reloadInboundDetail()
}

/** 部分出货 / 累计发 / 今日发：只看出货板码 */
async function openShipDetail(row: SrmOrder, mode: 'shipped' | 'today') {
  inboundLineKey.value = row.line_key
  inboundPurchaseNo.value = row.purchase_no || ''
  inboundStuckPath.value = row.stuck_path || ''
  inboundSoId.value = soIdFromStuck(row.stuck_path || '')
  inboundModel.value = row.product_goods_no || ''
  inboundKeyword.value = ''
  inboundStatusFilter.value = 'shipped'
  inboundShipDay.value = mode === 'today' ? new Date().toISOString().slice(0, 10) : ''
  inboundOpen.value = true
  await reloadInboundDetail()
}

function onInboundStatusFilter(st: 'all' | 'pending' | 'shipped') {
  inboundStatusFilter.value = st
  if (st !== 'shipped') inboundShipDay.value = ''
  void reloadInboundDetail()
}

function inboundBoxStatus(status?: string) {
  const s = (status || '').trim()
  if (s === 'open') return '装箱中'
  if (s === 'sealed') return '已封待发'
  if (s === 'awaiting') return '已发待审'
  if (s === 'shipped') return '已发货'
  return s || '—'
}

function printInboundBox(boxNo?: string | null) {
  if (boxNo) openBoxLabelPrint(boxNo)
}

function openBoxTrace(boxNo: string) {
  const no = String(boxNo || '').trim()
  if (!no) return
  window.open(`/static/box_trace.html?no=${encodeURIComponent(no)}`, '_blank')
}

async function reloadInboundDetail() {
  if (!inboundLineKey.value) return
  inboundLoading.value = true
  try {
    const [data, boxState] = await Promise.all([
      fetchInboundDetail(inboundLineKey.value, {
        status: inboundStatusFilter.value,
        keyword: inboundKeyword.value,
        limit: 10000,
      }),
      fetchPackBoxCurrent(inboundLineKey.value).catch(() => null),
    ])
    inboundPendingCount.value = data.pending_count || 0
    inboundShippedCount.value = data.shipped_count || 0
    inboundTotal.value = data.total || 0
    let items = data.items || []
    const day = inboundShipDay.value
    if (day) {
      items = items.filter((x) => String(x.shipped_at || '').slice(0, 10) === day)
      inboundTotal.value = items.length
    }
    inboundItems.value = items
    inboundBoxes.value = boxState?.records || boxState?.sealed_boxes || []
    if (!inboundPurchaseNo.value && data.purchase_no) inboundPurchaseNo.value = data.purchase_no
    if (!inboundModel.value && data.model_code) inboundModel.value = data.model_code
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载入库明细失败')
  } finally {
    inboundLoading.value = false
  }
}

async function onExportInbound() {
  if (!inboundLineKey.value) return
  // 今日发按当前列表本地导出，避免把历史出货一起导出
  if (inboundShipDay.value) {
    const rows = inboundItems.value
    if (!rows.length) {
      ElMessage.warning('没有可导出的出货编码')
      return
    }
    downloadExcel(
      `订单${inboundPurchaseNo.value || ''}_出货${inboundShipDay.value}`,
      ['条码', '箱号', '状态', '操作人', '入库时间', '出库时间'],
      rows.map((r) => [
        r.barcode,
        r.box_no || '',
        r.status_label || r.status,
        r.operator || '',
        r.scanned_at || '',
        r.shipped_at || '',
      ]),
      '出货编码',
    )
    ElMessage.success(`已导出 ${rows.length} 条`)
    return
  }
  inboundExporting.value = true
  try {
    const { blob, filename } = await exportInboundDetailBlob(inboundLineKey.value, {
      status: inboundStatusFilter.value,
      keyword: inboundKeyword.value,
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success(inboundStatusFilter.value === 'shipped' ? '已导出出货明细' : '已导出入库明细')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    inboundExporting.value = false
  }
}

function openPackRecords() {
  const q = inboundPurchaseNo.value.trim()
  const query: Record<string, string> = {}
  if (q) query.q = q
  if (inboundSoId.value) query.so_id = inboundSoId.value
  void router.push({ path: '/warehouse/pack-boxes', query })
}

async function openSalesIssue() {
  const stuck = inboundStuckPath.value.trim()
  if (stuck.includes('/shipping/issues')) {
    const withPack = stuck.includes('pack=') ? stuck : stuck + (stuck.includes('?') ? '&' : '?') + 'pack=1'
    await router.push(withPack)
    return
  }
  const q = inboundPurchaseNo.value.trim()
  const sid = inboundSoId.value || soIdFromStuck(stuck)
  if (q) {
    try {
      const { items } = await fetchSalesIssues({ q })
      const hit = (items || []).find((x) => x.status !== 'void')
      if (hit) {
        await router.push({
          path: '/shipping/issues',
          query: {
            id: String(hit.id),
            q,
            pack: '1',
            ...(hit.so_id || sid ? { so_id: String(hit.so_id || sid) } : {}),
          },
        })
        return
      }
    } catch {
      /* fall through */
    }
  }
  const query: Record<string, string> = { pack: '1' }
  if (q) query.q = q
  if (sid) query.so_id = sid
  await router.push({ path: '/shipping/issues', query })
}

function openSalesDelivery() {
  const stuck = inboundStuckPath.value.trim()
  if (stuck.includes('/shipping/deliveries')) {
    void router.push(stuck)
    return
  }
  // 待发货时 stuck 常落在出库单（尚未建发货）——仍先去出库
  if (stuck.includes('/shipping/issues')) {
    void router.push(stuck)
    return
  }
  const q = inboundPurchaseNo.value.trim()
  const sid = inboundSoId.value || soIdFromStuck(stuck)
  const query: Record<string, string> = {}
  if (q) query.q = q
  if (sid) query.so_id = sid
  void router.push({ path: '/shipping/deliveries', query })
}

async function onCopyInboundCodes() {
  const codes = inboundItems.value.map((x) => x.barcode).filter(Boolean)
  if (!codes.length) {
    ElMessage.warning('无编码可复制')
    return
  }
  const textJoin = codes.join('\n')
  try {
    await navigator.clipboard.writeText(textJoin)
    ElMessage.success(`已复制 ${codes.length} 条编码`)
  } catch {
    ElMessage.error('复制失败，请手动选择表格编码')
  }
}

function goPluginScan(row: SrmOrder) {
  const params = new URLSearchParams()
  params.set('station', 'W10')
  const sid = Number(row.so_id || soIdFromStuck(row.stuck_path || '') || 0)
  if (sid > 0) params.set('so_id', String(sid))
  if (row.purchase_no) params.set('q', row.purchase_no)
  void router.push(`/production/stations?${params.toString()}`)
}

async function openProcessList(row: SrmOrder, station: ProcessStation) {
  processListPurchaseNo.value = row.purchase_no
  processListStation.value = station
  processListKeyword.value = ''
  processListOpen.value = true
  await reloadProcessList()
}

async function openStationProgress(
  row: SrmOrder,
  station: ProcessStation,
  fallback: (r: SrmOrder) => void | Promise<void>,
) {
  await openProcessList(row, station)
  if (processListTotal.value > 0) return
  processListOpen.value = false
  await fallback(row)
}

async function reloadProcessList() {
  if (!processListPurchaseNo.value) return
  processListLoading.value = true
  try {
    const data = await fetchProcessScans(processListPurchaseNo.value, {
      station: processListStation.value || '',
      keyword: processListKeyword.value,
      limit: 5000,
    })
    processListTotal.value = data.total || 0
    processListItems.value = data.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载工序扫码失败')
  } finally {
    processListLoading.value = false
  }
}

async function saveRemark(row: SrmOrder) {
  const key = row.line_key
  const next = (row.remark || '').trim()
  const prev = remarkDraft.get(key) ?? ''
  if (next === prev) return
  savingRemarkKey.value = key
  try {
    const updated = await updateOrderRemark(key, next)
    row.remark = updated.remark || ''
    remarkDraft.set(key, row.remark)
    ElMessage.success('备注已保存')
  } catch (e) {
    row.remark = prev
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    savingRemarkKey.value = ''
  }
}

watch(
  () => [route.query.so_id, route.query.highlight, route.query.q, route.query.keyword],
  () => {
    void applyRouteDeepLink()
  },
)

useEmsDataSync((detail) => {
  const force = !!detail.force || detail.source === 'tab-refresh'
  // 标签栏刷新必须执行；其它广播在明细抽屉打开时不抢
  if (!force && (ordersOverlayOpen.value || loading.value)) return
  void loadOrders(force ? undefined : { quiet: true })
})

onMounted(() => {
  // 客户/状态下拉与列表并行，避免串行多等一轮
  void loadCustomers()
  void loadStatusOptions()
  void refreshNewOrderCount()
  void applyRouteDeepLink()
    .catch(() => loadOrders())
    .finally(() => startOrdersAutoRefresh())
  stopBoxPrintedWatch = onBoxLabelPrinted((boxNo) => {
    const row = inboundBoxes.value.find((r) => r.box_no === boxNo)
    if (row) {
      row.printed = true
      row.label_printed_at = new Date().toISOString()
    }
  })
})

onUnmounted(() => {
  if (notifyTimer) clearInterval(notifyTimer)
  stopOrdersAutoRefresh()
  stopBoxPrintedWatch?.()
})
</script>

<style scoped>
.orders-filter {
  margin-bottom: 12px;
}
.order-flow-drawer {
  min-height: 240px;
}
.order-flow-drawer-foot {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--el-border-color-lighter);
}
.kit-cell {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  flex-wrap: nowrap;
  max-width: 100%;
}
.order-expand {
  padding: 8px 12px 12px 0;
  background: linear-gradient(180deg, #f8fafc 0%, #fff 100%);
}
.order-expand-floor {
  max-width: none;
  width: 100%;
}
.expand-pane h4 {
  margin: 0 0 10px;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
}
.expand-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 12px;
}
.expand-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.expand-item .k,
.expand-stuck .k {
  color: var(--erp-text-muted, #64748b);
  min-width: 72px;
}
.expand-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}
.expand-stuck {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
  font-size: 12px;
}
.station-qty-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.station-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 1px solid #e2e8f0;
  background: #fff;
  border-radius: 4px;
  padding: 4px 8px;
  cursor: pointer;
  font-size: 12px;
  color: #64748b;
}
.station-chip:hover {
  border-color: var(--erp-primary, #2563eb);
  color: #0f172a;
}
.station-chip.has {
  border-color: #93c5fd;
  background: #eff6ff;
  color: #1e3a8a;
}
.station-chip .sc-code {
  font-weight: 600;
  font-size: 11px;
}
.station-chip .sc-qty {
  min-width: 1.2em;
  text-align: right;
}
@media (max-width: 960px) {
  .order-expand {
    grid-template-columns: 1fr;
  }
}
.boards-summary {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
  margin-bottom: 4px;
}
.inbound-box-h {
  margin: 12px 0 8px;
  font-size: 14px;
}
.muted {
  color: var(--erp-text-muted, #64748b);
}
.boards-result-tag {
  cursor: pointer;
  user-select: none;
}
.boards-pass-tag:hover,
.boards-pass-tag.active {
  outline: 2px solid #4ade80;
  outline-offset: 1px;
}
.boards-fail-tag:hover,
.boards-fail-tag.active {
  outline: 2px solid #f87171;
  outline-offset: 1px;
}
.boards-empty-hint {
  margin-top: 16px;
  padding: 16px;
  border-radius: 8px;
  background: #f8fafc;
  color: var(--erp-text-muted, #64748b);
  font-size: 13px;
  line-height: 1.6;
}
.boards-detail-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 4px 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
}
.boards-batches {
  margin-bottom: 10px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.boards-batch-line {
  line-height: 1.6;
}
.orders-filter :deep(.el-form-item) {
  margin-bottom: 10px;
}
.orders-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
.kit-qty-hint {
  font-size: 11px;
  color: var(--erp-text-muted);
  margin-top: 0;
  line-height: 1.2;
}
.cell-muted {
  color: var(--erp-text-muted, #94a3b8);
}
.orders-name-cell {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
  overflow: hidden;
}
.orders-name-main,
.orders-name-spec {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.orders-name-spec {
  font-size: 11px;
  color: var(--erp-text-muted, #94a3b8);
}
:deep(.orders-table.el-table--small .el-table__cell) {
  padding: 4px 0;
}
:deep(.orders-table.el-table--small .cell) {
  padding: 0 6px;
  line-height: 1.35;
  font-size: 12px;
  white-space: nowrap;
}
:deep(.orders-table .el-table__header .el-table__cell) {
  text-align: center !important;
}
:deep(.orders-table .el-table__header .cell) {
  padding: 6px 6px;
  white-space: nowrap;
  line-height: 1.3;
  text-align: center;
  justify-content: center;
}
/* 排序改走漏斗菜单，隐藏默认双箭头，表头不再挤歪 */
:deep(.orders-table .caret-wrapper) {
  display: none !important;
}
:deep(.orders-table .ems-th) {
  display: inline-flex;
  width: 100%;
  max-width: 100%;
  align-items: center;
  justify-content: center;
  gap: 2px;
}
:deep(.orders-table .ems-th-label) {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  text-align: center;
}
:deep(.orders-table .el-table__header th.is-leaf) {
  vertical-align: middle;
}
:deep(.orders-table .el-tag--small) {
  height: 18px;
  padding: 0 4px;
  line-height: 16px;
  max-width: 100%;
}
:deep(.orders-table .el-button.is-link) {
  padding: 0 2px;
  height: auto;
}
:deep(.orders-table .el-button--small) {
  --el-button-size: 22px;
  padding: 2px 6px;
  height: 22px;
}
:deep(.orders-table .el-input--small .el-input__wrapper) {
  padding: 0 6px;
  min-height: 22px;
}
:deep(.row-kit-unkit) {
  background-color: #fff1f2 !important;
}
:deep(.row-new-order) {
  background-color: #fff7ed !important;
}
:deep(.row-hub-inbox) td:first-child {
  box-shadow: inset 3px 0 0 #f59e0b;
}
:deep(.row-due-overdue) {
  background-color: #fef2f2 !important;
}
:deep(.row-due-soon) {
  background-color: #fffbeb !important;
}
.new-order-tag {
  margin-left: 4px;
  vertical-align: middle;
}
.control-block + .control-block {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid var(--el-border-color);
}
.control-group + .control-group {
  margin-top: 8px;
}
.control-change-table :deep(.cell) {
  white-space: normal;
  line-height: 1.4;
}
.control-refdes {
  display: block;
  white-space: normal;
  word-break: break-word;
  line-height: 1.45;
}
:deep(.el-table .el-input__wrapper) {
  box-shadow: none;
  background: transparent;
}
:deep(.el-table .el-input__wrapper:hover),
:deep(.el-table .el-input__wrapper.is-focus) {
  box-shadow: 0 0 0 1px var(--erp-primary) inset;
  background: #fff;
}
.batch-kit-result-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.batch-kit-result .muted {
  color: var(--erp-text-muted);
  font-size: 12px;
}
.kit-short-qty {
  color: var(--el-color-danger);
  font-weight: 600;
}
.aoi-defect-text {
  color: var(--el-color-danger);
  font-weight: 600;
}
.aoi-defect-missing {
  color: var(--el-color-warning);
  font-size: 12px;
}
</style>
