<template>
  <div class="erp-content erp-content--flush">
    <KgwListPage
      :loading="loading || listRefreshing"
      :total="total"
      :show-search="false"
      @refresh="onToolbarRefresh"
    >
      <template #actions>
        <span class="orders-page-title">{{ pageTitle }}</span>
      </template>
      <template #filters>
        <div class="orders-list-filters">
        <p class="orders-page-hint">
          按销售单跟踪订单进度：点单号看主链。齐套运算与锁料请到「生产指挥台」。SMT/DIP/组装：待领用→本页车间确认领用；未调拨请到「物料进度」由仓库调拨。
        </p>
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
            <el-select
              v-model="filters.customer_id"
              clearable
              filterable
              default-first-option
              :filter-method="onCustomerFilterMethod"
              :loading="customerLookupLoading"
              placeholder="输客户代码/名称"
              style="width: 220px"
              @change="onCustomerChange"
              @visible-change="onCustomerSelectVisible"
              @keydown.enter.prevent="onCustomerCodeConfirm"
            >
              <el-option
                v-for="c in customerSelectOptions"
                :key="c.id"
                :label="customerOptionLabel(c)"
                :value="c.id"
              />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-input
              v-model="filters.keyword"
              placeholder="订单号/料号/品名（模糊）"
              clearable
              style="width: 280px"
              @keyup.enter="onSearch"
            />
          </el-form-item>
          <el-form-item label="结案">
            <el-select v-model="filters.completed" style="width: 120px" @change="onCompletedFilterChange">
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
          </el-form-item>
            <el-form-item label="板码" class="barcode-lookup-item">
            <el-input
              ref="barcodeLookupRef"
              v-model="barcodeLookup"
              clearable
              placeholder="扫板码查工单，回车定位"
              class="barcode-lookup-input"
              :disabled="barcodeLookupBusy"
              @keydown.enter.prevent="onBarcodeLookup"
            />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" plain title="调整列顺序与列宽（跟账号保存）" @click="layoutDialogOpen = true">列设置</el-button>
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
            <el-form-item label="加工单" title="订单进度默认只看 PMC 已下达（有加工单）的行">
              <el-select v-model="filters.workorder_filter" style="width: 140px">
                <el-option label="已下达" value="has" />
                <el-option label="未下达" value="missing" />
                <el-option label="全部" value="all" />
              </el-select>
            </el-form-item>
            <el-form-item label="管制">
              <el-select v-model="filters.controlled" style="width: 120px">
                <el-option label="全部" value="all" />
                <el-option label="仅管制" value="yes" />
                <el-option label="非管制" value="no" />
              </el-select>
            </el-form-item>
          </template>
        </el-form>

        <div class="progress-summary progress-summary--link">
          <div class="progress-summary-head">
            <div class="progress-summary-title">
              <strong>今日生产</strong>
              <span class="muted">推送/过站汇总（含良品·不良）已迁至 PMC</span>
            </div>
            <div class="progress-summary-actions">
              <el-button type="primary" link @click="router.push('/planning/pmc-today')">
                打开今日生产
              </el-button>
            </div>
          </div>
        </div>
        </div>
      </template>

        <el-table
          ref="ordersTableRef"
          v-loading="tableBlockingLoading"
          :data="orders"
          class="orders-table"
          stripe
          border
          size="small"
          style="width: 100%"
          row-key="line_key"
          :row-class-name="rowClassName"
          height="100%"
          @selection-change="onOrdersSelectionChange"
          @header-dragend="onOrdersHeaderDragEnd"
        >
          <!-- 不 reserve：查询/翻页后勾选与按钮计数始终对应当前表可见勾选 -->
          <el-table-column type="selection" width="42" fixed="left" />
          <el-table-column
            type="index"
            label="序号"
            width="52"
            align="center"
            fixed="left"
            :index="ordersRowIndex"
          />
          <template v-for="lk in displayLayoutOrder" :key="lk">
            <el-table-column
              v-if="lk === 'purchase_no'"
              prop="purchase_no"
              v-bind="colSizeProps('purchase_no', 150)"
              :fixed="layoutColFixed('purchase_no')"
              label="销售单">
              <template #default="{ row }">
                <SelectableDocLink :text="row.purchase_no" @activate="openOrderFlow(row)" />
                <el-tag v-if="dueBadge(row) === 'overdue'" type="danger" size="small" effect="plain">超期</el-tag>
                <el-tag v-else-if="dueBadge(row) === 'due_soon'" type="warning" size="small" effect="plain">临期</el-tag>
              </template>
            </el-table-column>

            <el-table-column
              v-else-if="lk === 'purchase_date'"
              prop="pmc_released_at"
              v-bind="colSizeProps('purchase_date', 160)"
              :fixed="layoutColFixed('purchase_date')"
              align="center"
              label="下达时间">
              <template #default="{ row }">{{ fmtDateTimeLocal(row.pmc_released_at) || '—' }}</template>
            </el-table-column>

            <el-table-column
              v-else-if="lk === 'customer_code'"
              ems-prop="customer_code"
              v-bind="colSizeProps('customer_code', 78)"
              :fixed="layoutColFixed('customer_code')"
              label="客户">
              <template #default="{ row }">
                <span class="selectable-cell-text" :title="hideCustomerName ? '' : row.customer_name || ''">{{ row.customer_code || customerCodeOf(row) || '—' }}</span>
              </template>
            </el-table-column>

            <el-table-column
              v-else-if="lk === 'product_goods_no'"
              prop="product_goods_no"
              v-bind="colSizeProps('product_goods_no', 128)"
              :fixed="layoutColFixed('product_goods_no')"
              show-overflow-tooltip
              label="料号"
            >
              <template #default="{ row }">
                <el-button
                  link
                  type="primary"
                  size="small"
                  :title="'打开订单流程并查看本料号机型工艺'"
                  @click="openLineProcessFromRow(row)"
                >
                  {{ row.product_goods_no || '—' }}
                </el-button>
              </template>
            </el-table-column>

            <el-table-column
              v-else-if="lk === 'product_goods_name'"
              prop="product_goods_name"
              v-bind="colSizeProps('product_goods_name', 140)"
              :fixed="layoutColFixed('product_goods_name')"
              show-overflow-tooltip
              label="品名">
              <template #default="{ row }">
                <div class="orders-name-cell">
                  <span class="orders-name-main">{{ row.product_goods_name || '—' }}</span>
                  <span v-if="row.product_spec" class="orders-name-spec">{{ row.product_spec }}</span>
                </div>
              </template>
            </el-table-column>

            <el-table-column
              v-else-if="lk === 'batch_pur_qty'"
              prop="batch_pur_qty"
              v-bind="colSizeProps('batch_pur_qty', 70)"
              :fixed="layoutColFixed('batch_pur_qty')"
              align="right"
              label="数量">
              <template #default="{ row }">{{ orderQty(row) }}</template>
            </el-table-column>

            <el-table-column
              v-else-if="lk === 'expect_arrival_date'"
              prop="expect_arrival_date"
              v-bind="colSizeProps('expect_arrival_date', 96)"
              :fixed="layoutColFixed('expect_arrival_date')"
              align="center"
              label="交期">
              <template #default="{ row }">{{ fmtDay(row.expect_arrival_date) }}</template>
            </el-table-column>

            <el-table-column
              v-else-if="lk === 'mc_kit_status_label'"
              prop="mc_kit_status_label"
              v-bind="colSizeProps('mc_kit_status_label', 148)"
              :fixed="layoutColFixed('mc_kit_status_label')"
              align="center"
              label="齐套"
            >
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
                </div>
              </template>
            </el-table-column>

            <el-table-column v-else-if="lk === 'material'" label="料" align="center">
              <template v-for="ck in displayMaterialCols" :key="'m-' + ck">
                <el-table-column
                  v-if="ck === 'mo_issued_sets'"
                  prop="mo_issued_sets"
                  v-bind="colSizeProps('mo_issued_sets', 64)"
                  align="right"
                  label="已领"
                >
                  <template #header>
                    <span title="进度口径：发料实发+本单线边已够；与 SMT/DIP 已领用一致。账面发料套见加工单。">已领</span>
                  </template>
                  <template #default="{ row }">
                    <span
                      v-if="(row.mo_issued_sets || 0) > 0"
                      :title="issuedSetsTitle(row)"
                    >{{ fmtQty(row.mo_issued_sets) }}</span>
                    <span v-else class="cell-muted" :title="issuedSetsTitle(row)">0</span>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'pick_smt_label'"
                  prop="pick_smt_label"
                  v-bind="colSizeProps('pick_smt_label', 88)"
                  align="center"
              label="SMT">
                  <template #default="{ row }">
                    <el-button
                      v-if="row.pick_smt"
                      link
                      :type="pickLinkType(row.pick_smt)"
                      size="small"
                      :title="pickActionTitle(row, 'SMT')"
                      :disabled="!canOpenPick(row) && row.pick_smt !== 'ready' && row.pick_smt !== 'issued'"
                      :loading="pickActingKey === pickActingId(row, 'SMT')"
                      @click="onPickColumnClick(row, 'SMT')"
                    >
                      {{ pickActionLabel(row.pick_smt, row.pick_smt_label) }}
                    </el-button>
                    <span v-else class="cell-muted">—</span>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'pick_dip_label'"
                  prop="pick_dip_label"
                  v-bind="colSizeProps('pick_dip_label', 88)"
                  align="center"
              label="DIP">
                  <template #default="{ row }">
                    <el-button
                      v-if="row.pick_dip"
                      link
                      :type="pickLinkType(row.pick_dip)"
                      size="small"
                      :title="pickActionTitle(row, 'DIP')"
                      :disabled="!canOpenPick(row) && row.pick_dip !== 'ready' && row.pick_dip !== 'issued'"
                      :loading="pickActingKey === pickActingId(row, 'DIP')"
                      @click="onPickColumnClick(row, 'DIP')"
                    >
                      {{ pickActionLabel(row.pick_dip, row.pick_dip_label) }}
                    </el-button>
                    <span v-else class="cell-muted">—</span>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'pick_assy_label'"
                  prop="pick_assy_label"
                  v-bind="colSizeProps('pick_assy_label', 88)"
                  align="center"
              label="组装">
                  <template #default="{ row }">
                    <el-button
                      v-if="row.pick_assy"
                      link
                      :type="pickLinkType(row.pick_assy)"
                      size="small"
                      :title="pickActionTitle(row, 'ASSY')"
                      :disabled="!canOpenPick(row) && row.pick_assy !== 'ready' && row.pick_assy !== 'issued'"
                      :loading="pickActingKey === pickActingId(row, 'ASSY')"
                      @click="onPickColumnClick(row, 'ASSY')"
                    >
                      {{ pickActionLabel(row.pick_assy, row.pick_assy_label) }}
                    </el-button>
                    <span v-else class="cell-muted">—</span>
                  </template>
                </el-table-column>
              </template>
            </el-table-column>

            <el-table-column
              v-else-if="lk === 'stuck_label'"
              prop="stuck_label"
              v-bind="colSizeProps('stuck_label', 96)"
              align="center"
              show-overflow-tooltip
              label="进度">
              <template #default="{ row }">
                <div class="stuck-cell">
                  <el-button
                    v-if="row.stuck_path || row.stuck_station"
                    link
                    type="warning"
                    @click="goStuckScan(row)"
                  >
                    {{ row.stuck_label }}
                  </el-button>
                  <el-button v-else-if="row.mo_id && !moQtyMismatch(row)" link type="primary" @click="openFusion(row)">
                    链路
                  </el-button>
                  <span
                    v-else-if="moQtyMismatch(row) || row.stuck_label === '无加工单'"
                    class="cell-muted"
                    title="同料多行须各自有加工单，不可共用其它数量行的加工单"
                  >
                    无加工单
                  </span>
                  <span v-else class="cell-muted">—</span>
                  <el-button
                    v-if="row.clearance_alert"
                    link
                    :type="row.clearance_alert_level === 'overdue' ? 'danger' : 'warning'"
                    @click="
                      router.push(
                        row.clearance_path ||
                          (row.clearance_item_id
                            ? `/planning/pmc-clearance?id=${row.clearance_item_id}`
                            : '/planning/pmc-clearance'),
                      )
                    "
                  >
                    {{
                      row.clearance_alert_level === 'overdue'
                        ? `清尾超期${row.clearance_remain_hours != null ? ' ' + Math.abs(Number(row.clearance_remain_hours)).toFixed(0) + 'h' : ''}`
                        : `清尾预警${row.clearance_remain_hours != null ? ' ' + Number(row.clearance_remain_hours).toFixed(0) + 'h' : ''}`
                    }}
                  </el-button>
                </div>
              </template>
            </el-table-column>

            <el-table-column
              v-else-if="lk === 'model_flow_display'"
              prop="model_flow_display"
              v-bind="colSizeProps('model_flow_display', 220)"
              align="left"
              show-overflow-tooltip
              label="工艺路线"
              :title="'工程「机型工艺流程图」勾选路线；仅展示，不卡扫码'"
            >
              <template #default="{ row }">
                <span v-if="row.model_flow_configured && row.model_flow_display" class="model-flow-route">
                  {{ row.model_flow_display }}
                </span>
                <span v-else class="cell-muted" title="工程模块尚未保存该机型工艺流程图">未配置</span>
              </template>
            </el-table-column>

            <el-table-column v-else-if="lk === 'process'" label="工序产出" align="center">
              <template v-for="ck in displayProcessCols" :key="'p-' + ck">
                <el-table-column
                  v-if="ck === 'prep_qty'"
                  prop="prep_status"
                  v-bind="colSizeProps('prep_qty', 88)"
                  align="center"
                  :title="'成型：点击确认完成/未完成（不扫码）'"
              label="成型确认">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'prep_qty')" class="cell-muted">—</span>
                    <el-tag
                      v-else
                      :type="isPrepDone(row) ? 'success' : 'info'"
                      effect="plain"
                      size="small"
                      class="prep-status-tag"
                      :title="prepStatusTitle(row)"
                      @click.stop="openPrepConfirm(row)"
                    >
                      {{ isPrepDone(row) ? '完成' : '未完成' }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'aoi_t_qty'"
                  prop="aoi_t_qty"
                  v-bind="colSizeProps('aoi_t_qty', 68)"
                  align="right"
                  :title="'点数字看板码明细；悬停出「扫」进手工过站'"
              label="AOI检验—T">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'aoi_t_qty')" class="cell-muted">—</span>
                    <div v-else class="aoi-dual-cell">
                      <el-button link type="primary" title="查看 AOI-T 板码明细" @click="openBoards(row, 'T')">
                        <strong :class="{ 'cell-muted': !(row.aoi_t_qty || 0) }">{{ row.aoi_t_qty || 0 }}</strong>
                      </el-button>
                      <el-button link type="primary" class="aoi-scan-btn" title="进入 SMT AOI-T 扫码" @click="goAoiFaceScan(row, 'T')">扫</el-button>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'aoi_b_qty'"
                  prop="aoi_b_qty"
                  v-bind="colSizeProps('aoi_b_qty', 68)"
                  align="right"
                  :title="'点数字看板码明细；悬停出「扫」进手工过站'"
              label="AOI检验—B">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'aoi_b_qty')" class="cell-muted">—</span>
                    <div v-else class="aoi-dual-cell">
                      <el-button link type="primary" title="查看 AOI-B 板码明细" @click="openBoards(row, 'B')">
                        <strong :class="{ 'cell-muted': !(row.aoi_b_qty || 0) }">{{ row.aoi_b_qty || 0 }}</strong>
                      </el-button>
                      <el-button link type="primary" class="aoi-scan-btn" title="进入 SMT AOI-B 扫码" @click="goAoiFaceScan(row, 'B')">扫</el-button>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'plugin_qty'"
                  prop="plugin_qty"
                  v-bind="colSizeProps('plugin_qty', 68)"
                  align="right"
                  :title="'DIP插件（合格+不良）；点击进入插件扫码'"
              label="插件">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'plugin_qty')" class="cell-muted">—</span>
                    <el-button v-else link type="primary" title="进入 DIP 插件扫码" @click="goPluginScan(row)">
                      <strong :class="{ 'cell-muted': !(row.plugin_qty || 0) }">{{ row.plugin_qty || 0 }}</strong>
                    </el-button>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'pre_oven_aoi_qty'"
                  prop="pre_oven_aoi_qty"
                  v-bind="colSizeProps('pre_oven_aoi_qty', 78)"
                  align="right"
                  :title="'DIP插件AOI'"
              label="DIP-炉前AOI">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'pre_oven_aoi_qty')" class="cell-muted">—</span>
                    <el-button
                      v-else-if="(row.pre_oven_aoi_qty || 0) > 0"
                      link
                      type="primary"
                      @click="openPreOvenAoiBoards(row)"
                    >
                      <strong>{{ row.pre_oven_aoi_qty }}</strong>
                    </el-button>
                    <span v-else class="cell-muted">0</span>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'post_oven_aoi_qty'"
                  prop="post_oven_aoi_qty"
                  v-bind="colSizeProps('post_oven_aoi_qty', 78)"
                  align="right"
                  :title="'DIP炉后AOI（机台自动；亦可手工过站）'"
              label="DIP-炉后AOI">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'post_oven_aoi_qty')" class="cell-muted">—</span>
                    <el-button
                      v-else-if="(row.post_oven_aoi_qty || 0) > 0"
                      link
                      type="primary"
                      title="查看炉后AOI板码明细"
                      @click="openPostOvenAoiBoards(row)"
                    >
                      <strong>{{ row.post_oven_aoi_qty }}</strong>
                    </el-button>
                    <span v-else class="cell-muted">0</span>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'post_solder_qty'"
                  prop="post_solder_qty"
                  v-bind="colSizeProps('post_solder_qty', 68)"
                  align="right"
                  :title="'手工扫码过站；炉后 AOI 机台亦可自动抓取'"
              label="后焊">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'post_solder_qty')" class="cell-muted">—</span>
                    <el-button v-else link type="primary" title="进入后焊扫码（同插件界面）" @click="goPostSolderScan(row)">
                      <strong :class="{ 'cell-muted': !(row.post_solder_qty || 0) }">{{ row.post_solder_qty || 0 }}</strong>
                    </el-button>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'ict_test_qty'"
                  prop="ict_test_qty"
                  v-bind="colSizeProps('ict_test_qty', 68)"
                  align="right"
                  :title="'W13 ICT测试'"
              label="ICT测试">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'ict_test_qty')" class="cell-muted">—</span>
                    <el-button
                      v-else-if="(row.ict_test_qty || 0) > 0"
                      link
                      type="primary"
                      @click="openIctBoards(row)"
                    >
                      <strong>{{ row.ict_test_qty }}</strong>
                    </el-button>
                    <span v-else class="cell-muted">0</span>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'burn_qty'"
                  prop="burn_qty"
                  v-bind="colSizeProps('burn_qty', 68)"
                  align="right"
                  :title="'W15 软件烧录'"
              label="软件烧录">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'burn_qty')" class="cell-muted">—</span>
                    <el-button
                      v-else-if="(row.burn_qty || 0) > 0"
                      link
                      type="primary"
                      @click="openProcessList(row, 'burn')"
                    >
                      <strong>{{ row.burn_qty }}</strong>
                    </el-button>
                    <span v-else class="cell-muted">0</span>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'ate_test_qty'"
                  prop="ate_test_qty"
                  v-bind="colSizeProps('ate_test_qty', 78)"
                  align="right"
                  :title="'点数字看 ATE 测试数据（机台推送+扫码）；悬停出「扫」进人工过站'"
              label="ATE测试">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'ate_test_qty')" class="cell-muted">—</span>
                    <div v-else class="aoi-dual-cell">
                      <el-button
                        v-if="(row.ate_test_qty || 0) > 0"
                        link
                        type="primary"
                        title="查看 ATE 测试数据（机台推送 / 工序扫码）"
                        @click="openStationProgress(row, 'ate', openAteBoards)"
                      >
                        <strong>{{ row.ate_test_qty }}</strong>
                      </el-button>
                      <span v-else class="cell-muted">0</span>
                      <el-button
                        link
                        type="primary"
                        class="aoi-scan-btn"
                        title="ATE 人工过站扫码"
                        @click.stop="goAteManualScan(row)"
                      >
                        扫
                      </el-button>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'coating_load_qty'"
                  prop="coating_load_qty"
                  v-bind="colSizeProps('coating_load_qty', 78)"
                  align="right"
                  :title="'涂覆上板扫码过站'"
              label="涂覆上板">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'coating_load_qty')" class="cell-muted">—</span>
                    <el-button
                      v-else
                      link
                      type="primary"
                      title="进入涂覆上板扫码"
                      @click="goCoatingLoadScan(row)"
                    >
                      <strong :class="{ 'cell-muted': !(row.coating_load_qty || 0) }">{{
                        row.coating_load_qty || 0
                      }}</strong>
                    </el-button>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'coating_qty'"
                  prop="coating_qty"
                  v-bind="colSizeProps('coating_qty', 78)"
                  align="right"
                  :title="'涂覆QC检验扫码过站'"
              label="涂覆QC检验">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'coating_qty')" class="cell-muted">—</span>
                    <el-button v-else link type="primary" title="进入涂覆QC扫码" @click="goCoatingScan(row)">
                      <strong :class="{ 'cell-muted': !(row.coating_qty || 0) }">{{ row.coating_qty || 0 }}</strong>
                    </el-button>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'qa_qty'"
                  prop="qa_qty"
                  v-bind="colSizeProps('qa_qty', 68)"
                  align="right"
                  :title="'QA 扫码过站'"
              label="QA">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'qa_qty')" class="cell-muted">—</span>
                    <el-button v-else link type="primary" title="进入 QA 扫码" @click="goQaScan(row)">
                      <strong :class="{ 'cell-muted': !(row.qa_qty || 0) }">{{ row.qa_qty || 0 }}</strong>
                    </el-button>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'packing_qty'"
                  prop="packing_qty"
                  v-bind="colSizeProps('packing_qty', 68)"
                  align="right"
                  :title="'包装=PCBA包装入箱（待发+待审+已发；成品单请进整机包装）'"
              label="包装">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'packing_qty')" class="cell-muted">—</span>
                    <el-button
                      v-else-if="pcbaPackInboundQty(row) > 0"
                      link
                      type="primary"
                      :title="`PCBA包装 ${pcbaPackInboundQty(row)}；点击查看/导出编码`"
                      @click="openInboundDetail(row)"
                    >
                      <strong>{{ pcbaPackInboundQty(row) }}</strong>
                    </el-button>
                    <el-button
                      v-else
                      link
                      type="primary"
                      title="进入PCBA包装"
                      @click="goPackingModuleScan(row)"
                    >
                      <strong class="cell-muted">0</strong>
                    </el-button>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'assy_qty'"
                  prop="assy_qty"
                  v-bind="colSizeProps('assy_qty', 68)"
                  align="right"
                  :title="'组装扫码过站（与后焊同一套工序扫码台）'"
              label="组装">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'assy_qty')" class="cell-muted">—</span>
                    <el-button v-else link type="primary" title="进入组装扫码" @click="goAssyScan(row)">
                      <strong :class="{ 'cell-muted': !(row.assy_qty || 0) }">{{ row.assy_qty || 0 }}</strong>
                    </el-button>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'assy_fct_qty'"
                  prop="assy_fct_qty"
                  v-bind="colSizeProps('assy_fct_qty', 68)"
                  align="right"
                  :title="'点数字看组装ATE机台数据；悬停出「扫」进人工过站'"
              label="组装ATE测试">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'assy_fct_qty')" class="cell-muted">—</span>
                    <div v-else class="aoi-dual-cell">
                      <el-button
                        v-if="(row.assy_fct_qty || 0) > 0"
                        link
                        type="primary"
                        title="查看组装ATE测试数据（机台推送 / 工序扫码）"
                        @click="openStationProgress(row, 'assy_fct', openAssyFctBoards)"
                      >
                        <strong>{{ row.assy_fct_qty }}</strong>
                      </el-button>
                      <span v-else class="cell-muted">0</span>
                      <el-button
                        link
                        type="primary"
                        class="aoi-scan-btn"
                        title="组装ATE人工过站扫码"
                        @click.stop="goAssyFctScan(row)"
                      >
                        扫
                      </el-button>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'assy_aging_qty'"
                  prop="assy_aging_qty"
                  v-bind="colSizeProps('assy_aging_qty', 78)"
                  align="right"
                  :title="'点数字看组装老化机台数据；悬停出「扫」进人工过站'"
              label="组装老化">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'assy_aging_qty')" class="cell-muted">—</span>
                    <div v-else class="aoi-dual-cell">
                      <el-button
                        v-if="(row.assy_aging_qty || 0) > 0"
                        link
                        type="primary"
                        title="查看组装老化数据（机台推送 / 工序扫码）"
                        @click="openStationProgress(row, 'assy_aging', openAssyAgingBoards)"
                      >
                        <strong>{{ row.assy_aging_qty }}</strong>
                      </el-button>
                      <span v-else class="cell-muted">0</span>
                      <el-button
                        link
                        type="primary"
                        class="aoi-scan-btn"
                        title="组装老化人工过站扫码"
                        @click.stop="goAssyAgingScan(row)"
                      >
                        扫
                      </el-button>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'pending_ship_qty'"
                  prop="pending_ship_qty"
                  v-bind="colSizeProps('pending_ship_qty', 68)"
                  align="right"
                  :title="'整机包装=出货·整机包装入箱（成品单）+ 工序整机/栈板过站'"
              label="整机包装">
                  <template #default="{ row }">
                    <span v-if="!processColActive(row, 'pending_ship_qty')" class="cell-muted">—</span>
                    <el-button
                      v-else-if="finishedPackQty(row) > 0 && isFinishedPackOrder(row)"
                      link
                      type="primary"
                      :title="`整机包装入箱 ${finishedPackQty(row)}；点击查看/导出编码`"
                      @click="openInboundDetail(row)"
                    >
                      <strong>{{ finishedPackQty(row) }}</strong>
                    </el-button>
                    <el-button
                      v-else
                      link
                      type="primary"
                      title="进入整机包装"
                      @click="goAssyPackScan(row)"
                    >
                      <strong :class="{ 'cell-muted': !finishedPackQty(row) }">{{
                        finishedPackQty(row)
                      }}</strong>
                    </el-button>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'shipped_today_qty'"
                  prop="shipped_today_qty"
                  v-bind="colSizeProps('shipped_today_qty', 68)"
                  align="right"
                  :title="'今日发'"
              label="今日">
                  <template #default="{ row }">
                    <el-button v-if="(row.shipped_today_qty || 0) > 0" link type="primary" title="查看今日已发板码并可导出" @click="openShipDetail(row, 'today')">
                      <strong>{{ row.shipped_today_qty }}</strong>
                    </el-button>
                    <span v-else class="cell-muted">0</span>
                  </template>
                </el-table-column>
                <el-table-column
                  v-else-if="ck === 'shipped_local_qty'"
                  prop="shipped_local_qty"
                  v-bind="colSizeProps('shipped_local_qty', 68)"
                  align="right"
                  :title="'累计发'"
              label="累计">
                  <template #default="{ row }">
                    <el-button v-if="(row.shipped_local_qty || 0) > 0" link type="primary" title="查看出货板码并可导出" @click="openShipDetail(row, 'shipped')">
                      <strong>{{ row.shipped_local_qty }}</strong>
                    </el-button>
                    <span v-else class="cell-muted">0</span>
                  </template>
                </el-table-column>
              </template>
            </el-table-column>

            <el-table-column
              v-else-if="lk === 'internal_status_label'"
              prop="internal_status_label"
              v-bind="colSizeProps('internal_status_label', 76)"
              align="center"
              label="状态">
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

            <el-table-column
              v-else-if="lk === 'has_control'"
              ems-prop="has_control"
              v-bind="colSizeProps('has_control', 72)"
              align="center"
              ems-tools="off"
              label="管制">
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

            <el-table-column
              v-else-if="lk === 'remark'"
              prop="remark"
              v-bind="colSizeProps('remark', 120)"
              show-overflow-tooltip
              label="备注">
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
          </template>
        </el-table>

      <template #pager>
          <el-pagination
            :current-page="page"
            :page-size="pageSize"
            :total="total"
            :page-sizes="[50, 100, 200, 500]"
            layout="total, sizes, prev, pager, next"
            small
            background
            @current-change="onPageChange"
            @size-change="onPageSizeChange"
          />
      </template>
    </KgwListPage>

    <el-drawer
      v-model="processListOpen"
      :title="processListTitle"
      :size="processListShowJudgment ? '820px' : '560px'"
    >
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
        <div class="boards-summary">
          合计 {{ processListTotal }}
          <span v-if="listTruncated(processListTotal, processListItems.length)" class="muted">
            仅显示最近 {{ DRAWER_LIST_LIMIT }} 条
          </span>
        </div>
        <el-table :data="processListItems" size="small" border stripe max-height="520" empty-text="暂无扫码记录">
          <el-table-column prop="barcode" label="条码" min-width="180" show-overflow-tooltip />
          <el-table-column v-if="processListShowJudgment" prop="ori_result" label="原始判定" width="88">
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
          <el-table-column v-if="processListShowJudgment" prop="manual_result" label="人工判定" width="88">
            <template #default="{ row }">
              <el-tag
                v-if="row.manual_result"
                size="small"
                :type="row.manual_result === 'PASS' ? 'success' : row.manual_result === 'FAIL' ? 'danger' : 'info'"
              >
                {{ row.manual_result }}
              </el-tag>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column v-if="processListShowJudgment" label="最终判定" width="88">
            <template #default="{ row }">
              <el-tag
                v-if="aoiFinalOf(row)"
                size="small"
                :type="aoiFinalOf(row) === 'PASS' ? 'success' : aoiFinalOf(row) === 'FAIL' ? 'danger' : 'info'"
              >
                {{ aoiFinalOf(row) }}
              </el-tag>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column
            prop="operator"
              label="操作人"
            :width="processListShowJudgment ? 140 : 90"
            show-overflow-tooltip
          />
          <el-table-column prop="scanned_at" label="时间" width="160" />
        </el-table>
      </div>
    </el-drawer>

    <el-drawer v-model="inboundOpen" :title="inboundTitle" size="780px">
      <div v-loading="inboundLoading">
        <div class="boards-summary">
          <span>合计 {{ inboundTotal }}</span>
          <span v-if="listTruncated(inboundTotal, inboundItems.length)" class="muted">
            仅显示最近 {{ DRAWER_LIST_LIMIT }} 条
          </span>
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
          empty-text="本单还没有包装入箱。请在「PCBA包装」里先填每箱数量再扫板；ERP 发货请点「去发货单」。"
          style="margin-bottom: 14px"
        >
          <el-table-column prop="box_no" label="箱号" min-width="160" />
          <el-table-column label="数量" width="110" align="right">
            <template #default="{ row }">{{ row.qty }} / {{ row.qty_target || row.qty }}</template>
          </el-table-column>
          <el-table-column label="状态" width="100" align="center">
            <template #default="{ row }">{{ inboundBoxStatus(row.status) }}</template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="120" align="center">
            <template #default="{ row }">
              <el-button
                v-if="row.status && row.status !== 'open'"
                link
                type="primary"
                size="small"
                @click="printInboundBox(row.box_no)"
              >
                {{ isBoxLabelPrinted(row) ? '再打印' : '打印二维码' }}
              </el-button>
              <span v-else class="muted">装箱中</span>
            </template>
          </el-table-column>
        </el-table>
        <el-input
          v-model="inboundKeyword"
          placeholder="条码 / 箱号 JL-…"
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
          empty-text="暂无包装编码"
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
          <el-table-column prop="scanned_at" label="包装时间" width="160" show-overflow-tooltip />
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

    <el-drawer
      v-model="boardsOpen"
      :title="
        boardsResultFilter === 'FAIL'
          ? `SMT-AOI${boardsSideFilter ? '-' + boardsSideFilter : ''} 待修板${boardsModelCode ? ' · ' + boardsModelCode : ''}`
          : `SMT-AOI${boardsSideFilter ? '-' + boardsSideFilter : ''}测试数据${boardsModelCode ? ' · ' + boardsModelCode : ''}`
      "
      size="92%"
    >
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
        <!-- 镭雕流水段：归属依据，默认隐藏，避免与明细表两套观感 -->
        <div v-if="false && boardsSummary?.laser_batches?.length && boardsResultFilter !== 'FAIL'" class="boards-batches">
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
          <span
            v-if="listTruncated(boardsSummary?.total, boardsSummary?.items?.length)"
            class="muted"
          >仅显示最近 {{ DRAWER_LIST_LIMIT }} 条</span>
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
          <el-table-column label="不良" width="120" align="center">
            <template #default="{ row }">
              <el-button
                v-if="defectItemCount(row) > 0"
                link
                type="danger"
                @click="openAoiDefectDetail(row)"
              >
                查看（{{ defectItemCount(row) }}）
              </el-button>
              <span v-else class="aoi-defect-missing">机台未上报</span>
            </template>
          </el-table-column>
          <el-table-column prop="side" label="面" width="56" />
          <el-table-column prop="tested_at" label="测试时间" width="160" show-overflow-tooltip />
          <el-table-column v-if="canOps" label="操作" width="100" fixed="right">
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
          <el-table-column prop="manual_result" label="人工判定" width="84">
            <template #default="{ row }">
              <el-tag
                v-if="row.manual_result"
                size="small"
                :type="row.manual_result === 'PASS' ? 'success' : row.manual_result === 'FAIL' ? 'danger' : 'info'"
              >
                {{ row.manual_result }}
              </el-tag>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="最终判定" width="84">
            <template #default="{ row }">
              <el-tag
                v-if="aoiFinalOf(row)"
                size="small"
                :type="aoiFinalOf(row) === 'PASS' ? 'success' : aoiFinalOf(row) === 'FAIL' ? 'danger' : 'info'"
              >
                {{ aoiFinalOf(row) }}
              </el-tag>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="不良" width="120" align="center">
            <template #default="{ row }">
              <el-button
                v-if="defectItemCount(row) > 0"
                link
                type="danger"
                @click="openAoiDefectDetail(row)"
              >
                查看（{{ defectItemCount(row) }}）
              </el-button>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="side" label="面别" width="56" />
          <el-table-column prop="machine" label="机台" width="70" show-overflow-tooltip />
          <el-table-column prop="site_no" label="站点" min-width="120" show-overflow-tooltip />
          <el-table-column prop="operator_no" label="工号" width="90" show-overflow-tooltip>
            <template #default="{ row }">{{ row.operator_no || '—' }}</template>
          </el-table-column>
          <el-table-column prop="operator_name" label="姓名" width="90" show-overflow-tooltip>
            <template #default="{ row }">{{ row.operator_name || '—' }}</template>
          </el-table-column>
          <el-table-column prop="tested_at" label="测试时间" width="150" show-overflow-tooltip />
        </el-table>
      </div>
    </el-drawer>

    <RepairRecordDialog
      v-model="aoiRepairOpen"
      :barcode="aoiRepairRow?.barcode || ''"
      :purchase-no="boardsPurchaseNo"
      :model-code="aoiRepairRow?.model_code || ''"
      fail-station="smt"
      :hint-pairs="aoiRepairRow?.defect_pairs || ''"
      :preset-symptom="aoiRepairRow?.defect_phenomenon || ''"
      :preset-refdes="aoiRepairRefdes"
      @saved="onAoiRepairSaved"
    />

    <el-drawer v-model="preOvenOpen" title="DIP插件AOI测试数据" size="92%">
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
          <el-tag
            v-if="(preOvenSummary.false_positive_count || 0) > 0"
            type="warning"
            size="small"
            class="boards-result-tag"
          >
            其中误报 {{ preOvenSummary.false_positive_count }}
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
        <div class="boards-detail-bar">
          <span v-if="preOvenResultFilter === 'PASS'">PASS 明细（{{ preOvenSummary?.items?.length || 0 }}）</span>
          <span v-else-if="preOvenResultFilter === 'FAIL'">FAIL 明细（{{ preOvenSummary?.items?.length || 0 }}）</span>
          <span v-else-if="preOvenKeyword.trim()">搜索结果（{{ preOvenSummary?.items?.length || 0 }}）</span>
          <span v-else>编码明细（{{ preOvenSummary?.items?.length || 0 }} / 合计 {{ preOvenSummary?.total || 0 }}）</span>
          <span
            v-if="listTruncated(preOvenSummary?.total, preOvenSummary?.items?.length)"
            class="muted"
          >仅显示最近 {{ DRAWER_LIST_LIMIT }} 条</span>
          <el-button
            v-if="preOvenResultFilter === 'PASS' || preOvenResultFilter === 'FAIL' || preOvenKeyword.trim()"
            link
            type="primary"
            @click="onClearPreOvenDetail"
          >
            显示全部
          </el-button>
        </div>
        <el-table
          :data="preOvenSummary?.items || []"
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
          <el-table-column prop="program_name" label="程序名" min-width="160" show-overflow-tooltip />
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
          <el-table-column label="不良" width="120" align="center">
            <template #default="{ row }">
              <el-button
                v-if="defectItemCount(row) > 0"
                link
                type="danger"
                @click="openAoiDefectDetail(row)"
              >
                查看（{{ defectItemCount(row) }}）
              </el-button>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="side" label="面别" width="56" />
          <el-table-column prop="machine" label="机台" width="70" show-overflow-tooltip />
          <el-table-column prop="site_no" label="站点" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.site_no || '—' }}</template>
          </el-table-column>
          <el-table-column prop="tested_at" label="测试时间" width="150" show-overflow-tooltip />
        </el-table>
      </div>
    </el-drawer>

    <el-drawer v-model="postOvenOpen" title="DIP炉后AOI测试数据" size="92%">
      <div v-loading="postOvenLoading">
        <div v-if="postOvenSummary" class="boards-summary">
          <span>合计 {{ postOvenSummary.total }}</span>
          <el-tag
            type="success"
            size="small"
            class="boards-result-tag boards-pass-tag"
            :class="{ active: postOvenResultFilter === 'PASS' }"
            @click="onClickPostOvenPass"
          >
            PASS {{ postOvenSummary.pass_count }}
          </el-tag>
          <el-tag
            type="danger"
            size="small"
            class="boards-result-tag boards-fail-tag"
            :class="{ active: postOvenResultFilter === 'FAIL' }"
            @click="onClickPostOvenFail"
          >
            FAIL {{ postOvenSummary.fail_count }}
          </el-tag>
          <el-tag type="info" size="small">其他 {{ postOvenSummary.unknown_count }}</el-tag>
        </div>
        <el-input
          v-model="postOvenKeyword"
          placeholder="输入条码查询明细"
          clearable
          style="margin: 8px 0 12px"
          @keyup.enter="onSearchPostOven"
          @clear="onClearPostOvenSearch"
        >
          <template #append>
            <el-button @click="onSearchPostOven">搜索</el-button>
          </template>
        </el-input>
        <div v-if="postOvenModelCode" class="boards-batches">
          <div class="boards-batch-line">料号 {{ postOvenModelCode }}</div>
        </div>
        <div class="boards-detail-bar">
          <span v-if="postOvenResultFilter === 'PASS'">PASS 明细（{{ postOvenSummary?.items?.length || 0 }}）</span>
          <span v-else-if="postOvenResultFilter === 'FAIL'">FAIL 明细（{{ postOvenSummary?.items?.length || 0 }}）</span>
          <span v-else-if="postOvenKeyword.trim()">搜索结果（{{ postOvenSummary?.items?.length || 0 }}）</span>
          <span v-else>编码明细（{{ postOvenSummary?.items?.length || 0 }} / 合计 {{ postOvenSummary?.total || 0 }}）</span>
          <span
            v-if="listTruncated(postOvenSummary?.total, postOvenSummary?.items?.length)"
            class="muted"
          >仅显示最近 {{ DRAWER_LIST_LIMIT }} 条</span>
          <el-button
            v-if="postOvenResultFilter === 'PASS' || postOvenResultFilter === 'FAIL' || postOvenKeyword.trim()"
            link
            type="primary"
            @click="onClearPostOvenDetail"
          >
            显示全部
          </el-button>
        </div>
        <el-table
          :data="postOvenSummary?.items || []"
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
          <el-table-column prop="program_name" label="程序名" min-width="160" show-overflow-tooltip />
          <el-table-column label="最终判定" width="84">
            <template #default="{ row }">
              <el-tag
                v-if="aoiFinalOf(row)"
                size="small"
                :type="aoiFinalOf(row) === 'PASS' ? 'success' : aoiFinalOf(row) === 'FAIL' ? 'danger' : 'info'"
              >
                {{ aoiFinalOf(row) }}
              </el-tag>
              <span v-else>—</span>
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
          <el-table-column label="不良" width="120" align="center">
            <template #default="{ row }">
              <el-button
                v-if="defectItemCount(row) > 0"
                link
                type="danger"
                @click="openAoiDefectDetail(row)"
              >
                查看（{{ defectItemCount(row) }}）
              </el-button>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="side" label="面别" width="56" />
          <el-table-column prop="machine" label="机台" width="80" show-overflow-tooltip />
          <el-table-column prop="site_no" label="站点" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.site_no || '—' }}</template>
          </el-table-column>
          <el-table-column prop="tested_at" label="测试时间" width="150" show-overflow-tooltip />
        </el-table>
      </div>
    </el-drawer>

    <TableLayoutDialog
      v-model="layoutDialogOpen"
      :order="layoutOrder"
      :group-order="layoutGroupOrder"
      :widths="layoutWidths"
      :visible="layoutVisible"
      :frozen="layoutFrozen"
      :order-labels="ORDERS_LAYOUT_ORDER_LABELS"
      :group-sections="ORDERS_LAYOUT_GROUP_SECTIONS"
      :default-order="[...ORDERS_LAYOUT_ORDER]"
      :default-group-order="{
        material: [...ORDERS_LAYOUT_GROUP.material],
        process: [...ORDERS_LAYOUT_GROUP.process],
      }"
      :default-widths="ORDERS_LAYOUT_WIDTHS"
      :default-frozen="ORDERS_DEFAULT_FROZEN"
      @apply="applyLayout"
    />

    <AoiDefectDetailDialog
      v-model="aoiDefectOpen"
      :barcode="aoiDefectRow?.barcode || ''"
      :model-code="aoiDefectRow?.model_code || ''"
      :result="aoiDefectRow?.result || ''"
      :items="aoiDefectRow?.defect_items || []"
      :fallback-text="aoiDefectFallback"
    />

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
          <span
            v-if="listTruncated(ictSummary?.total, ictSummary?.items?.length)"
            class="muted"
          >仅显示最近 {{ DRAWER_LIST_LIMIT }} 条</span>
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

    <el-drawer v-model="ateOpen" :title="ateDrawerTitle" size="860px">
      <div v-loading="ateLoading">
        <div v-if="ateSummary" class="boards-summary" style="display: flex; flex-wrap: wrap; gap: 8px; align-items: center">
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
          <el-button
            size="small"
            type="primary"
            plain
            :loading="ateExporting"
            :disabled="!(ateSummary.items || []).length"
            style="margin-left: auto"
            @click="onExportAteReportsBatch"
          >
            整批导出报告
          </el-button>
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
        <div v-if="listTruncated(ateSummary?.total, ateSummary?.items?.length)" class="boards-summary">
          <span class="muted">仅显示最近 {{ DRAWER_LIST_LIMIT }} 条</span>
        </div>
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
              <el-button
                v-if="Number(row.id) > 0"
                link
                type="primary"
                @click="openAteReport(row)"
              >{{ row.barcode }}</el-button>
              <span v-else>{{ row.barcode }}</span>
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
          <el-table-column label="来源" width="88" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.source === 'process_scan' ? '工序扫码' : (row.source_folder || '机台') }}
            </template>
          </el-table-column>
          <el-table-column prop="program_name" label="程序" min-width="120" show-overflow-tooltip />
          <el-table-column label="操作人" width="90" show-overflow-tooltip>
            <template #default="{ row }">{{ row.operator || '—' }}</template>
          </el-table-column>
          <el-table-column prop="tested_at" label="测试时间" width="150" show-overflow-tooltip />
          <el-table-column label="报告" width="72" align="center" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="Number(row.id) > 0"
                link
                type="primary"
                :loading="ateRowExportingId === row.id"
                @click="onExportAteReportOne(row)"
              >
                导出
              </el-button>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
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
      <div style="margin-bottom: 8px; font-size: 13px; color: var(--erp-text-muted)">
        当前列表 {{ codeScanShown.length }} 张
        <span v-if="listTruncated(codeScanTotal, codeScanItems.length)">（仅显示最近 {{ DRAWER_LIST_LIMIT }} 条，导出本表同此范围）</span>
      </div>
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
        <el-button
          type="primary"
          :loading="ateReportExporting"
          :disabled="!ateReport?.id"
          @click="onExportAteReportOne(ateReport)"
        >
          导出本份报告
        </el-button>
        <el-button @click="ateReportOpen = false">关闭</el-button>
      </template>
    </el-dialog>

    <MoFusionDrawer v-model="fusionOpen" :mo-id="fusionMoId" :title="fusionTitle" />

    <el-dialog
      v-model="prepConfirmOpen"
      title="成型确认"
      width="420px"
      destroy-on-close
      append-to-body
    >
      <div v-if="prepConfirmRow" class="prep-confirm-body">
        <p><span class="prep-confirm-label">销售单</span>{{ prepConfirmRow.purchase_no || '—' }}</p>
        <p><span class="prep-confirm-label">机型</span>{{ prepConfirmRow.product_goods_no || '—' }}</p>
        <p><span class="prep-confirm-label">数量</span>{{ prepConfirmRow.batch_pur_qty ?? '—' }}</p>
        <p>
          <span class="prep-confirm-label">状态</span>
          <el-tag :type="isPrepDone(prepConfirmRow) ? 'success' : 'info'" size="small" effect="plain">
            {{ isPrepDone(prepConfirmRow) ? '完成' : '未完成' }}
          </el-tag>
        </p>
        <p v-if="prepConfirmRow.prep_confirmed_by || prepConfirmRow.prep_confirmed_at" class="prep-confirm-meta">
          上次确认：{{ prepConfirmRow.prep_confirmed_by || '—' }}
          <template v-if="prepConfirmRow.prep_confirmed_at"> · {{ prepConfirmRow.prep_confirmed_at }}</template>
        </p>
      </div>
      <template #footer>
        <el-button @click="prepConfirmOpen = false">关闭</el-button>
        <el-button
          v-if="isPrepDone(prepConfirmRow) && canPrepRevert"
          type="warning"
          plain
          :loading="prepConfirmSaving"
          @click="submitPrepConfirm('pending')"
        >
          改回未完成
        </el-button>
        <el-button
          v-else-if="!isPrepDone(prepConfirmRow) && canPrepConfirm"
          type="primary"
          :loading="prepConfirmSaving"
          @click="submitPrepConfirm('done')"
        >
          确认完成
        </el-button>
        <span v-else-if="!canPrepConfirm && !canPrepRevert" class="prep-confirm-meta">无操作权限（角色管理勾选订单进度「修改/审核」或「反审核」）</span>
      </template>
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
          <el-tag size="small" type="info" effect="plain" title="本次批量运算的成品机型数">
            共运算 {{ batchKitResult?.line_count || 0 }} 款
          </el-tag>
          <el-tag size="small" type="success" effect="plain" title="其中物料齐套的成品机型数">
            齐料 {{ batchKitResult?.ready_count || 0 }} 款
          </el-tag>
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
        <el-button
          type="warning"
          :disabled="!batchKitResult?.items?.length"
          @click="batchKitLockOpen = true"
        >
          批量锁料
        </el-button>
      </template>
    </el-dialog>

    <BatchKitLockPriorityDialog
      v-model="batchKitLockOpen"
      :result="batchKitResult"
      @done="onBatchKitLockDone"
    />

    <el-drawer
      v-model="flowOpen"
      :title="`订单流程 · ${flowSoNo || (flowSoId ? '#' + flowSoId : '')}`"
      size="720px"
      destroy-on-close
      append-to-body
      @closed="onFlowDrawerClosed"
    >
      <div v-loading="flowLoading" class="order-flow-drawer">
        <SoFlowPanel
          v-if="flowSoId > 0"
          :so-id="flowSoId"
          :focus-line-id="flowFocusLineId"
          :focus-material-code="flowFocusMaterialCode"
          :focus-eng-process="flowFocusEngProcess"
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
import { usePagePerms } from '@/composables/usePagePerms'
import { useEmsDataSync } from '@/composables/useEmsDataSync'
import { usePersistedPager } from '@/composables/usePersistedPager'
import { usePerms } from '@/composables/usePerms'
import { useTableLayout } from '@/composables/useTableLayout'
import { isEditingField, mergeListByKey } from '@/utils/mergeListByKey'
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import {
  exportOrdersBlob,
  fetchOrderCount,
  fetchOrders,
  fetchStatusOptions,
  lookupOrderByBarcode,
  mergeCustomers,
  setPrepConfirm,
  updateOrderRemark,
} from '@/api/orders'
import SelectableDocLink from '@/components/SelectableDocLink.vue'
import AoiDefectDetailDialog from '@/components/orders/AoiDefectDetailDialog.vue'
import MoFusionDrawer from '@/components/production/MoFusionDrawer.vue'
import RepairRecordDialog from '@/components/production/RepairRecordDialog.vue'
import { fetchMaterialControlsByPurchase, materialControlAttachmentUrl } from '@/api/materialControls'
import {
  exportAteReportExcel,
  exportOrderAoiYieldExcel,
  exportOrderAteReportsZip,
  fetchAteReport,
  fetchOrderAteBoards,
  fetchOrderBoards,
  fetchOrderIctBoards,
  fetchOrderPostOvenAoiBoards,
  fetchOrderPreOvenAoiBoards,
  type AteReportDetail,
  type OrderAteBoardSummary,
  type OrderBoardSummary,
  type OrderIctBoardSummary,
  type OrderPostOvenAoiSummary,
  type OrderPreOvenAoiSummary,
} from '@/api/laser'
import { fetchProcessScans, type ProcessScanList, type ProcessStation } from '@/api/processScan'
import { exportInboundDetailBlob, fetchInboundDetail, fetchPackBoxCurrent, isBoxLabelPrinted, onBoxLabelPrinted, openBoxLabelPrint, type InboundScanItem, type PackBoxInfo } from '@/api/packing'
import { fetchSalesIssues } from '@/api/shipping'
import { runSync } from '@/api/sync'
import { fetchFlowOrders } from '@/api/flow'
import { fetchCustomerByCode } from '@/api/master'
import { ApiError } from '@/api/http'
import { salesOrdersBindPath } from '@/api/sales'
import SoFlowPanel from '@/components/sales/SoFlowPanel.vue'
import OrderKitDrawer from '@/components/orders/OrderKitDrawer.vue'
import BatchKitLockPriorityDialog from '@/components/orders/BatchKitLockPriorityDialog.vue'
import { runMcKitting, type McKittingItem, type McKittingResult } from '@/api/planning'
import { deptReceiveMaterialDoc, fetchPendingDeptDoc } from '@/api/production'
import { useAuthStore } from '@/stores/auth'
import type { MaterialControl, MaterialControlGroup } from '@/types/materialControl'
import type { CustomerOption, OrderFilters, SrmOrder, StatusOption } from '@/types/order'
import { fmtDateTimeLocal, fmtDay, fmtQty, orderQty } from '@/utils/format'
import { downloadExcel } from '@/utils/exportExcel'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import { codeNameLabel, codeNameMatches } from '@/utils/codeNameSearch'
const { canOps } = usePagePerms('prd-order-track')


const NOTIFY_KEY = 'ems_last_notified_sync_log_id'

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || route.query.highlight || 0)
  return n > 0 ? n : 0
})
const soInfoBanner = ref('')
const auth = useAuthStore()

const pageTitle = computed(() => '订单进度')
const filtersMore = ref(false)
const barcodeLookup = ref('')
const barcodeLookupBusy = ref(false)
const barcodeLookupRef = ref<{ focus?: () => void } | null>(null)

/** 订单进度主表：列序/列宽跟账号走 */
const ORDERS_LAYOUT_ORDER = [
  'purchase_no',
  'purchase_date',
  'customer_code',
  'product_goods_no',
  'product_goods_name',
  'batch_pur_qty',
  'expect_arrival_date',
  // 齐套提到顶层：才能和左侧身份列一起 left-fixed（冻到齐套）；留在「料」分组里无法单独冻结
  'mc_kit_status_label',
  'material',
  'stuck_label',
  'model_flow_display',
  'process',
  'internal_status_label',
  'has_control',
  'remark',
] as const
const ORDERS_LAYOUT_GROUP = {
  material: ['mo_issued_sets', 'pick_smt_label', 'pick_dip_label', 'pick_assy_label'],
  process: [
    'aoi_t_qty',
    'aoi_b_qty',
    'prep_qty',
    'plugin_qty',
    'pre_oven_aoi_qty',
    'post_oven_aoi_qty',
    'post_solder_qty',
    'ict_test_qty',
    'burn_qty',
    'ate_test_qty',
    'coating_load_qty',
    'coating_qty',
    'qa_qty',
    'packing_qty',
    'assy_qty',
    'assy_fct_qty',
    'assy_aging_qty',
    'pending_ship_qty',
    'shipped_today_qty',
    'shipped_local_qty',
  ],
} as const
/** 发货汇总列：不随机型流程图隐藏 */
const PROCESS_SHIP_COLS = new Set(['shipped_today_qty', 'shipped_local_qty'])
const ORDERS_LAYOUT_WIDTHS: Record<string, number> = {
  purchase_no: 150,
  purchase_date: 160,
  customer_code: 78,
  product_goods_no: 128,
  product_goods_name: 140,
  batch_pur_qty: 70,
  expect_arrival_date: 96,
  mc_kit_status_label: 148,
  mo_issued_sets: 64,
  pick_smt_label: 88,
  pick_dip_label: 88,
  pick_assy_label: 88,
  stuck_label: 96,
  model_flow_display: 220,
  prep_qty: 88,
  aoi_t_qty: 68,
  aoi_b_qty: 68,
  plugin_qty: 68,
  pre_oven_aoi_qty: 78,
  post_oven_aoi_qty: 78,
  post_solder_qty: 68,
  ict_test_qty: 68,
  burn_qty: 68,
  ate_test_qty: 68,
  coating_load_qty: 78,
  coating_qty: 78,
  qa_qty: 68,
  packing_qty: 68,
  assy_qty: 68,
  assy_fct_qty: 68,
  assy_aging_qty: 78,
  pending_ship_qty: 78,
  shipped_today_qty: 68,
  shipped_local_qty: 68,
  internal_status_label: 76,
  has_control: 72,
  remark: 120,
}
/** 默认冻到齐套：销售单→交期→齐套；其后横向滚动（可在列设置按账号改） */
const ORDERS_DEFAULT_FROZEN: Record<string, boolean> = {
  purchase_no: true,
  purchase_date: true,
  customer_code: true,
  product_goods_no: true,
  product_goods_name: true,
  batch_pur_qty: true,
  expect_arrival_date: true,
  mc_kit_status_label: true,
}
const {
  order: layoutOrder,
  groupOrder: layoutGroupOrder,
  widths: layoutWidths,
  visible: layoutVisible,
  frozen: layoutFrozen,
  colWidth,
  colSizeProps,
  colFixed: layoutColFixed,
  isColVisible,
  applyLayout,
  setColWidth,
} = useTableLayout({
  // v4：工序产出补炉后AOI/涂覆上板/涂覆QC/组装老化独立列（展示only，不改扫码）
  tableKey: 'orders-progress.v4',
  // 空 v4 时从旧键回填并迁到账号，避免 bump 键后列设置「刷新丢」
  legacyTableKeys: ['orders-progress.v3', 'orders-progress.v2'],
  defaultOrder: [...ORDERS_LAYOUT_ORDER],
  defaultGroupOrder: {
    material: [...ORDERS_LAYOUT_GROUP.material],
    process: [...ORDERS_LAYOUT_GROUP.process],
  },
  defaultWidths: { ...ORDERS_LAYOUT_WIDTHS },
  defaultFrozen: { ...ORDERS_DEFAULT_FROZEN },
  // 表头 prop/标题 → 布局键（筛选小窗「冻结」用）
  freezeKeyByProp: {
    pmc_released_at: 'purchase_date',
  },
  freezeKeyByLabel: {
    销售单: 'purchase_no',
    下达时间: 'purchase_date',
    PMC下达日期: 'purchase_date',
    客户: 'customer_code',
    料号: 'product_goods_no',
    品名: 'product_goods_name',
    数量: 'batch_pur_qty',
    交期: 'expect_arrival_date',
    齐套: 'mc_kit_status_label',
    进度: 'stuck_label',
    工艺路线: 'model_flow_display',
    状态: 'internal_status_label',
    管制: 'has_control',
    备注: 'remark',
  },
  flexKeys: [
    'purchase_no',
    'customer_code',
    'product_goods_no',
    'product_goods_name',
    'mc_kit_status_label',
    'stuck_label',
    'remark',
  ],
})
const layoutDialogOpen = ref(false)

/** Element Plus 拖边改宽 → 写入账号列宽记忆 */
const ORDERS_WIDTH_LABEL_KEYS: Record<string, string> = {
  销售单: 'purchase_no',
  下单日期: 'purchase_date',
  PMC下达日期: 'purchase_date',
  下达时间: 'purchase_date',
  客户: 'customer_code',
  料号: 'product_goods_no',
  品名: 'product_goods_name',
  数量: 'batch_pur_qty',
  交期: 'expect_arrival_date',
  齐套: 'mc_kit_status_label',
  已领: 'mo_issued_sets',
  SMT: 'pick_smt_label',
  DIP: 'pick_dip_label',
  组装: 'pick_assy_label',
  进度: 'stuck_label',
  工艺路线: 'model_flow_display',
  成型: 'prep_qty',
  成型确认: 'prep_qty',
  'AOI-T': 'aoi_t_qty',
  'AOI-B': 'aoi_b_qty',
  'AOI检验—T': 'aoi_t_qty',
  'AOI检验—B': 'aoi_b_qty',
  插件: 'plugin_qty',
  插件AOI: 'pre_oven_aoi_qty',
  'DIP-炉前AOI': 'pre_oven_aoi_qty',
  炉后AOI: 'post_oven_aoi_qty',
  'DIP-炉后AOI': 'post_oven_aoi_qty',
  后焊: 'post_solder_qty',
  ICT: 'ict_test_qty',
  ICT测试: 'ict_test_qty',
  烧录: 'burn_qty',
  软件烧录: 'burn_qty',
  ATE: 'ate_test_qty',
  ATE测试: 'ate_test_qty',
  涂覆上板: 'coating_load_qty',
  涂覆QC: 'coating_qty',
  涂覆QC检验: 'coating_qty',
  涂覆: 'coating_qty',
  QA: 'qa_qty',
  包装: 'packing_qty',
  整测: 'assy_fct_qty',
  组装ATE测试: 'assy_fct_qty',
  组装老化: 'assy_aging_qty',
  整机包装: 'pending_ship_qty',
  今日: 'shipped_today_qty',
  累计: 'shipped_local_qty',
  状态: 'internal_status_label',
  管制: 'has_control',
  备注: 'remark',
}
function onOrdersHeaderDragEnd(newWidth: number, _oldWidth: number, column: { property?: string; label?: string }) {
  const prop = String(column?.property || '').trim()
  const label = String(column?.label || '').trim()
  // 有 prop 时以 prop 为准（料「组装」=pick_assy_label，工序「组装」=assy_qty）
  let key = prop && prop in ORDERS_LAYOUT_WIDTHS ? prop : ''
  if (!key) key = ORDERS_WIDTH_LABEL_KEYS[label] || ''
  if (!key || !(key in ORDERS_LAYOUT_WIDTHS)) return
  setColWidth(key, newWidth)
}
const displayLayoutOrder = computed(() =>
  layoutOrder.value.filter((lk) => {
    if (lk === 'material') return (layoutGroupOrder.material || []).some((k) => isColVisible(k))
    if (lk === 'process') return (layoutGroupOrder.process || []).some((k) => isColVisible(k))
    return isColVisible(lk)
  }),
)
const displayMaterialCols = computed(() =>
  (layoutGroupOrder.material || []).filter((k) => {
    // 齐套已提到顶层冻结；旧布局记忆里若仍在「料」组则跳过，避免双列
    if (k === 'mc_kit_status_label') return false
    return isColVisible(k)
  }),
)
const displayProcessCols = computed(() => {
  // 订单进度：始终按默认工序列展示，不随机型流程图勾选裁列
  return (layoutGroupOrder.process || []).filter((k) => isColVisible(k))
})

/** 工序列始终可点可读；流程图只卡扫码，不挡进度列展示 */
function processColActive(_row: SrmOrder, _colKey: string) {
  return true
}

const ORDERS_LAYOUT_ORDER_LABELS = [
  { key: 'purchase_no', label: '销售单' },
  { key: 'purchase_date', label: '下达时间' },
  { key: 'customer_code', label: '客户' },
  { key: 'product_goods_no', label: '料号' },
  { key: 'product_goods_name', label: '品名' },
  { key: 'batch_pur_qty', label: '数量' },
  { key: 'expect_arrival_date', label: '交期' },
  { key: 'mc_kit_status_label', label: '齐套' },
  { key: 'material', label: '料', group: true },
  { key: 'stuck_label', label: '进度' },
  { key: 'model_flow_display', label: '工艺路线' },
  { key: 'process', label: '工序产出', group: true },
  { key: 'internal_status_label', label: '状态' },
  { key: 'has_control', label: '管制' },
  { key: 'remark', label: '备注' },
]
const ORDERS_LAYOUT_GROUP_SECTIONS = [
  {
    key: 'material',
    label: '料',
    items: [
      { key: 'mo_issued_sets', label: '已领' },
      { key: 'pick_smt_label', label: 'SMT' },
      { key: 'pick_dip_label', label: 'DIP' },
      { key: 'pick_assy_label', label: '组装' },
    ],
  },
  {
    key: 'process',
    label: '工序产出',
    items: [
      { key: 'aoi_t_qty', label: 'AOI检验—T' },
      { key: 'aoi_b_qty', label: 'AOI检验—B' },
      { key: 'prep_qty', label: '成型确认' },
      { key: 'plugin_qty', label: '插件' },
      { key: 'pre_oven_aoi_qty', label: 'DIP-炉前AOI' },
      { key: 'post_oven_aoi_qty', label: 'DIP-炉后AOI' },
      { key: 'post_solder_qty', label: '后焊' },
      { key: 'ict_test_qty', label: 'ICT测试' },
      { key: 'burn_qty', label: '软件烧录' },
      { key: 'ate_test_qty', label: 'ATE测试' },
      { key: 'coating_load_qty', label: '涂覆上板' },
      { key: 'coating_qty', label: '涂覆QC检验' },
      { key: 'qa_qty', label: 'QA' },
      { key: 'packing_qty', label: '包装' },
      { key: 'assy_qty', label: '组装' },
      { key: 'assy_fct_qty', label: '组装ATE测试' },
      { key: 'assy_aging_qty', label: '组装老化' },
      { key: 'pending_ship_qty', label: '整机包装' },
      { key: 'shipped_today_qty', label: '今日' },
      { key: 'shipped_local_qty', label: '累计' },
    ],
  },
]
// model_flow_display 在顶层列，见 ORDERS_LAYOUT_ORDER_LABELS
// 左侧冻结：列设置勾选，按账号保存（layoutColFixed / defaultFrozen）

/** 主表序号：跨页连续（第 2 页从 51 起，若每页 50） */
function ordersRowIndex(i: number) {
  const p = Math.max(1, Number(page.value) || 1)
  const size = Math.max(1, Number(pageSize.value) || 50)
  return (p - 1) * size + i + 1
}

const canManage = computed(() => {
  const role = auth.user?.role
  return role === 'admin' || role === 'planner' || role === 'pmc'
})

/** 生产班长：客户列只显示客户代码，不显示客户名称 */
const hideCustomerName = computed(() => auth.user?.role === 'smtlineleader')

/** 主表/展开共用：工序数量定义（与现场过站 W 站对齐；数量字段仍用现有汇总） */
type StationQtyDef = {
  key: string
  code: string
  short: string
  full: string
  field: keyof SrmOrder
  kind: 'process' | 'device' | 'manual'
  station?: ProcessStation
  device?:
    | 'smt'
    | 'smt_t'
    | 'smt_b'
    | 'pre_oven'
    | 'post_oven'
    | 'ict'
    | 'ate'
    | 'assy_fct'
    | 'assy_aging'
}

const stationQtyDefs: StationQtyDef[] = [
  {
    key: 'aoi_t',
    code: 'AOI检验—T',
    short: 'AOI检验—T',
    full: 'SMT AOI检验—T（机台+手工扫码）',
    field: 'aoi_t_qty',
    kind: 'process',
    station: 'smt_t',
  },
  {
    key: 'aoi_b',
    code: 'AOI检验—B',
    short: 'AOI检验—B',
    full: 'SMT AOI检验—B（机台+手工扫码）',
    field: 'aoi_b_qty',
    kind: 'process',
    station: 'smt_b',
  },
  {
    key: 'prep',
    code: '成型确认',
    short: '成型确认',
    full: '成型确认（人工确认，不扫码）',
    field: 'prep_qty',
    kind: 'manual',
    station: 'prep',
  },
  { key: 'plugin', code: '插件', short: '插件', full: 'DIP插件（合格+不良）', field: 'plugin_qty', kind: 'process', station: 'plugin' },
  {
    key: 'pre_oven',
    code: 'DIP-炉前AOI',
    short: 'DIP-炉前AOI',
    full: 'DIP-炉前AOI',
    field: 'pre_oven_aoi_qty',
    kind: 'device',
    device: 'pre_oven',
  },
  {
    key: 'post_oven',
    code: 'DIP-炉后AOI',
    short: 'DIP-炉后AOI',
    full: 'DIP-炉后AOI（机台自动；亦可手工过站）',
    field: 'post_oven_aoi_qty',
    kind: 'device',
    device: 'post_oven',
  },
  {
    key: 'post_solder',
    code: '后焊',
    short: '后焊',
    full: '后焊扫码（手工）',
    field: 'post_solder_qty',
    kind: 'process',
    station: 'post_solder',
  },
  { key: 'ict', code: 'ICT测试', short: 'ICT测试', full: 'ICT测试', field: 'ict_test_qty', kind: 'device', device: 'ict' },
  {
    key: 'burn',
    code: '软件烧录',
    short: '软件烧录',
    full: '软件烧录',
    field: 'burn_qty',
    kind: 'process',
    station: 'burn',
  },
  { key: 'ate', code: 'ATE测试', short: 'ATE测试', full: 'ATE测试', field: 'ate_test_qty', kind: 'device', device: 'ate' },
  {
    key: 'coating_load',
    code: '涂覆上板',
    short: '涂覆上板',
    full: '涂覆上板扫码',
    field: 'coating_load_qty',
    kind: 'process',
    station: 'coating_load',
  },
  {
    key: 'coating',
    code: '涂覆QC检验',
    short: '涂覆QC检验',
    full: '涂覆QC检验扫码',
    field: 'coating_qty',
    kind: 'process',
    station: 'coating',
  },
  { key: 'qa', code: 'QA', short: 'QA', full: 'QA 扫码', field: 'qa_qty', kind: 'process', station: 'qa' },
  { key: 'packing', code: '包装', short: '包装', full: '包装扫码入箱', field: 'packing_qty', kind: 'process', station: 'packing' },
  { key: 'assy', code: '组装', short: '组装', full: '组装扫码（与后焊同一套）', field: 'assy_qty', kind: 'process', station: 'assy' },
  {
    key: 'assy_fct',
    code: '组装ATE测试',
    short: '组装ATE测试',
    full: '组装ATE测试',
    field: 'assy_fct_qty',
    kind: 'device',
    device: 'assy_fct',
  },
  {
    key: 'assy_aging',
    code: '组装老化',
    short: '组装老化',
    full: '组装老化（机台+扫码）',
    field: 'assy_aging_qty',
    kind: 'device',
    device: 'assy_aging',
  },
]

function stationQty(row: SrmOrder, st: StationQtyDef): number {
  // 包装列/芯片：展示包装扫码入箱数，不展示工序 W28
  if (st.key === 'packing' || st.station === 'packing') return inboundQty(row)
  return Number(row[st.field] ?? 0) || 0
}

function onStationChip(row: SrmOrder, st: StationQtyDef) {
  // 成型：人工确认，不进扫码
  if (st.key === 'prep' || st.station === 'prep') {
    openPrepConfirm(row)
    return
  }
  // 插件 / 后焊 / AOI-T/B：直接进工序扫码页（机台数仍自动合并）
  if (st.key === 'plugin' || st.station === 'plugin') {
    goPluginScan(row)
    return
  }
  if (st.key === 'post_solder' || st.station === 'post_solder') {
    goPostSolderScan(row)
    return
  }
  if (st.key === 'coating_load' || st.station === 'coating_load') {
    goCoatingLoadScan(row)
    return
  }
  if (st.key === 'coating' || st.station === 'coating') {
    goCoatingScan(row)
    return
  }
  if (st.key === 'qa' || st.station === 'qa') {
    goQaScan(row)
    return
  }
  if (st.key === 'packing' || st.station === 'packing') {
    if (inboundQty(row) > 0) openInboundDetail(row)
    else goPackingModuleScan(row)
    return
  }
  if (st.key === 'assy' || st.station === 'assy') {
    goAssyScan(row)
    return
  }
  if (st.key === 'assy_aging' || st.device === 'assy_aging') {
    void openStationProgress(row, 'assy_aging', openAssyAgingBoards)
    return
  }
  if (st.key === 'aoi_t' || st.station === 'smt_t') {
    void openBoards(row, 'T')
    return
  }
  if (st.key === 'aoi_b' || st.station === 'smt_b') {
    void openBoards(row, 'B')
    return
  }
  if (st.kind === 'process' && st.station) {
    void openProcessList(row, st.station)
    return
  }
  if (st.device === 'smt' || st.device === 'smt_t') void openBoards(row, 'T')
  else if (st.device === 'smt_b') void openBoards(row, 'B')
  else if (st.device === 'pre_oven') void openPreOvenAoiBoards(row)
  else if (st.device === 'post_oven') void openPostOvenAoiBoards(row)
  else if (st.device === 'ict') void openIctBoards(row)
  else if (st.device === 'ate') void openStationProgress(row, 'ate', openAteBoards)
  else if (st.device === 'assy_fct') void openStationProgress(row, 'assy_fct', openAssyFctBoards)
  else if (st.device === 'assy_aging') void openStationProgress(row, 'assy_aging', openAssyAgingBoards)
}

function goMatPath(row: SrmOrder, path: string) {
  const so = soIdFromStuck(row.stuck_path || '')
  const q = so ? `so_id=${so}` : row.purchase_no ? `q=${encodeURIComponent(row.purchase_no)}` : ''
  router.push(q ? `${path}?${q}` : path)
}

const loading = ref(false)
/** 有旧表时的静默刷新：只转「刷新」按钮，不挡整表 */
const listRefreshing = ref(false)
const syncing = ref(false)
const orders = ref<SrmOrder[]>([])
/** 仅空表首次加载才全表转圈，避免刷新干等几秒 */
const tableBlockingLoading = computed(() => loading.value && orders.value.length === 0)
const customers = ref<CustomerOption[]>([])
const customerSelectOptions = ref<CustomerOption[]>([])
const customerFilterQuery = ref('')
const customerLookupLoading = ref(false)
const statusOptions = ref<StatusOption[]>([])
const { page, pageSize, clampToTotal, applyPageSize, applyCurrentPage } = usePersistedPager({
  key: 'orders.progress',
  defaultPageSize: 50,
})
/** 主列表默认 50；分页器最大 500，请求再封顶，禁止一次拉 5000+ */
const MAIN_PAGE_SIZE_CAP = 500
/** 抽屉明细渲染上限。导出走独立接口，不跟这个上限。 */
const DRAWER_LIST_LIMIT = 500
function listTruncated(total?: number | null, shown?: number | null) {
  const n = Number(shown || 0)
  const t = Number(total || 0)
  return n >= DRAWER_LIST_LIMIT || (t > n && n > 0)
}
const total = ref(0)

const filters = reactive<OrderFilters>({
  customer_id: '',
  keyword: '',
  completed: 'incomplete',
  srm_status: '',
  receive_filter: 'all',
  workorder_filter: 'has',
  device_data: 'all',
  date_field: 'purchase',
  date_from: '',
  date_to: '',
  controlled: 'all',
  purchase_no: '',
  model_code: '',
  batch_pur_qty: '',
  line_key: '',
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

const prepConfirmOpen = ref(false)
const prepConfirmSaving = ref(false)
const prepConfirmRow = ref<SrmOrder | null>(null)

const { can } = usePerms()
const _prepPages = ['prd-order-track', 'so-flow', 'orders-list'] as const
const canPrepConfirm = computed(() =>
  _prepPages.some((p) => can(p, 'edit') || can(p, 'audit')),
)
const canPrepRevert = computed(() => _prepPages.some((p) => can(p, 'unaudit')))

function isPrepDone(row: SrmOrder | null | undefined) {
  if (!row) return false
  const st = String(row.prep_status || '').toLowerCase()
  if (st === 'done' || st === '完成') return true
  if (st === 'pending' || st === '未完成') return false
  return Number(row.prep_qty || 0) > 0
}

function prepStatusTitle(row: SrmOrder) {
  if (!isPrepDone(row)) return '点击确认成型完成'
  const who = row.prep_confirmed_by || ''
  const when = row.prep_confirmed_at || ''
  if (who || when) return `已完成${who ? ' · ' + who : ''}${when ? ' · ' + when : ''}`
  return '已完成 · 点击可改回未完成'
}

function openPrepConfirm(row: SrmOrder) {
  prepConfirmRow.value = row
  prepConfirmOpen.value = true
}

async function submitPrepConfirm(status: 'done' | 'pending') {
  const row = prepConfirmRow.value
  if (!row?.line_key) return
  prepConfirmSaving.value = true
  try {
    const out = await setPrepConfirm(row.line_key, { status })
    row.prep_status = out.status || status
    row.prep_confirmed_by = out.confirmed_by || ''
    row.prep_confirmed_at = out.confirmed_at || null
    if (status === 'done') {
      row.prep_qty = Math.round(Number(out.batch_pur_qty || row.batch_pur_qty || 0)) || 1
    } else {
      row.prep_qty = 0
    }
    ElMessage.success(status === 'done' ? '成型已确认完成' : '已改回未完成')
    prepConfirmOpen.value = false
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '成型确认失败')
  } finally {
    prepConfirmSaving.value = false
  }
}

const processListOpen = ref(false)
const processListLoading = ref(false)
const processListPurchaseNo = ref('')
const processListStation = ref<ProcessStation | ''>('plugin')
const processListModel = ref('')
const processListLineKey = ref('')
const processListQty = ref<number | null>(null)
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
  const head = inboundStatusFilter.value === 'shipped' ? '出货编码' : '包装明细'
  const parts = [head]
  if (inboundPurchaseNo.value) parts.push(inboundPurchaseNo.value)
  if (inboundModel.value) parts.push(inboundModel.value)
  return parts.join(' · ')
})
const inboundExportLabel = computed(() =>
  inboundStatusFilter.value === 'shipped' ? '导出出货明细' : '导出包装明细',
)
const inboundShipDay = ref('')

/** AOI 最终判定：人工即最终（有人工用人工，否则用 result） */
function aoiFinalOf(row: {
  final_result?: string | null
  manual_result?: string | null
  result?: string | null
}): string {
  const raw = String(row.final_result || row.manual_result || row.result || '')
    .trim()
    .toUpperCase()
  if (!raw) return ''
  if (raw === 'FALL' || raw === 'NG') return 'FAIL'
  return raw
}

const processListItems = ref<
  Array<{
    id: number
    barcode: string
    operator?: string | null
    scanned_at?: string | null
    ori_result?: string | null
    manual_result?: string | null
    final_result?: string | null
  }>
>([])
const processListShowJudgment = computed(
  () =>
    processListStation.value === 'post_solder' ||
    processListItems.value.some(
      (x) => !!(x.ori_result || x.manual_result || x.final_result),
    ),
)
const processListTitle = computed(() => {
  const names: Record<string, string> = {
    prep: '成型',
    plugin: '插件',
    post_solder: '后焊',
    coating: '三防',
    burn: '烧录',
    assy: '组装',
    assy_fct: '组装ATE测试',
  }
  const label = names[processListStation.value] || '工序'
  const no = processListPurchaseNo.value || ''
  if (processListStation.value === 'post_solder') {
    return no ? `后焊明细 - ${no}` : '后焊明细'
  }
  return `${label}扫码 · ${no}`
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
const aoiDefectOpen = ref(false)
const aoiDefectRow = ref<{
  barcode?: string
  model_code?: string | null
  result?: string | null
  defect_items?: Array<{ refdes?: string; part_type?: string; phenomenon?: string }> | null
  defect_pairs?: string | null
  fail_reason?: string | null
  defect_summary?: string | null
  defect_detail?: string | null
  aoi_remark?: string | null
  defect_phenomenon?: string | null
} | null>(null)
const aoiDefectFallback = computed(() => {
  const r = aoiDefectRow.value
  if (!r) return ''
  return (
    r.defect_pairs ||
    r.fail_reason ||
    r.defect_summary ||
    r.defect_detail ||
    r.aoi_remark ||
    ''
  )
})
function defectItemCount(row: {
  defect_items?: Array<unknown> | null
  defect_pairs?: string | null
  fail_reason?: string | null
  defect_summary?: string | null
  defect_detail?: string | null
  aoi_remark?: string | null
}): number {
  const items = row.defect_items
  if (Array.isArray(items) && items.length) return items.length
  const text = (
    row.defect_pairs ||
    row.fail_reason ||
    row.defect_summary ||
    row.defect_detail ||
    row.aoi_remark ||
    ''
  ).trim()
  if (!text) return 0
  return text.split(/[;；|、]/).map((s) => s.trim()).filter(Boolean).length || 1
}
function openAoiDefectDetail(row: {
  barcode?: string
  model_code?: string | null
  result?: string | null
  defect_items?: Array<{ refdes?: string; part_type?: string; phenomenon?: string }> | null
  defect_pairs?: string | null
  fail_reason?: string | null
  defect_summary?: string | null
  defect_detail?: string | null
  aoi_remark?: string | null
  defect_phenomenon?: string | null
}) {
  aoiDefectRow.value = row
  aoiDefectOpen.value = true
}
const boardsLoading = ref(false)
const boardsPurchaseNo = ref('')
const boardsCustomerId = ref('')
const boardsModelCode = ref('')
const boardsLineKey = ref('')
const boardsQty = ref<number | null>(null)
const boardsKeyword = ref('')
const boardsResultFilter = ref('')
/** AOI-T / AOI-B 点进时的面别过滤：'' | 'T' | 'B' */
const boardsSideFilter = ref('')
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
const postOvenOpen = ref(false)
const postOvenLoading = ref(false)
const postOvenPurchaseNo = ref('')
const postOvenCustomerId = ref('')
const postOvenModelCode = ref('')
const postOvenKeyword = ref('')
const postOvenResultFilter = ref('')
const postOvenSummary = ref<OrderPostOvenAoiSummary | null>(null)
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
const ateKind = ref<'ate' | 'assy_fct' | 'assy_aging'>('ate')
const ateDrawerTitle = computed(() => {
  if (ateKind.value === 'assy_fct') return '组装ATE测试数据'
  if (ateKind.value === 'assy_aging') return '组装老化数据'
  return 'ATE测试数据'
})
const ateLoading = ref(false)
const atePurchaseNo = ref('')
const ateCustomerId = ref('')
const ateKeyword = ref('')
const ateResultFilter = ref('')
const ateSummary = ref<OrderAteBoardSummary | null>(null)
const ateReportOpen = ref(false)
const ateReportLoading = ref(false)
const ateReport = ref<AteReportDetail | null>(null)
const ateExporting = ref(false)
const ateReportExporting = ref(false)
const ateRowExportingId = ref<number | null>(null)
const controlLoading = ref(false)
const controlRows = ref<MaterialControl[]>([])
const controlPurchaseNo = ref('')

let notifyTimer: ReturnType<typeof setInterval> | null = null
let ordersRefreshTimer: ReturnType<typeof setInterval> | null = null
/** 已关闭订单列表定时自动刷新；需要最新数据请点刷新 */
const ORDERS_AUTO_REFRESH_MS = 0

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
    kitOpen.value ||
    batchKitResultOpen.value,
)

/** 勾选 / 抽屉 / 改备注 / 输入中：自动刷新让路 */
const ordersInteractionBusy = computed(
  () =>
    ordersOverlayOpen.value ||
    selectedOrders.value.length > 0 ||
    !!savingRemarkKey.value ||
    loading.value,
)

function startOrdersAutoRefresh() {
  stopOrdersAutoRefresh()
  if (!ORDERS_AUTO_REFRESH_MS) return
  ordersRefreshTimer = setInterval(() => {
    if (document.visibilityState === 'hidden') return
    if (ordersInteractionBusy.value || isEditingField()) return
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

function issuedSetsTitle(row: SrmOrder) {
  const prog = Number(row.mo_issued_sets || 0)
  const book = Number(row.mo_issued_sets_book ?? NaN)
  if (Number.isFinite(book) && Math.abs(book - prog) > 1e-6) {
    return `进度已领 ${fmtQty(prog)}（含线边已够）；账面发料套 ${fmtQty(book)}`
  }
  return `进度已领 ${fmtQty(prog)}（发料实发+本单线边已够）`
}

function pickTagType(status?: string | null) {
  if (status === 'issued') return 'success'
  if (status === 'ready') return 'warning'
  if (status === 'partial') return 'warning'
  return 'danger'
}

function pickLinkType(status?: string | null) {
  if (status === 'issued') return 'success'
  if (status === 'ready') return 'warning'
  if (status === 'partial') return 'warning'
  return 'danger'
}

function pickActionLabel(status?: string | null, label?: string | null) {
  if (status === 'open') return '待调拨'
  if (status === 'partial') return label || '调拨中'
  if (status === 'ready') return label || '待领用'
  if (status === 'issued') return label || '已领用'
  return label || '待调拨'
}

function pickDocId(row: SrmOrder, group: 'SMT' | 'DIP' | 'ASSY') {
  if (group === 'DIP') return Number(row.pick_dip_doc_id || 0)
  if (group === 'ASSY') return Number(row.pick_assy_doc_id || 0)
  return Number(row.pick_smt_doc_id || 0)
}

function pickStatusOf(row: SrmOrder, group: 'SMT' | 'DIP' | 'ASSY') {
  if (group === 'DIP') return row.pick_dip
  if (group === 'ASSY') return row.pick_assy
  return row.pick_smt
}

function pickActingId(row: SrmOrder, group: 'SMT' | 'DIP' | 'ASSY') {
  return `${row.line_key || row.id}:${group}`
}

function pickActionTitle(row: SrmOrder, group: 'SMT' | 'DIP' | 'ASSY') {
  const st = pickStatusOf(row, group)
  if (st === 'ready') return '点此车间领用'
  if (st === 'issued') return '已领用，可去工序过站'
  if (st === 'partial') return '仓库调拨中，请到「物料进度」继续调拨'
  return '尚未调入线边，请到「物料进度」由仓库调拨'
}

const pickActingKey = ref('')

function canOpenPick(row: SrmOrder) {
  return Number(row.mo_id || 0) > 0 || !!(row.mo_no || row.workorder_no || '').trim()
}

function goMaterialProgress(row: SrmOrder) {
  const sid = Number(row.so_id || 0)
  const q = String(row.purchase_no || '').trim()
  const parts = [sid ? `so_id=${sid}` : '', q ? `q=${encodeURIComponent(q)}` : ''].filter(Boolean)
  void router.push(parts.length ? `/warehouse/material-progress?${parts.join('&')}` : '/warehouse/material-progress')
}

async function onPickColumnClick(row: SrmOrder, group: 'SMT' | 'DIP' | 'ASSY') {
  const st = pickStatusOf(row, group)
  const gLabel = group === 'ASSY' ? '组装' : group
  if (st === 'ready') {
    await onConfirmDeptReceive(row, group)
    return
  }
  if (st === 'issued') {
    ElMessage.success(`${gLabel}已领用，可直接去工序过站`)
    return
  }
  ElMessage.info(`${gLabel}请到「物料进度」由仓库调拨入线边；调拨完成后回到本页点「待领用」`)
  goMaterialProgress(row)
}

async function resolveDeptDocId(row: SrmOrder, group: 'SMT' | 'DIP' | 'ASSY') {
  let docId = pickDocId(row, group)
  if (docId > 0) return docId
  const moId = Number(row.mo_id || 0)
  if (!(moId > 0)) return 0
  try {
    const r = await fetchPendingDeptDoc({ mo_id: moId, mount_group: group })
    return Number(r.doc_id || 0)
  } catch {
    return 0
  }
}

/** 领用/入线边后立刻改本行领料列，避免 quiet 轻量刷新仍显示旧状态 */
function patchRowPickStatus(
  row: SrmOrder,
  group: 'SMT' | 'DIP' | 'ASSY',
  status: 'ready' | 'issued' | 'open' | '',
  label: string,
) {
  const target = orders.value.find((r) => r.line_key === row.line_key) || row
  if (group === 'SMT') {
    target.pick_smt = status
    target.pick_smt_label = label
    if (status === 'issued') target.pick_smt_doc_id = 0
  } else if (group === 'DIP') {
    target.pick_dip = status
    target.pick_dip_label = label
    if (status === 'issued') target.pick_dip_doc_id = 0
  } else {
    target.pick_assy = status
    target.pick_assy_label = label
    if (status === 'issued') target.pick_assy_doc_id = 0
  }
}

async function onConfirmDeptReceive(row: SrmOrder, group: 'SMT' | 'DIP' | 'ASSY') {
  const gLabel = group === 'ASSY' ? '组装' : group
  const key = pickActingId(row, group)
  pickActingKey.value = key
  try {
    const docId = await resolveDeptDocId(row, group)
    if (!(docId > 0)) {
      ElMessage.warning(`${gLabel}没有待领用发料单（可能已领完，请刷新）`)
      await loadOrders({ quiet: true, forcePick: true })
      return
    }
    try {
      await ElMessageBox.confirm(
        `确认领用本单 ${gLabel} 线边物料？将按计划与实发取小扣减线边仓结存。`,
        '车间领用',
        { type: 'warning', confirmButtonText: '确认领用', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
    await deptReceiveMaterialDoc(docId)
    patchRowPickStatus(row, group, 'issued', '已领用')
    ElMessage.success(`${gLabel}已确认领用`)
    await loadOrders({ quiet: true, forcePick: true })
    await offerNextStep(
      router,
      NextStepPresets.afterDeptReceive({
        q: String(row.purchase_no || row.mo_no || '').trim() || undefined,
        so_id: row.so_id != null ? Number(row.so_id) || null : null,
        group,
      }),
    )
  } catch (e: any) {
    ElMessage.error(e?.message || '领用失败')
  } finally {
    pickActingKey.value = ''
  }
}

function rowHasIssuedMaterial(row: SrmOrder) {
  if (Number(row.mo_issued_sets || 0) > 0) return true
  return [row.pick_smt, row.pick_dip, row.pick_assy].some((s) => String(s || '').trim() === 'issued')
}

function mcKitLabel(row: SrmOrder) {
  const lab = String(row.mc_kit_status_label || '').trim()
  const st = String(row.mc_kit_status || '').trim()
  if (st === 'issued' || lab === '已领料') return '已领料'
  if (st === 'in_prod' || lab === '已开线') return '已开线'
  if (lab && lab !== '—') return lab
  if (st === 'ready') return '齐套'
  if (st === 'partial') return '部分齐'
  if (st === 'shortage' || st === 'unkit') return '欠料'
  if (st === 'no_bom') return '无BOM'
  if (st === 'empty_bom') return 'BOM空'
  // 前端兜底：未锁且已领料时勿显示未运算（与列表接口口径一致）
  if (row.material_lock_status !== 'posted' && rowHasIssuedMaterial(row)) return '已领料'
  return '未运算'
}

function mcKitTagType(row: SrmOrder) {
  const st = String(row.mc_kit_status || '').trim()
  if (st === 'ready' || st === 'issued') return 'success'
  if (st === 'in_prod') return 'warning'
  if (st === 'partial') return 'warning'
  if (st === 'shortage' || st === 'unkit') return 'danger'
  if (st === 'no_bom' || st === 'empty_bom') return 'info'
  if (row.material_lock_status !== 'posted' && rowHasIssuedMaterial(row)) return 'success'
  return kitTagType(st || 'pending')
}

const fusionOpen = ref(false)
const fusionMoId = ref(0)
const fusionTitle = ref('全链路')

function moQtyMismatch(row: SrmOrder) {
  const lineQty = Number(row.batch_pur_qty || 0)
  const moQty = Number(row.mo_qty || 0)
  const moId = Number(row.mo_id || 0)
  return moId > 0 && lineQty > 0 && moQty > 0 && Math.abs(lineQty - moQty) > 1e-6
}

function openFusion(row: SrmOrder) {
  const id = Number(row.mo_id || 0)
  if (!id) {
    ElMessage.warning('该行还没有关联加工单')
    return
  }
  if (moQtyMismatch(row)) {
    ElMessage.warning(
      `本行数量 ${Number(row.batch_pur_qty || 0)} 无对应加工单，不可共用其它行的加工单` +
        `${row.mo_no ? `（${row.mo_no}·${Number(row.mo_qty || 0)}）` : ''}`,
    )
    return
  }
  fusionMoId.value = id
  fusionTitle.value = `全链路 · ${row.purchase_no || ''} ${row.product_goods_no || ''}`
  fusionOpen.value = true
}

/** 包装入箱合计 = 待发 + 待审 + 已出库 */
function inboundQty(row: SrmOrder) {
  return (
    Number(row.pending_ship_qty || 0) +
    Number(row.awaiting_ship_qty || 0) +
    Number(row.shipped_local_qty || 0)
  )
}

function isFinishedPackOrder(row: SrmOrder) {
  const c = String(row.order_category || '').trim().toLowerCase()
  return c === 'finished' || c === '成品' || c === '成品类' || c.includes('finished')
}

/** PCBA包装 → 订单进度「包装」列（成品单不计入此列） */
function pcbaPackInboundQty(row: SrmOrder) {
  if (isFinishedPackOrder(row)) return 0
  return inboundQty(row)
}

/** 整机包装列 = 成品装箱入箱 + 工序整机/栈板过站数 */
function finishedPackQty(row: SrmOrder) {
  const processQty = Number(row.packing_qty || 0)
  if (isFinishedPackOrder(row)) return inboundQty(row) + processQty
  return processQty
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
  // keep-alive：点工序数字/「扫」进 /production/stations 时本页未销毁，
  // 绝不能在别的路由上清 q/so_id，否则扫码页会被当成直开踢回订单进度
  if (route.path !== '/orders') return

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
  // 再次确认仍在订单进度（await 期间可能已点进扫码页）
  if (route.path !== '/orders') return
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
    await router.replace({ path: '/orders', query: cleaned })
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
const codeScanTotal = ref(0)
const codeInputRef = ref<{ focus?: () => void } | null>(null)

const CODE_STATION_ORDER: Array<{ code: ProcessStation; label: string }> = [
  { code: 'prep', label: '成型确认' },
  { code: 'smt', label: 'AOI检验' },
  { code: 'plugin', label: '插件' },
  { code: 'pre_oven', label: 'DIP-炉前AOI' },
  { code: 'post_oven', label: 'DIP-炉后AOI' },
  { code: 'post_solder', label: '后焊' },
  { code: 'ict', label: 'ICT测试' },
  { code: 'burn', label: '软件烧录' },
  { code: 'ate', label: 'ATE测试' },
  { code: 'coating_load', label: '涂覆上板' },
  { code: 'coating', label: '涂覆QC检验' },
  { code: 'assy', label: '组装' },
  { code: 'assy_fct', label: '组装ATE测试' },
  { code: 'assy_aging', label: '组装老化' },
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
/** 点料号进入：只打开该销售明细行工序 */
const flowFocusLineId = ref(0)
const flowFocusMaterialCode = ref('')
const flowFocusEngProcess = ref(false)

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

async function openOrderFlow(row: SrmOrder, opts?: { focusEngProcess?: boolean }) {
  flowSoNo.value = row.purchase_no || ''
  flowSoId.value = 0
  // 带上本行料号；点料号时额外切到工程节点只读展示机型图（无弹窗）
  flowFocusLineId.value = soLineIdFromRow(row)
  flowFocusMaterialCode.value = String(row.product_goods_no || row.material_code || '').trim()
  flowFocusEngProcess.value = Boolean(opts?.focusEngProcess)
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

/** 点料号：打开订单流程并聚焦该料号机型工艺（右侧展示，无弹窗） */
async function openLineProcessFromRow(row: SrmOrder) {
  await openOrderFlow(row, { focusEngProcess: true })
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

const ordersTableRef = ref<{ clearSelection?: () => void } | null>(null)
const selectedOrders = ref<SrmOrder[]>([])
const batchKitRunning = ref(false)
const batchKitResultOpen = ref(false)
const batchKitResult = ref<McKittingResult | null>(null)
const batchKitFilter = ref<'all' | 'short'>('short')
const batchKitLockOpen = ref(false)

async function onBatchKitLockDone() {
  const items = batchKitResult.value?.items || []
  for (const row of orders.value) {
    const lid = soLineIdFromRow(row)
    const sid = soIdFromRow(row)
    const code = String(row.product_goods_no || '').trim()
    const hit = items.find(
      (it) =>
        (lid > 0 && Number(it.line_id) === lid) ||
        (sid > 0 &&
          Number(it.so_id) === sid &&
          code &&
          String(it.material_code || '').trim() === code),
    )
    if (!hit) continue
    row.mc_kit_status = hit.kitting_status || row.mc_kit_status
    row.mc_kit_status_label = hit.kitting_status_label || row.mc_kit_status_label
    row.material_lock_status = hit.material_lock_status || row.material_lock_status
    row.material_lock_status_label =
      hit.material_lock_status_label || row.material_lock_status_label
    row.material_lock_no = hit.material_lock_no || row.material_lock_no
    if (hit.material_lock_status === 'posted' && Number(hit.line_id) > 0) {
      kitPatchByLineId.value[Number(hit.line_id)] = {
        mc_kit_status: hit.kitting_status || 'ready',
        mc_kit_status_label: hit.kitting_status_label || '齐套',
        material_lock_status: 'posted',
        material_lock_status_label: hit.material_lock_status_label || '已锁料',
        material_lock_no: hit.material_lock_no || '',
      }
    }
  }
  batchKitResultOpen.value = false
  clearOrdersSelection()
  try {
    await loadOrders()
  } catch {
    /* 列表局部已更新 */
  }
}

function clearOrdersSelection() {
  selectedOrders.value = []
  ordersTableRef.value?.clearSelection?.()
}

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
      // 「已领料/已开线」只是展示旁路，不算作已齐套运算
      if (!st || st === 'pending' || st === 'issued' || st === 'in_prod') return false
      return r.material_lock_status !== 'posted'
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
      ? `命中缓存：共运算 ${Number(result.line_count || toRunLineIds.length) || 0} 款，齐料 ${Number(result.ready_count || 0) || 0} 款`
      : `运算完成：共运算 ${Number(result.line_count || toRunLineIds.length) || 0} 款，齐料 ${Number(result.ready_count || 0) || 0} 款`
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
          row.material_lock_status = 'none'
          row.material_lock_status_label = '未锁'
          row.material_lock_no = ''
          if (rowHasIssuedMaterial(row)) {
            row.mc_kit_status = 'issued'
            row.mc_kit_status_label = '已领料'
          } else {
            row.mc_kit_status = 'pending'
            row.mc_kit_status_label = '未运算'
          }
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
  // 锁料/齐套写后：静默但必须带 pick/kit 相关列，避免轻量刷新保留旧状态
  void loadOrders({ quiet: true, forcePick: true })
}

async function openOrderFlowBySoId(sid: number, soNo?: string, lineId?: number) {
  if (!(sid > 0)) return
  flowSoId.value = sid
  flowSoNo.value = soNo || `#${sid}`
  flowFocusLineId.value = Number(lineId || 0)
  flowOpen.value = true
  flowLoading.value = false
}

function onFlowDrawerClosed() {
  flowFocusLineId.value = 0
  flowFocusMaterialCode.value = ''
  flowFocusEngProcess.value = false
}

function goBindBomFromFlow() {
  if (!(flowSoId.value > 0)) return
  flowOpen.value = false
  router.push(salesOrdersBindPath(flowSoId.value))
}

function onFlowUpdated() {
  void loadOrders({ quiet: true, forcePick: true })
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
  codeScanTotal.value = 0
  codeOpen.value = true
  codeLoading.value = true
  try {
    const model = stationRowModel(row)
    const lk = String(row.line_key || '').trim()
    const qty = Number(row.batch_pur_qty || 0)
    const data = await fetchProcessScans(codeOrder.value, {
      limit: DRAWER_LIST_LIMIT,
      ...(model ? { model_code: model } : {}),
      ...(lk ? { line_key: lk } : {}),
      ...(qty > 0 ? { batch_pur_qty: qty } : {}),
    })
    codeScanItems.value = data.items || []
    codeScanTotal.value = Number(data.total_distinct ?? data.total ?? codeScanItems.value.length)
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

function stripCustomerCodePrefix(code: string): string {
  const s = (code || '').trim()
  let i = 0
  while (i < s.length && /[A-Za-z]/.test(s[i]!)) i += 1
  return s.slice(i)
}

function customerOptionCode(c: CustomerOption): string {
  const explicit = (c.code || '').trim()
  if (explicit) return explicit
  const id = (c.id || '').trim()
  if (id.toLowerCase().startsWith('ems:')) return id.slice(4).trim()
  return id
}

function customerOptionLabel(c: CustomerOption): string {
  return codeNameLabel({ id: c.id, code: customerOptionCode(c), name: c.name })
}

function customerMatchesQuery(c: CustomerOption, raw: string): boolean {
  return codeNameMatches({ id: c.id, code: customerOptionCode(c), name: c.name }, raw)
}

function resetCustomerSelectOptions(query = '') {
  const q = (query || '').trim()
  customerFilterQuery.value = q
  if (!q) {
    customerSelectOptions.value = customers.value.slice()
    return
  }
  customerSelectOptions.value = customers.value.filter((c) => customerMatchesQuery(c, q))
}

let customerLookupTimer: ReturnType<typeof setTimeout> | null = null

function onCustomerFilterMethod(query: string) {
  resetCustomerSelectOptions(query)
  if (customerLookupTimer) clearTimeout(customerLookupTimer)
  const q = (query || '').trim()
  if (!q || customerSelectOptions.value.length > 0) return
  // 本地无命中时，按客户代码自动查主数据并带出选项
  customerLookupTimer = setTimeout(() => {
    void lookupCustomerCodeIntoOptions(q)
  }, 280)
}

async function lookupCustomerCodeIntoOptions(q: string) {
  if ((customerFilterQuery.value || '').trim() !== q) return
  customerLookupLoading.value = true
  try {
    const cust = await fetchCustomerByCode(q)
    if ((customerFilterQuery.value || '').trim() !== q) return
    const code = (cust.code || q).trim()
    const name = (cust.name || '').trim()
    const matched = pickCustomerByCode(code, name)
    const opt: CustomerOption = matched
      ? { ...matched, code: customerOptionCode(matched) || code }
      : { id: `ems:${code}`, name: name || code, code }
    ensureCustomerOption(opt)
    resetCustomerSelectOptions(q)
  } catch {
    /* 输入中未命中不打断；回车时再提示 */
  } finally {
    customerLookupLoading.value = false
  }
}

function onCustomerSelectVisible(open: boolean) {
  if (open) resetCustomerSelectOptions(customerFilterQuery.value)
  else if (!filters.customer_id) customerFilterQuery.value = ''
}

function ensureCustomerOption(opt: CustomerOption) {
  if (!opt?.id) return
  if (!customers.value.some((c) => c.id === opt.id)) {
    customers.value = [opt, ...customers.value]
  }
  if (!customerSelectOptions.value.some((c) => c.id === opt.id)) {
    customerSelectOptions.value = [opt, ...customerSelectOptions.value]
  }
}

function pickCustomerByCode(code: string, name = ''): CustomerOption | null {
  const key = (code || '').trim().toLowerCase()
  if (!key) return null
  const keyStrip = stripCustomerCodePrefix(key).toLowerCase()
  const nameKey = (name || '').trim()
  const list = customers.value
  const exact =
    list.find((c) => customerOptionCode(c).toLowerCase() === key) ||
    list.find((c) => (c.id || '').toLowerCase() === `ems:${key}`) ||
    list.find((c) => (c.id || '').toLowerCase() === key)
  if (exact) return exact
  if (keyStrip) {
    const byStrip = list.filter((c) => stripCustomerCodePrefix(customerOptionCode(c)).toLowerCase() === keyStrip)
    if (byStrip.length === 1) return byStrip[0]!
  }
  if (nameKey) {
    const byName = list.filter((c) => (c.name || '').includes(nameKey) || nameKey.includes((c.name || '').replace(/\s*\(\d+\)\s*$/, '')))
    if (byName.length === 1) return byName[0]!
    const clean = nameKey.replace(/\s*\(\d+\)\s*$/, '')
    const hit = list.find((c) => (c.name || '').replace(/\s*\(\d+\)\s*$/, '') === clean)
    if (hit) return hit
  }
  return null
}

async function onCustomerCodeConfirm() {
  const q = (customerFilterQuery.value || '').trim()
  if (!q) return
  const localHits = customers.value.filter((c) => customerMatchesQuery(c, q))
  if (localHits.length === 1) {
    filters.customer_id = localHits[0]!.id
    await onCustomerChange()
    return
  }
  customerLookupLoading.value = true
  try {
    const cust = await fetchCustomerByCode(q)
    const code = (cust.code || q).trim()
    const name = (cust.name || '').trim()
    const matched = pickCustomerByCode(code, name)
    if (matched) {
      ensureCustomerOption({ ...matched, code: customerOptionCode(matched) || code })
      filters.customer_id = matched.id
    } else {
      const opt: CustomerOption = {
        id: `ems:${code}`,
        name: name || code,
        code,
      }
      ensureCustomerOption(opt)
      filters.customer_id = opt.id
    }
    customerFilterQuery.value = ''
    resetCustomerSelectOptions('')
    await onCustomerChange()
  } catch (e) {
    const msg =
      e instanceof ApiError
        ? e.message
        : e instanceof Error
          ? e.message
          : `未找到客户代码：${q}`
    ElMessage.warning(msg)
  } finally {
    customerLookupLoading.value = false
  }
}

async function loadCustomers() {
  customers.value = await mergeCustomers()
  resetCustomerSelectOptions(customerFilterQuery.value)
}

async function loadStatusOptions() {
  statusOptions.value = await fetchStatusOptions(filters.customer_id || '')
}

function buildFilterPayload(): OrderFilters {
  const f: OrderFilters = { ...filters }
  delete f.new_only
  if (routeSoId.value > 0) f.so_id = routeSoId.value
  else delete f.so_id
  return f
}

/** 列表加载代数：翻页/筛选时作废进行中的「补汇总」请求，避免旧数据盖新表 */
let ordersLoadSeq = 0
/** 设备汇总代数：与静默刷新解耦。AOI 入库会推高 rev→静默刷，不能冲掉补汇总 */
let deviceEnrichSeq = 0
/** 静默刷新计数：每 3 次才带一次设备汇总，其余保留本页已有 AOI/ICT/ATE 数字 */
let quietDeviceTick = 0

/** App 体感：本机短缓存（按账号），进页/刷新先出旧屏再静默换新；不碰扫码 */
const ORDERS_LIST_CACHE_TTL_MS = 30 * 60 * 1000
const ORDERS_LIST_CACHE_PREFIX = 'ems_orders_list_cache:v1:'

function ordersListCacheUser() {
  const u = auth.user as { username?: string; id?: number | string } | null
  return String(u?.username || u?.id || 'anon')
}

function ordersListCacheKey(f: OrderFilters, pageNow: number, sizeNow: number) {
  return JSON.stringify({
    u: ordersListCacheUser(),
    page: pageNow,
    size: sizeNow,
    f: {
      keyword: f.keyword || '',
      completed: f.completed || '',
      srm_status: f.srm_status || '',
      date_from: f.date_from || '',
      date_to: f.date_to || '',
      date_field: f.date_field || '',
      receive_filter: f.receive_filter || '',
      customer_id: f.customer_id || '',
      controlled: f.controlled || '',
      biz_kind: f.biz_kind || '',
      workorder_filter: f.workorder_filter || '',
      device_data: f.device_data || '',
      so_id: f.so_id || 0,
      purchase_no: f.purchase_no || '',
      model_code: f.model_code || '',
    },
  })
}

function readOrdersListCache(filterKey: string): { total: number; rows: SrmOrder[] } | null {
  try {
    const raw = localStorage.getItem(ORDERS_LIST_CACHE_PREFIX + ordersListCacheUser())
    if (!raw) return null
    const parsed = JSON.parse(raw) as {
      at?: number
      filterKey?: string
      total?: number
      rows?: SrmOrder[]
    }
    if (!parsed || parsed.filterKey !== filterKey) return null
    if (Date.now() - Number(parsed.at || 0) > ORDERS_LIST_CACHE_TTL_MS) return null
    if (!Array.isArray(parsed.rows) || !parsed.rows.length) return null
    return { total: Number(parsed.total) || 0, rows: parsed.rows }
  } catch {
    return null
  }
}

function persistOrdersListCache() {
  if (!orders.value.length) return
  try {
    const sizeNow = Math.min(Math.max(Number(pageSize.value) || 50, 1), MAIN_PAGE_SIZE_CAP)
    const filterKey = ordersListCacheKey(buildFilterPayload(), page.value, sizeNow)
    localStorage.setItem(
      ORDERS_LIST_CACHE_PREFIX + ordersListCacheUser(),
      JSON.stringify({
        at: Date.now(),
        filterKey,
        total: total.value,
        rows: orders.value,
      }),
    )
  } catch {
    /* quota / private mode */
  }
}

/** 空表时用本机缓存秒开；命中返回 true */
function hydrateOrdersListCache(): boolean {
  if (orders.value.length) return true
  const sizeNow = Math.min(Math.max(Number(pageSize.value) || 50, 1), MAIN_PAGE_SIZE_CAP)
  const hit = readOrdersListCache(ordersListCacheKey(buildFilterPayload(), page.value, sizeNow))
  if (!hit) return false
  orders.value = hit.rows
  total.value = hit.total
  applyKitPatchesToOrders()
  return true
}

function applyOrderRows(rows: SrmOrder[], opts?: { quiet?: boolean; keepDeviceFrom?: Map<string, SrmOrder> }) {
  const quiet = !!opts?.quiet
  const keepFrom = opts?.keepDeviceFrom
  const mapped = rows.map((o) => {
    const drafting = quiet && savingRemarkKey.value !== o.line_key && remarkDraft.has(o.line_key)
    const keepRemark = drafting ? (remarkDraft.get(o.line_key) ?? o.remark ?? '') : o.remark || ''
    remarkDraft.set(o.line_key, keepRemark)
    const prev = keepFrom?.get(o.line_key)
    if (prev) {
      return {
        ...o,
        remark: keepRemark,
        aoi_test_qty: prev.aoi_test_qty ?? o.aoi_test_qty,
        aoi_t_qty: prev.aoi_t_qty ?? o.aoi_t_qty,
        aoi_b_qty: prev.aoi_b_qty ?? o.aoi_b_qty,
        pre_oven_aoi_qty: prev.pre_oven_aoi_qty ?? o.pre_oven_aoi_qty,
        post_oven_aoi_qty: prev.post_oven_aoi_qty ?? o.post_oven_aoi_qty,
        ict_test_qty: prev.ict_test_qty ?? o.ict_test_qty,
        ate_test_qty: prev.ate_test_qty ?? o.ate_test_qty,
        plugin_qty: prev.plugin_qty ?? o.plugin_qty,
        post_solder_qty: prev.post_solder_qty ?? o.post_solder_qty,
        coating_load_qty: prev.coating_load_qty ?? o.coating_load_qty,
        coating_qty: prev.coating_qty ?? o.coating_qty,
        qa_qty: prev.qa_qty ?? o.qa_qty,
        packing_qty: prev.packing_qty ?? o.packing_qty,
        order_category: o.order_category || prev.order_category,
        prep_qty: prev.prep_qty ?? o.prep_qty,
        prep_status: prev.prep_status ?? o.prep_status,
        prep_confirmed_by: prev.prep_confirmed_by ?? o.prep_confirmed_by,
        prep_confirmed_at: prev.prep_confirmed_at ?? o.prep_confirmed_at,
        burn_qty: prev.burn_qty ?? o.burn_qty,
        assy_qty: prev.assy_qty ?? o.assy_qty,
        assy_fct_qty: prev.assy_fct_qty ?? o.assy_fct_qty,
        assy_aging_qty: prev.assy_aging_qty ?? o.assy_aging_qty,
        tooling_registered_count: prev.tooling_registered_count ?? o.tooling_registered_count,
        tooling_complete: prev.tooling_complete ?? o.tooling_complete,
        tooling_status: prev.tooling_status ?? o.tooling_status,
        tooling_status_label: prev.tooling_status_label ?? o.tooling_status_label,
      }
    }
    return { ...o, remark: keepRemark }
  })
  // quiet：按 line_key 合并复用旧行对象，勾选不被整表替换冲掉
  orders.value = quiet
    ? mergeListByKey(orders.value, mapped, (r) => r.line_key)
    : mapped
  applyKitPatchesToOrders()
}

function mergeDeviceStats(richByKey: Map<string, SrmOrder>) {
  orders.value = orders.value.map((o) => {
    const rich = richByKey.get(o.line_key)
    if (!rich) return o
    return {
      ...o,
      aoi_test_qty: rich.aoi_test_qty,
      aoi_t_qty: rich.aoi_t_qty,
      aoi_b_qty: rich.aoi_b_qty,
      pre_oven_aoi_qty: rich.pre_oven_aoi_qty,
      post_oven_aoi_qty: rich.post_oven_aoi_qty,
      ict_test_qty: rich.ict_test_qty,
      ate_test_qty: rich.ate_test_qty,
      plugin_qty: rich.plugin_qty,
      post_solder_qty: rich.post_solder_qty,
      coating_load_qty: rich.coating_load_qty,
      coating_qty: rich.coating_qty,
      qa_qty: rich.qa_qty,
      packing_qty: rich.packing_qty,
      prep_qty: rich.prep_qty,
      prep_status: rich.prep_status,
      prep_confirmed_by: rich.prep_confirmed_by,
      prep_confirmed_at: rich.prep_confirmed_at,
      burn_qty: rich.burn_qty,
      assy_qty: rich.assy_qty,
      assy_fct_qty: rich.assy_fct_qty,
      assy_aging_qty: rich.assy_aging_qty,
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
      clearance_alert: rich.clearance_alert,
      clearance_alert_level: rich.clearance_alert_level,
      clearance_remain_hours: rich.clearance_remain_hours,
      clearance_due_at: rich.clearance_due_at,
      clearance_remain_qty: rich.clearance_remain_qty,
      clearance_edge_label: rich.clearance_edge_label,
      clearance_overdue_label: rich.clearance_overdue_label,
      clearance_path: rich.clearance_path,
      clearance_item_id: rich.clearance_item_id,
      mo_id: rich.mo_id,
      mo_no: rich.mo_no,
      mo_issued_sets: rich.mo_issued_sets,
      mo_issued_sets_book: rich.mo_issued_sets_book,
      mo_fg_qty: rich.mo_fg_qty,
      mo_qty: rich.mo_qty,
      customer_kit_status: rich.customer_kit_status ?? o.customer_kit_status,
      customer_kit_status_label: rich.customer_kit_status_label ?? o.customer_kit_status_label,
      collected_sets_qty: rich.collected_sets_qty ?? o.collected_sets_qty,
      pick_smt: rich.pick_smt,
      pick_smt_label: rich.pick_smt_label,
      pick_smt_doc_id: rich.pick_smt_doc_id,
      pick_dip: rich.pick_dip,
      pick_dip_label: rich.pick_dip_label,
      pick_dip_doc_id: rich.pick_dip_doc_id,
      pick_assy: rich.pick_assy,
      pick_assy_label: rich.pick_assy_label,
      pick_assy_doc_id: rich.pick_assy_doc_id,
    }
  })
}

async function enrichDeviceStatsForPage(
  f: Record<string, unknown>,
  pageNow: number,
  sizeNow: number,
  seq: number,
  enrichSeq: number,
) {
  try {
    const rich = await fetchOrders({
      ...f,
      page: pageNow,
      page_size: sizeNow,
      include_device_stats: true,
      include_live_kit: false,
    } as any)
    if (seq !== ordersLoadSeq || enrichSeq !== deviceEnrichSeq) return
    mergeDeviceStats(new Map(rich.map((r) => [r.line_key, r])))
    persistOrdersListCache()
  } catch {
    /* 补汇总失败忽略，旧数量继续显示 */
  }
}

/** 工具栏刷新：App 体感——不卸屏、保留勾选，静默换新 */
function onToolbarRefresh() {
  void loadOrders({ preserveSelection: true })
}

async function loadOrders(opts?: {
  quiet?: boolean
  forcePick?: boolean
  /** 手动刷新：保留勾选 */
  preserveSelection?: boolean
}) {
  const quiet = !!opts?.quiet
  const forcePick = !!opts?.forcePick
  // 空表先灌本机缓存，进页/F5 也能立刻有数可看
  if (!orders.value.length) hydrateOrdersListCache()
  const hasRows = orders.value.length > 0
  // 有旧屏（含缓存）就不挡表；仅真正无数据才全表 loading
  const softUi = quiet || hasRows
  const seq = quiet ? ordersLoadSeq : ++ordersLoadSeq
  if (!quiet) {
    deviceEnrichSeq += 1
    quietDeviceTick = 0
    if (!softUi) loading.value = true
    else listRefreshing.value = true
    clearUnlockedKitPatches()
    if (!opts?.preserveSelection) clearOrdersSelection()
  }
  const enrichSeq = deviceEnrichSeq
  try {
    const f = buildFilterPayload()
    const pageNow = page.value
    const sizeNow = Math.min(Math.max(Number(pageSize.value) || 50, 1), MAIN_PAGE_SIZE_CAP)
    if (pageSize.value !== sizeNow) pageSize.value = sizeNow

    // 领用/入线边后：静默但必须带领料列，且勿用旧行盖掉 pick_*
    if (quiet && forcePick) {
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
      applyOrderRows(rows, { quiet: true })
      total.value = countRes.total
      clampToTotal(countRes.total)
      persistOrdersListCache()
      if (page.value !== pageNow) {
        await loadOrders({ quiet: true, forcePick: true })
        return
      }
      return
    }

    // 定时静默：多数轮次轻量保留旧设备数；每 3 次整包设备汇总
    if (quiet) {
      quietDeviceTick += 1
      const withDevice = quietDeviceTick % 3 === 0
      const keepFrom =
        !withDevice && orders.value.length
          ? new Map(orders.value.map((r) => [r.line_key, r]))
          : undefined
      const [rows, countRes] = await Promise.all([
        fetchOrders({
          ...f,
          page: pageNow,
          page_size: sizeNow,
          include_device_stats: withDevice,
          include_live_kit: false,
        } as any),
        fetchOrderCount(f),
      ])
      applyOrderRows(rows, { quiet: true, keepDeviceFrom: keepFrom })
      total.value = countRes.total
      clampToTotal(countRes.total)
      persistOrdersListCache()
      if (page.value !== pageNow) {
        await loadOrders({ quiet: true })
        return
      }
      return
    }

    // 用户刷新/筛选/翻页：旧屏不卸；首包轻量合并，设备数 keep 旧值，二包后台补
    const keepFrom = orders.value.length
      ? new Map(orders.value.map((r) => [r.line_key, r]))
      : undefined
    const listPromise = fetchOrders({
      ...f,
      page: pageNow,
      page_size: sizeNow,
      include_device_stats: false,
      include_live_kit: false,
    } as any)
    const countPromise = fetchOrderCount(f)
    // 行先上屏，count 后写——少等一点
    const rows = await listPromise
    if (seq !== ordersLoadSeq) return
    applyOrderRows(rows, { quiet: softUi || !!keepFrom, keepDeviceFrom: keepFrom })
    persistOrdersListCache()
    loading.value = false
    listRefreshing.value = false
    // 第二包不阻塞按钮/交互
    void enrichDeviceStatsForPage(f as any, pageNow, sizeNow, seq, enrichSeq)
    try {
      const countRes = await countPromise
      if (seq !== ordersLoadSeq) return
      total.value = countRes.total
      clampToTotal(countRes.total)
      persistOrdersListCache()
    } catch {
      /* count 失败不影响已出表 */
    }
    if (page.value !== pageNow) {
      await loadOrders(opts)
      return
    }
  } catch (e) {
    if (!quiet && seq === ordersLoadSeq) {
      ElMessage.error(e instanceof Error ? e.message : '加载失败')
    }
  } finally {
    if (!quiet && seq === ordersLoadSeq) {
      loading.value = false
      listRefreshing.value = false
    }
  }
}

function onCompletedFilterChange() {
  // 已结案行经常没有加工单号；默认「已下达」会把已结案列表滤成空
  if (filters.completed === 'completed' && filters.workorder_filter === 'has') {
    filters.workorder_filter = 'all'
  }
  page.value = 1
  loadOrders()
}

function onSearch() {
  page.value = 1
  // 手工查询时清掉板码精确锁定，避免残留 purchase_no/model_code/数量 把结果缩死
  filters.purchase_no = ''
  filters.model_code = ''
  filters.batch_pur_qty = ''
  filters.line_key = ''
  // 按单号模糊搜时放宽「进行中」，避免已结案单号搜不到
  if ((filters.keyword || '').trim() && filters.completed === 'incomplete') {
    filters.completed = 'all'
  }
  // 查单/看已结案时放宽加工单，避免无 MO 的结案单永远 0 条
  if (
    (filters.completed === 'completed' || !!(filters.keyword || '').trim()) &&
    filters.workorder_filter === 'has'
  ) {
    filters.workorder_filter = 'all'
  }
  loadOrders()
}

async function onBarcodeLookup() {
  const code = barcodeLookup.value.trim()
  if (!code) {
    ElMessage.warning('请扫入或输入板码')
    return
  }
  if (barcodeLookupBusy.value) return
  barcodeLookupBusy.value = true
  try {
    const hit = await lookupOrderByBarcode(code)
    if (!hit.ok || !(hit.purchase_no || '').trim()) {
      ElMessage.error(hit.message || '未找到该板码对应订单')
      return
    }
    const pn = hit.purchase_no!.trim()
    const mc = String(hit.model_code || '').trim()
    const qty = Number(hit.batch_pur_qty ?? hit.matched_qty ?? 0)
    const lk = String(hit.line_key || '').trim()
    // 权威：打印登记 单号+料号+区间批量（或行键）；同单同料多行不再串出
    filters.keyword = pn
    filters.purchase_no = pn
    filters.model_code = mc
    filters.batch_pur_qty = qty > 0 ? qty : ''
    filters.line_key = lk
    // 扫码查单：放宽筛选，避免日期/客户/未完成/未下达把目标单滤掉
    filters.completed = 'all'
    filters.customer_id = ''
    filters.srm_status = ''
    filters.receive_filter = 'all'
    filters.workorder_filter = 'all'
    filters.device_data = 'all'
    filters.controlled = 'all'
    filters.date_from = ''
    filters.date_to = ''
    const qtyPart = qty > 0 ? ` · 数量 ${Number.isInteger(qty) ? qty : qty}` : ''
    highlightKeyword.value = mc || pn
    soInfoBanner.value = mc
      ? `板码 ${hit.barcode || code} → ${pn} · ${mc}${qtyPart}`
      : `板码 ${hit.barcode || code} → ${pn}${qtyPart}`
    // 板码保留在输入框，方便核对/再次回车
    page.value = 1
    await loadOrders()
    const hasProgress = hit.has_progress !== false && orders.value.length > 0
    if (!hasProgress || orders.value.length === 0) {
      ElMessage.warning(
        hit.message?.includes('尚无此单') || hit.message?.includes('无对应数量行')
          ? hit.message
          : `已识别单号 ${pn}${mc ? ` · ${mc}` : ''}${qtyPart}，但订单进度无匹配行（请先下达对应数量加工单，或筛选「全部/未下达」）`,
      )
    } else {
      ElMessage.success(
        hit.message || (mc ? `已定位 ${pn} · ${mc}${qtyPart}` : `已定位订单 ${pn}${qtyPart}`),
      )
    }
    await nextTick()
    barcodeLookupRef.value?.focus?.()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '查单失败')
  } finally {
    barcodeLookupBusy.value = false
  }
}

function onReset() {
  filters.customer_id = ''
  customerFilterQuery.value = ''
  resetCustomerSelectOptions('')
  filters.keyword = ''
  filters.purchase_no = ''
  filters.model_code = ''
  filters.batch_pur_qty = ''
  filters.line_key = ''
  filters.completed = 'incomplete'
  filters.srm_status = ''
  filters.receive_filter = 'all'
  filters.workorder_filter = 'has'
  filters.device_data = 'all'
  filters.date_field = 'purchase'
  filters.date_from = ''
  filters.date_to = ''
  filters.controlled = 'all'
  barcodeLookup.value = ''
  highlightKeyword.value = ''
  soInfoBanner.value = ''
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

async function openBoards(row: SrmOrder, side: '' | 'T' | 'B' = '') {
  boardsPurchaseNo.value = row.purchase_no
  boardsCustomerId.value = row.customer_id || filters.customer_id || ''
  boardsModelCode.value = (row.product_goods_no || '').trim()
  boardsLineKey.value = String(row.line_key || '').trim()
  const qty = Number(row.batch_pur_qty || 0)
  boardsQty.value = qty > 0 ? qty : null
  boardsKeyword.value = ''
  boardsSideFilter.value = side || ''
  // 默认看 PASS；有待修只提示，不抢默认页
  boardsResultFilter.value = 'PASS'
  boardsOpen.value = true
  await reloadBoards()
  const failN = Number(boardsSummary.value?.fail_count || 0)
  if (failN > 0) {
    ElMessage.warning(`待修 ${failN} 块，可点「待修」处理`)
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
        side: boardsSideFilter.value || undefined,
        modelCode: boardsModelCode.value || undefined,
        line_key: boardsLineKey.value || undefined,
        batch_pur_qty: boardsQty.value ?? undefined,
        includeItems: true,
        limit: DRAWER_LIST_LIMIT,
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
        side: boardsSideFilter.value || undefined,
        modelCode: boardsModelCode.value || undefined,
        line_key: boardsLineKey.value || undefined,
        batch_pur_qty: boardsQty.value ?? undefined,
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
  preOvenResultFilter.value = 'PASS'
  preOvenOpen.value = true
  await reloadPreOvenBoards()
  const failN = Number(preOvenSummary.value?.fail_count || 0)
  if (failN > 0) {
    ElMessage.warning(`不良 ${failN} 块，可点「FAIL」查看`)
  }
}

async function reloadPreOvenBoards(_opts: { includeItems?: boolean } = {}) {
  if (!preOvenPurchaseNo.value) return
  const filter = preOvenResultFilter.value
  preOvenLoading.value = true
  try {
    preOvenSummary.value = await fetchOrderPreOvenAoiBoards(
      preOvenPurchaseNo.value,
      preOvenCustomerId.value,
      preOvenKeyword.value,
      {
        result: filter,
        includeItems: true,
        limit: DRAWER_LIST_LIMIT,
        modelCode: preOvenModelCode.value,
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载插件AOI板码失败')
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
  await reloadPreOvenBoards()
}

async function onClickPreOvenPass() {
  if (!preOvenSummary.value?.pass_count) {
    ElMessage.info('本单暂无 PASS 板码')
    return
  }
  preOvenKeyword.value = ''
  preOvenResultFilter.value = preOvenResultFilter.value === 'PASS' ? '' : 'PASS'
  await reloadPreOvenBoards()
}

async function onClickPreOvenFail() {
  if (!preOvenSummary.value?.fail_count) {
    ElMessage.info('本单暂无不良板码')
    return
  }
  preOvenKeyword.value = ''
  preOvenResultFilter.value = preOvenResultFilter.value === 'FAIL' ? '' : 'FAIL'
  await reloadPreOvenBoards()
}

async function onClearPreOvenSearch() {
  preOvenKeyword.value = ''
  await reloadPreOvenBoards()
}

async function onClearPreOvenDetail() {
  preOvenKeyword.value = ''
  preOvenResultFilter.value = ''
  await reloadPreOvenBoards()
}

async function openPostOvenAoiBoards(row: SrmOrder) {
  postOvenPurchaseNo.value = row.purchase_no
  postOvenCustomerId.value = row.customer_id || filters.customer_id || ''
  postOvenModelCode.value = (row.product_goods_no || '').trim()
  postOvenKeyword.value = ''
  postOvenResultFilter.value = 'PASS'
  postOvenOpen.value = true
  await reloadPostOvenBoards()
  const failN = Number(postOvenSummary.value?.fail_count || 0)
  if (failN > 0) {
    ElMessage.warning(`不良 ${failN} 块，可点「FAIL」查看`)
  }
}

async function reloadPostOvenBoards() {
  if (!postOvenPurchaseNo.value) return
  postOvenLoading.value = true
  try {
    postOvenSummary.value = await fetchOrderPostOvenAoiBoards(
      postOvenPurchaseNo.value,
      postOvenCustomerId.value,
      postOvenKeyword.value,
      {
        result: postOvenResultFilter.value,
        includeItems: true,
        limit: DRAWER_LIST_LIMIT,
        modelCode: postOvenModelCode.value,
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载炉后AOI板码失败')
  } finally {
    postOvenLoading.value = false
  }
}

async function onSearchPostOven() {
  const kw = postOvenKeyword.value.trim()
  if (!kw) {
    ElMessage.warning('请输入要查询的条码')
    return
  }
  postOvenResultFilter.value = ''
  await reloadPostOvenBoards()
}

async function onClickPostOvenPass() {
  if (!postOvenSummary.value?.pass_count) {
    ElMessage.info('本单暂无 PASS 板码')
    return
  }
  postOvenKeyword.value = ''
  postOvenResultFilter.value = postOvenResultFilter.value === 'PASS' ? '' : 'PASS'
  await reloadPostOvenBoards()
}

async function onClickPostOvenFail() {
  if (!postOvenSummary.value?.fail_count) {
    ElMessage.info('本单暂无不良板码')
    return
  }
  postOvenKeyword.value = ''
  postOvenResultFilter.value = postOvenResultFilter.value === 'FAIL' ? '' : 'FAIL'
  await reloadPostOvenBoards()
}

async function onClearPostOvenSearch() {
  postOvenKeyword.value = ''
  await reloadPostOvenBoards()
}

async function onClearPostOvenDetail() {
  postOvenKeyword.value = ''
  postOvenResultFilter.value = ''
  await reloadPostOvenBoards()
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
    a.download = `插件AOI-FAIL_${preOvenPurchaseNo.value}.csv`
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
  ictResultFilter.value = 'PASS'
  ictOpen.value = true
  await reloadIctBoards()
  const failN = Number(ictSummary.value?.fail_count || 0)
  if (failN > 0) {
    ElMessage.warning(`不良 ${failN} 块，可点「FAIL」查看`)
  }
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
        limit: DRAWER_LIST_LIMIT,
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
  ateKind.value = 'ate'
  atePurchaseNo.value = row.purchase_no
  ateCustomerId.value = row.customer_id || filters.customer_id || ''
  ateKeyword.value = ''
  // 默认看全部，与进度列合计一致；需要再点 PASS/FAIL 筛选
  ateResultFilter.value = ''
  ateOpen.value = true
  await reloadAteBoards({ includeItems: true })
  const failN = Number(ateSummary.value?.fail_count || 0)
  if (failN > 0) {
    ElMessage.warning(`FAIL ${failN} 块，可点「FAIL」查看`)
  }
}

async function openAssyFctBoards(row: SrmOrder) {
  ateKind.value = 'assy_fct'
  atePurchaseNo.value = row.purchase_no
  ateCustomerId.value = row.customer_id || filters.customer_id || ''
  ateKeyword.value = ''
  ateResultFilter.value = ''
  ateOpen.value = true
  await reloadAteBoards({ includeItems: true })
  const failN = Number(ateSummary.value?.fail_count || 0)
  if (failN > 0) {
    ElMessage.warning(`FAIL ${failN} 块，可点「FAIL」查看`)
  }
}

async function openAssyAgingBoards(row: SrmOrder) {
  ateKind.value = 'assy_aging'
  atePurchaseNo.value = row.purchase_no
  ateCustomerId.value = row.customer_id || filters.customer_id || ''
  ateKeyword.value = ''
  ateResultFilter.value = ''
  ateOpen.value = true
  await reloadAteBoards({ includeItems: true })
  const failN = Number(ateSummary.value?.fail_count || 0)
  if (failN > 0) {
    ElMessage.warning(`FAIL ${failN} 块，可点「FAIL」查看`)
  }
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
        limit: DRAWER_LIST_LIMIT,
        kind: ateKind.value,
      },
    )
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载测试数据失败')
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

function triggerAteDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

async function onExportAteReportOne(row: { id?: number | null } | null) {
  const id = Number(row?.id || 0)
  if (!id) {
    ElMessage.warning('没有可导出的报告')
    return
  }
  ateRowExportingId.value = id
  ateReportExporting.value = true
  try {
    const { blob, filename } = await exportAteReportExcel(id)
    triggerAteDownload(blob, filename)
    ElMessage.success('已导出本份报告')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    ateRowExportingId.value = null
    ateReportExporting.value = false
  }
}

async function onExportAteReportsBatch() {
  if (!atePurchaseNo.value) return
  if (!(ateSummary.value?.items || []).length) {
    ElMessage.info('当前列表没有可导出的 ATE 报告')
    return
  }
  ateExporting.value = true
  try {
    const { blob, filename } = await exportOrderAteReportsZip(atePurchaseNo.value, {
      keyword: ateKeyword.value,
      result: ateResultFilter.value,
      limit: 5000,
    })
    triggerAteDownload(blob, filename)
    ElMessage.success('已整批导出（一码一份，zip）')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    ateExporting.value = false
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

function onPageChange(p: number) {
  if (!applyCurrentPage(p)) return
  loadOrders()
}

function onPageSizeChange(size: number) {
  if (!applyPageSize(size)) return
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
        limit: DRAWER_LIST_LIMIT,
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
    ElMessage.error(e instanceof Error ? e.message : '加载包装明细失败')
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
      ['条码', '箱号', '状态', '操作人', '包装时间', '出库时间'],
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
    ElMessage.success(inboundStatusFilter.value === 'shipped' ? '已导出出货明细' : '已导出包装明细')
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
  goStationScan(row, 'plugin')
}

function stationRowModel(row: SrmOrder): string {
  return String(
    (row as { model_code?: string }).model_code || row.product_goods_no || '',
  ).trim()
}

/** 进度列卡滞：走 goStationScan，强制带本行 line_key/qty，禁止裸 stuck_path 丢行 */
function goStuckScan(row: SrmOrder) {
  let st = String(row.stuck_station || '').trim()
  if (!st && row.stuck_path) {
    const m = String(row.stuck_path).match(/[?&]station=([^&]+)/i)
    if (m) st = decodeURIComponent(m[1])
  }
  if (!st) {
    if (row.stuck_path) void router.push(row.stuck_path)
    return
  }
  goStationScan(row, st)
}

function goStationScan(row: SrmOrder, station?: string) {
  const params = new URLSearchParams()
  let st = String(station || row.stuck_station || '').trim()
  if (!st && row.stuck_path) {
    const m = String(row.stuck_path).match(/[?&]station=([^&]+)/i)
    if (m) st = decodeURIComponent(m[1])
  }
  if (!st) st = 'plugin'
  // 成型不进扫码台
  if (/^(prep|w01)$/i.test(st)) {
    ElMessage.info('成型请在订单行人工确认')
    return
  }
  params.set('station', st)
  const sid = Number(row.so_id || soIdFromRow(row) || soIdFromStuck(row.stuck_path || '') || 0)
  if (sid > 0) params.set('so_id', String(sid))
  const pn = String(row.purchase_no || '').trim()
  if (pn) {
    params.set('q', pn)
    params.set('purchase_no', pn)
  }
  if (sid <= 0 && !pn) {
    ElMessage.warning('该行缺少销售单号，无法进入扫码')
    return
  }
  const model = stationRowModel(row)
  if (model) params.set('model', model)
  const lk = String(row.line_key || '').trim()
  if (lk) params.set('line_key', lk)
  const qty = Number(row.batch_pur_qty || 0)
  if (qty > 0) {
    params.set('qty', String(qty))
    params.set('batch_pur_qty', String(qty))
  }
  try {
    sessionStorage.setItem(
      'ems.stationEntry.v1',
      JSON.stringify({
        station: st,
        q: pn || undefined,
        purchase_no: pn || undefined,
        so_id: sid > 0 ? String(sid) : undefined,
        model: model || undefined,
        line_key: lk || undefined,
        qty: qty > 0 ? qty : undefined,
        at: Date.now(),
      }),
    )
  } catch {
    /* ignore */
  }
  void router.push(`/production/stations?${params.toString()}`)
}

/** AOI-T / AOI-B：与插件同一套工序扫码台；机台数按面合并，人工补差不重复计 */
function goAoiFaceScan(row: SrmOrder, face: 'T' | 'B') {
  const params = new URLSearchParams()
  const st = face === 'B' ? 'smt_b' : 'smt_t'
  params.set('station', st)
  const sid = Number(row.so_id || soIdFromRow(row) || soIdFromStuck(row.stuck_path || '') || 0)
  if (sid > 0) params.set('so_id', String(sid))
  const pn = String(row.purchase_no || '').trim()
  if (pn) {
    params.set('q', pn)
    params.set('purchase_no', pn)
  }
  if (sid <= 0 && !pn) {
    ElMessage.warning('该行缺少销售单号，无法进入扫码')
    return
  }
  const model = stationRowModel(row)
  if (model) params.set('model', model)
  const lk = String(row.line_key || '').trim()
  if (lk) params.set('line_key', lk)
  const qty = Number(row.batch_pur_qty || 0)
  if (qty > 0) {
    params.set('qty', String(qty))
    params.set('batch_pur_qty', String(qty))
  }
  try {
    sessionStorage.setItem(
      'ems.stationEntry.v1',
      JSON.stringify({
        station: st,
        q: pn || undefined,
        purchase_no: pn || undefined,
        so_id: sid > 0 ? String(sid) : undefined,
        model: model || undefined,
        line_key: lk || undefined,
        qty: qty > 0 ? qty : undefined,
        at: Date.now(),
      }),
    )
  } catch {
    /* ignore */
  }
  void router.push(`/production/stations?${params.toString()}`)
}

/** 后焊：与插件同一套工序过站扫码台；机台炉后 AOI 仍会自动写入后焊数 */
function goPostSolderScan(row: SrmOrder) {
  goStationScan(row, 'post_solder')
}

/** 涂覆上板：工序扫码台（不改闸门，仅展示入口） */
function goCoatingLoadScan(row: SrmOrder) {
  goStationScan(row, 'coating_load')
}

/** 涂覆QC：与后焊同一套工序过站扫码台 */
function goCoatingScan(row: SrmOrder) {
  goStationScan(row, 'coating')
}

/** QA：与后焊同一套工序过站扫码台 */
function goQaScan(row: SrmOrder) {
  goStationScan(row, 'qa')
}

/** PCBA包装模块（出货·装箱），对应订单进度「包装」 */
function goPackingModuleScan(row: SrmOrder) {
  const query: Record<string, string> = {}
  const lk = String(row.line_key || '').trim()
  const pn = String(row.purchase_no || '').trim()
  if (lk) query.line_key = lk
  if (pn) query.q = pn
  void router.push({ path: '/shipping/packing-scan', query })
}

/** 整机包装：出货·整机包装模块（成品装箱）；不再默认进工序过站 */
function goAssyPackScan(row: SrmOrder) {
  const query: Record<string, string> = {}
  const lk = String(row.line_key || '').trim()
  const pn = String(row.purchase_no || '').trim()
  if (lk) query.line_key = lk
  if (pn) query.q = pn
  void router.push({ path: '/shipping/finished-packing', query })
}

/** 组装：与后焊同一套工序过站扫码台 */
function goAssyScan(row: SrmOrder) {
  goStationScan(row, 'assy')
}

/** 组装ATE人工过站：列旁「扫」 */
function goAssyFctScan(row: SrmOrder) {
  goStationScan(row, 'assy_fct')
}

/** 组装老化人工过站：列旁「扫」 */
function goAssyAgingScan(row: SrmOrder) {
  goStationScan(row, 'assy_aging')
}

/** ATE 人工过站：仅订单进度「扫」入口 */
function goAteManualScan(row: SrmOrder) {
  goStationScan(row, 'ate')
}

async function openProcessList(row: SrmOrder, station: ProcessStation) {
  processListPurchaseNo.value = row.purchase_no
  processListStation.value = station
  processListModel.value = stationRowModel(row)
  processListLineKey.value = String(row.line_key || '').trim()
  const qty = Number(row.batch_pur_qty || 0)
  processListQty.value = qty > 0 ? qty : null
  processListKeyword.value = ''
  processListOpen.value = true
  await reloadProcessList()
}

async function openStationProgress(
  row: SrmOrder,
  station: ProcessStation,
  fallback: (r: SrmOrder) => void | Promise<void>,
) {
  // 列表数字按打印区间拆行（含 ATE 工序扫码）；点数字先看本行扫码，无记录再回退机台抽屉
  await openProcessList(row, station)
  const scanTotal = Number(processListTotal.value || 0)
  if (scanTotal > 0) return
  if (station === 'ate' || station === 'assy_fct' || station === 'assy_aging') {
    processListOpen.value = false
    await fallback(row)
  }
}

async function reloadProcessList() {
  if (!processListPurchaseNo.value) return
  processListLoading.value = true
  try {
    const data = await fetchProcessScans(processListPurchaseNo.value, {
      station: processListStation.value || '',
      keyword: processListKeyword.value,
      model_code: processListModel.value || undefined,
      line_key: processListLineKey.value || undefined,
      batch_pur_qty: processListQty.value ?? undefined,
      limit: DRAWER_LIST_LIMIT,
    })
    // 与列表一致：按板码去重展示「已扫」
    processListTotal.value = data.total_distinct ?? data.total ?? 0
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
  () => [route.path, route.query.so_id, route.query.highlight, route.query.q, route.query.keyword] as const,
  ([path]) => {
    if (path !== '/orders') return
    void applyRouteDeepLink()
  },
)

useEmsDataSync((detail) => {
  // 只接受用户点的标签刷新，不做后台自动刷
  const force = !!detail.force || detail.source === 'tab-refresh'
  if (!force) return
  void loadOrders()
})

onMounted(() => {
  // App 体感：进页先灌本机旧表，再并行拉接口换新（不挡扫码）
  hydrateOrdersListCache()
  void loadCustomers()
  void loadStatusOptions()
  void applyRouteDeepLink().catch(() => loadOrders())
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
  margin-bottom: 0;
  flex-shrink: 0;
}
.orders-table {
  flex: 1;
  min-height: 0;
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
.aoi-dual-cell {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: flex-end;
  width: 100%;
  min-height: 22px;
}
.aoi-dual-cell .aoi-scan-btn {
  position: absolute;
  right: 0;
  top: 50%;
  transform: translateY(-50%);
  padding: 0 4px;
  font-size: 12px;
  line-height: 1.2;
  opacity: 0;
  pointer-events: none;
  background: rgba(255, 255, 255, 0.94);
  border-radius: 2px;
  transition: opacity 0.12s ease;
}
.aoi-dual-cell:hover .aoi-scan-btn,
.aoi-dual-cell:focus-within .aoi-scan-btn {
  opacity: 1;
  pointer-events: auto;
}
/* ATE 与 SMT-AOI 对齐：旁路「扫」同样悬停/聚焦才显示 */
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
.orders-page-title {
  font-size: 14px;
  font-weight: 600;
  color: #1e293b;
}
.orders-page-hint {
  margin: 0 0 8px;
  color: var(--erp-text-muted);
  font-size: 12px;
  line-height: 1.5;
}
.orders-list-filters {
  flex: 1 0 100%;
  min-width: 0;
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
.model-flow-route {
  display: inline-block;
  max-width: 100%;
  font-size: 12px;
  line-height: 1.35;
  color: var(--erp-text, #334155);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.stuck-cell {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  gap: 0;
  line-height: 1.25;
}
.prep-status-tag {
  cursor: pointer;
  user-select: none;
}
.prep-confirm-body p {
  margin: 0 0 10px;
  font-size: 14px;
  line-height: 1.5;
}
.prep-confirm-label {
  display: inline-block;
  width: 56px;
  color: var(--erp-text-muted, #94a3b8);
}
.prep-confirm-meta {
  font-size: 12px;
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
:deep(.row-hub-inbox) td:first-child {
  box-shadow: inset 3px 0 0 #f59e0b;
}
:deep(.row-due-overdue) {
  background-color: #fef2f2 !important;
}
:deep(.row-due-soon) {
  background-color: #fffbeb !important;
}
.progress-summary {
  margin: 0 0 12px;
  padding: 10px 12px;
  border: 1px solid var(--erp-border, #e2e8f0);
  border-radius: 8px;
  background: linear-gradient(180deg, #f8fafc 0%, #fff 48%);
}
.progress-summary-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.progress-summary-title {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
  font-size: 13px;
}
.progress-summary-title .muted,
.progress-summary .muted {
  color: var(--erp-text-muted, #94a3b8);
  font-size: 12px;
}
.progress-summary-actions {
  display: flex;
  gap: 4px;
  align-items: center;
}
.progress-summary-body {
  margin-top: 10px;
  min-height: 48px;
}
.progress-summary-stations {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
}
.progress-summary-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid #dbe3ef;
  background: #fff;
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
  color: #334155;
  cursor: default;
}
.progress-summary-chip.is-zero {
  opacity: 0.45;
}
.progress-summary-chip .chip-qty {
  font-weight: 600;
  color: #0f766e;
}
.selectable-cell-text {
  user-select: text;
  -webkit-user-select: text;
}
.progress-summary-table :deep(.el-table__body .cell),
.orders-table :deep(.el-table__body .cell) {
  user-select: text;
  -webkit-user-select: text;
}
.progress-summary-table :deep(.selectable-doc-link),
.orders-table :deep(.selectable-doc-link) {
  user-select: text !important;
  -webkit-user-select: text !important;
}
.progress-summary-table {
  width: 100%;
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
.barcode-lookup-item {
  margin-left: 4px;
}
.barcode-lookup-input {
  width: 380px;
}
@media (max-width: 1400px) {
  .barcode-lookup-input {
    width: 300px;
  }
}
</style>
