<template>
  <KgwListPage
    :loading="loading"
    :total="total"
    :show-search="false"
    show-add
    :add-label="`新增${pageCategoryLabel}`"
    @add="openEdit()"
    @refresh="load"
  >
    <template #filters>
      <el-input v-model="q" clearable size="small" placeholder="单号/客户编码/客户名/料号/PO" style="width: 260px" @keyup.enter="load" />
      <el-select v-model="status" clearable size="small" placeholder="状态" style="width: 120px" @change="onSearch">
        <el-option v-for="s in statusOpts" :key="s" :label="statusLabel(s)" :value="s" />
      </el-select>
      <el-select v-model="dateField" size="small" style="width: 86px" @change="onSearch">
        <el-option label="交期" value="delivery" />
        <el-option label="单据" value="doc" />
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
      <el-button size="small" type="primary" plain @click="onSearch">查询</el-button>
    </template>
    <template #extra-actions>
      <el-button size="small" type="success" plain :loading="exporting" :disabled="!selectedRows.length" @click="onExportXlsx">
        导出勾选 XLSX{{ selectedRows.length ? `（${selectedRows.length}）` : '' }}
      </el-button>
    </template>
    <template #pager>
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[20, 50, 100, 200]"
        layout="total, sizes, prev, pager, next, jumper"
        small
        background
        @current-change="load"
        @size-change="onPageSizeChange"
      />
    </template>

        <el-table
          :key="listKey"
          v-loading="loading"
          :data="flatRows"
          border
          stripe
          size="small"
          height="100%"
          highlight-current-row
          row-key="_key"
          class="so-list-table"
          :expand-row-keys="expandedRowKeys"
          @expand-change="onExpandChange"
          @selection-change="onSelectionChange"
          @row-dblclick="(row) => openEdit(row.so)"
        >
          <el-table-column type="expand" width="40">
            <template #default="{ row }">
              <div class="so-kit-expand">
                <p class="so-kit-hint">
                  仅显示本机型（{{ row.line.material_code || row.line.material_name || '—' }}）明细与资料齐套；点标签可查看该项。整单操作见下方按钮或点订单号。
                </p>
                <div class="so-kit-checks">
                  <button
                    v-for="c in lineDocChecks(row.so, row.line)"
                    :key="c.key"
                    type="button"
                    class="so-kit-chip"
                    :class="c.ok ? 'is-ok' : 'is-miss'"
                    :title="`查看${c.label}明细`"
                    @click="openDocCheck(row.so, c.key, row.line)"
                  >
                    {{ c.label }} · {{ c.ok ? '已齐' : '缺' }}
                  </button>
                </div>
                <el-table
                  :data="expandLineRows(row)"
                  border
                  size="small"
                  class="so-kit-lines"
                  empty-text="暂无本机型明细"
                >
                  <el-table-column prop="material_code" label="料号" min-width="120" show-overflow-tooltip />
                  <el-table-column prop="material_name" label="品名" min-width="140" show-overflow-tooltip />
                  <el-table-column prop="spec" label="规格" min-width="100" show-overflow-tooltip />
                  <el-table-column label="数量" width="80" align="right">
                    <template #default="{ row: ln }">{{ ln.qty ?? 0 }}</template>
                  </el-table-column>
                  <el-table-column label="BOM" min-width="120" show-overflow-tooltip>
                    <template #default="{ row: ln }">
                      <span :class="ln.bom_model_id ? 'so-kit-ok' : 'so-kit-miss'">
                        {{ ln.bom_no || (ln.bom_model_id ? '已绑' : '未绑定') }}
                      </span>
                    </template>
                  </el-table-column>
                  <el-table-column label="交期" width="110" align="center">
                    <template #default="{ row: ln }">{{ ln.due_date || '—' }}</template>
                  </el-table-column>
                </el-table>
                <div class="so-kit-actions">
                  <el-button type="primary" size="small" @click="openEdit(row.so)">修改</el-button>
                  <el-button
                    type="danger"
                    size="small"
                    plain
                    :disabled="!canDelete(row.so)"
                    :loading="acting === `${row.so.id}:delete`"
                    @click="onDelete(row.so)"
                  >
                    删除
                  </el-button>
                  <el-button
                    v-if="row.so.status === 'pending_eng' || row.so.eng_bom_checked || row.so.eng_process_confirmed"
                    type="warning"
                    size="small"
                    @click="openEngConfirm(row.so)"
                  >
                    {{ row.so.status === 'pending_eng' ? '订单核对' : '查看核对' }}
                  </el-button>
                  <el-button size="small" @click="openOrderFlow(row.so)">打开确认抽屉</el-button>
                </div>
              </div>
            </template>
          </el-table-column>
          <el-table-column type="selection" width="42" fixed="left" />
          <el-table-column type="index" label="序号" width="56" :index="(i: number) => i + 1" fixed="left" />
          <el-table-column
            v-for="col in visibleCols"
            :key="col.key"
            :prop="col.prop"
            :label="col.label"
            :width="col.width"
            :min-width="col.minWidth"
            :align="col.align || 'left'"
            show-overflow-tooltip
          >
            <template #header>
              <span
                class="so-col-header"
                :class="{ 'is-dragging': headerDragKey === col.key }"
                draggable="true"
                @dragstart.stop="onHeaderDragStart(col.key, $event)"
                @dragover.prevent
                @drop.stop.prevent="onHeaderDrop(col.key)"
                @dragend="headerDragKey = ''"
                @contextmenu.prevent="openHeaderMenu(col.key, $event)"
              >
                {{ col.label }}
              </span>
            </template>
            <template #default="{ row }">
              <span v-if="col.key === 'so_no'" @click.stop>
                <SelectableDocLink :text="row.so.so_no" @activate="openOrderFlow(row.so)" />
              </span>
              <span v-else-if="col.key === 'bom_no'" class="so-bom-cell" @click.stop>
                <el-button
                  v-if="row.line.bom_model_id"
                  link
                  type="primary"
                  @click="openBomDetail(row)"
                >
                  {{ row.line.bom_no || '查看详情' }}
                </el-button>
                <span v-else class="so-bom-empty">{{ row.line.bom_no || '未绑定' }}</span>
              </span>
              <span
                v-else-if="col.key === 'unit_price'"
                class="so-price-cell"
                :title="priceRevealed[row._key] ? '点击隐藏' : '点击查看成交单价'"
                @click.stop="togglePriceReveal(row._key)"
              >
                <span v-if="priceRevealed[row._key]">{{ colText(row, col.key) }}</span>
                <span v-else class="so-price-masked">••••</span>
              </span>
              <span v-else>{{ colText(row, col.key) }}</span>
            </template>
          </el-table-column>
        </el-table>

    <Teleport to="body">
      <div
        v-if="headerMenu.visible"
        class="so-header-menu"
        :style="{ left: `${headerMenu.x}px`, top: `${headerMenu.y}px` }"
        @click.stop
      >
        <div class="so-header-menu-title">列显示</div>
        <button
          v-if="headerMenu.key"
          type="button"
          class="so-header-menu-action"
          @click="hideCol(headerMenu.key)"
        >
          隐藏「{{ colMeta[headerMenu.key]?.label || headerMenu.key }}」
        </button>
        <div class="so-header-menu-divider" />
        <label v-for="key in colOrder" :key="key" class="so-header-menu-item">
          <el-checkbox v-model="colVisible[key]">{{ colMeta[key]?.label || key }}</el-checkbox>
        </label>
        <div class="so-header-menu-divider" />
        <button type="button" class="so-header-menu-action" @click="resetCols(); closeHeaderMenu()">恢复默认</button>
      </div>
    </Teleport>

    <el-dialog
      v-model="open"
      :title="dialogTitle"
      width="96vw"
      top="4vh"
      destroy-on-close
    >
      <el-tabs v-if="form.id" v-model="detailTab">
        <el-tab-pane label="订单资料" name="info">
          <div v-if="detailIntel?.alerts?.length" class="intel-box">
            <div v-for="a in detailIntel.alerts" :key="a.code" class="intel-line" :class="a.level">
              <strong>{{ a.title }}</strong>
              <span v-if="a.hint"> — {{ a.hint }}</span>
            </div>
            <el-button
              v-if="detailIntel?.top_alert?.action_path"
              type="primary"
              size="small"
              style="margin-top: 8px"
              @click="goIntelPath(detailIntel.top_alert.action_path!, form.id)"
            >
              {{ detailIntel.top_alert.action_label || '去处理' }}
            </el-button>
            <el-button
              v-else
              type="primary"
              size="small"
              style="margin-top: 8px"
              @click="goAgentCenter"
            >
              去智能体中心
            </el-button>
          </div>
          <el-form label-width="100px" size="small">
            <el-row :gutter="12">
              <el-col :span="8">
                <el-form-item label="订单类型">
                  <el-select
                    v-model="form.order_category"
                    style="width: 100%"
                    :disabled="!editable"
                  >
                    <el-option v-for="c in CATEGORY_OPTS" :key="c.value" :label="c.label" :value="c.value" />
                  </el-select>
                  <div class="so-type-hint">修改类型并保存后，订单会进入对应模块</div>
                </el-form-item>
              </el-col>
              <el-col :span="8">
                <el-form-item label="PCBA订单号">
                  <el-input :model-value="form.so_no || '保存后自动生成'" disabled />
                </el-form-item>
              </el-col>
              <el-col :span="8">
                <el-form-item label="客户代码">
                  <el-input
                    v-model="form.customer_code"
                    :disabled="!editable"
                    clearable
                    placeholder="输入代码带出名称"
                    @blur="onCustomerCodeLookup"
                    @keyup.enter="onCustomerCodeLookup"
                  />
                </el-form-item>
              </el-col>
            </el-row>
            <el-row :gutter="12">
              <el-col :span="8">
                <el-form-item label="客户名称" required>
                  <el-input v-model="form.customer_name" :disabled="!editable" placeholder="由客户代码带出，可改" />
                </el-form-item>
              </el-col>
              <el-col :span="8">
                <el-form-item label="业务员" required>
                  <el-input v-model="form.salesperson" placeholder="请填写业务员" :disabled="!editable" maxlength="64" />
                </el-form-item>
              </el-col>
              <el-col :span="8">
                <el-form-item label="交期">
                  <el-date-picker
                    v-model="form.delivery_date"
                    type="date"
                    value-format="YYYY-MM-DD"
                    placeholder="整单交期"
                    style="width: 100%"
                    :disabled="!editable"
                  />
                </el-form-item>
              </el-col>
            </el-row>
            <el-row :gutter="12">
              <el-col :span="8">
                <el-form-item label="计税方式">
                  <el-select v-model="form.tax_method" clearable style="width: 100%" :disabled="!editable">
                    <el-option label="应税内含" value="应税内含" />
                    <el-option label="应税外加" value="应税外加" />
                    <el-option label="免税" value="免税" />
                    <el-option label="不计税" value="不计税" />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col :span="8">
                <el-form-item label="税率%">
                  <el-input-number v-model="form.tax_rate" :min="0" :max="100" controls-position="right" style="width: 100%" :disabled="!editable" />
                  <div style="color: var(--erp-text-muted); font-size: 12px">整单只填一次，保存后每行都用这个交期和税率</div>
                </el-form-item>
              </el-col>
            </el-row>
            <div v-if="showProcessPicker" class="so-source-block">
              <div class="so-source-title">大工序（按型号在明细行勾选）</div>
              <p class="so-source-tip">
                每个型号各自勾选大工序（如 SMT → DIP → ICT测试 → ATE测试 → 三防涂覆 → 组装 → 整机测试）。勾了 SMT
                才出钢网，勾了 DIP 才出波峰治具，勾了测试类才出测试工装。
              </p>
              <div v-if="orderMajorSummary" class="so-major-summary">本单汇总：{{ orderMajorSummary }}</div>
            </div>
            <el-form-item label="强制BOM">
              <el-switch v-model="form.require_bom" :disabled="!editable" />
              <span style="margin-left: 8px; color: var(--erp-text-muted); font-size: 12px">开启后进入「计划中」须行绑 BOM</span>
            </el-form-item>
            <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="2" :disabled="!editable" /></el-form-item>
          </el-form>
          <div style="margin: 8px 0 12px; font-weight: 600">订单行</div>
          <div class="so-lines-wrap">
            <el-table :data="form.lines" border size="small" style="min-width: 1600px">
              <el-table-column label="货品类别" width="130">
                <template #default="{ row }">
                  <el-select
                    v-model="row.goods_category"
                    filterable
                    allow-create
                    clearable
                    default-first-option
                    size="small"
                    placeholder="选择类别"
                    style="width: 100%"
                    :disabled="!editable"
                  >
                    <el-option v-for="o in GOODS_CATEGORY_OPTS" :key="o.value" :label="o.label" :value="o.value" />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column label="货品编号" min-width="110">
                <template #default="{ row }"><el-input v-model="row.material_code" size="small" :disabled="!editable" /></template>
              </el-table-column>
              <el-table-column label="货品名称" min-width="180">
                <template #default="{ row }">
                  <el-input
                    v-model="row.material_name"
                    size="small"
                    :disabled="!editable"
                    placeholder="品名（自动带大工序）"
                    @blur="syncLineMaterialName(row)"
                  />
                </template>
              </el-table-column>
              <el-table-column label="货品规格" min-width="120">
                <template #default="{ row }"><el-input v-model="row.spec" size="small" :disabled="!editable" /></template>
              </el-table-column>
              <el-table-column v-if="showProcessPicker" label="大工序" min-width="360">
                <template #default="{ row }">
                  <el-select
                    :model-value="row.major_processes || []"
                    multiple
                    clearable
                    size="small"
                    placeholder="勾选本型号大工序"
                    style="width: 100%"
                    :disabled="!editable"
                    @change="(v: string[]) => onLineMajorsChange(row, v)"
                  >
                    <el-option
                      v-for="o in majorProcessOptions"
                      :key="o.code"
                      :label="o.label"
                      :value="o.code"
                    />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column label="单位" width="72">
                <template #default="{ row }"><el-input v-model="row.unit" size="small" :disabled="!editable" /></template>
              </el-table-column>
              <el-table-column label="订单数量" width="100">
                <template #default="{ row }">
                  <el-input-number v-model="row.qty" :min="0" size="small" controls-position="right" :disabled="!editable" />
                </template>
              </el-table-column>
              <el-table-column label="已送货数" width="100">
                <template #default="{ row }">
                  <el-input-number v-model="row.shipped_qty" :min="0" size="small" controls-position="right" :disabled="!editable" />
                </template>
              </el-table-column>
              <el-table-column label="未送货数" width="90" align="right">
                <template #default="{ row }">{{ unshippedOf(row) }}</template>
              </el-table-column>
              <el-table-column label="已送货累计数" width="110">
                <template #default="{ row }">
                  <el-input-number v-model="row.shipped_total" :min="0" size="small" controls-position="right" :disabled="!editable" />
                </template>
              </el-table-column>
              <el-table-column label="退货数" width="100">
                <template #default="{ row }">
                  <el-input-number v-model="row.return_qty" :min="0" size="small" controls-position="right" :disabled="!editable" />
                </template>
              </el-table-column>
              <el-table-column label="成交单价" width="110">
                <template #default="{ row, $index }">
                  <el-input-number
                    v-if="editable"
                    v-model="row.unit_price"
                    :min="0"
                    size="small"
                    controls-position="right"
                  />
                  <span
                    v-else
                    class="so-price-cell"
                    :title="priceRevealed[`d-${form.id}-${row.id || $index}`] ? '点击隐藏' : '点击查看成交单价'"
                    @click="togglePriceReveal(`d-${form.id}-${row.id || $index}`)"
                  >
                    <span v-if="priceRevealed[`d-${form.id}-${row.id || $index}`]">{{ row.unit_price ?? 0 }}</span>
                    <span v-else class="so-price-masked">••••</span>
                  </span>
                </template>
              </el-table-column>
              <el-table-column label="工程费" width="100">
                <template #default="{ row }">
                  <el-input-number v-model="row.engineering_fee" :min="0" size="small" controls-position="right" :disabled="!editable" />
                </template>
              </el-table-column>
              <el-table-column label="BOM编号" width="220">
                <template #default="{ row }">
                  <el-select
                    :model-value="row.bom_model_id ?? undefined"
                    filterable
                    remote
                    reserve-keyword
                    clearable
                    size="small"
                    placeholder="输入BOM编号/成品编码搜索"
                    style="width: 100%"
                    :loading="bomSearching"
                    :disabled="form.status === 'void' || form.status === 'closed' || form.status === 'done'"
                    :remote-method="onBomRemoteSearch"
                    @visible-change="onBomDropdown"
                    @change="(v: number | undefined) => onLineBomChange(row, v)"
                  >
                    <el-option
                      v-for="b in bomOptionsFor(row)"
                      :key="b.id"
                      :label="bomOptionLabel(b)"
                      :value="b.id"
                    />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column v-if="editable" label="" width="56" fixed="right">
                <template #default="{ $index }">
                  <el-button link type="danger" @click="form.lines.splice($index, 1)">删</el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
          <el-button v-if="editable" style="margin-top: 8px" @click="form.lines.push(emptyLine())">加一行</el-button>
          <div class="so-source-block" style="margin-top: 14px">
            <div class="so-source-title">来源确认（按大工序必填）</div>
            <p v-if="!editable && form.id" class="so-source-tip">
              已确认不可直接改。客供改自购等：先反审 → 改来源 → 保存 → 再请工程核对。若已有计划/加工单，须先作废或反审下游。
            </p>
            <el-form label-width="100px" size="small">
              <el-row :gutter="12">
                <el-col :span="6">
                  <el-form-item label="物料" required>
                    <el-select v-model="form.material_source" placeholder="请选择" style="width: 100%" :disabled="!editable">
                      <el-option v-for="o in SO_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col v-if="needStencilSource" :span="6">
                  <el-form-item label="钢网" required>
                    <el-select v-model="form.stencil_source" placeholder="请选择" style="width: 100%" :disabled="!editable">
                      <el-option v-for="o in SO_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col v-if="needWaveSource" :span="6">
                  <el-form-item label="波峰治具" required>
                    <el-select v-model="form.wave_fixture_source" placeholder="请选择" style="width: 100%" :disabled="!editable">
                      <el-option v-for="o in SO_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col v-if="needTestSource" :span="6">
                  <el-form-item label="测试工装" required>
                    <el-select v-model="form.test_fixture_source" placeholder="请选择" style="width: 100%" :disabled="!editable">
                      <el-option v-for="o in SO_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
                    </el-select>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
          </div>
        </el-tab-pane>
      </el-tabs>
      <template v-else>
        <el-form label-width="100px" size="small">
          <el-row :gutter="12">
            <el-col :span="8">
              <el-form-item label="订单类型">
                <el-input :model-value="pageCategoryLabel" disabled />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="PCBA订单号" required>
                <el-input v-model="form.so_no" clearable placeholder="请输入PCBA订单号" maxlength="64" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="客户代码">
                <el-input
                  v-model="form.customer_code"
                  clearable
                  placeholder="输入代码带出名称"
                  @blur="onCustomerCodeLookup"
                  @keyup.enter="onCustomerCodeLookup"
                />
              </el-form-item>
            </el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="8">
              <el-form-item label="客户名称" required>
                <el-input v-model="form.customer_name" placeholder="由客户代码带出，可改" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="业务员" required>
                <el-input v-model="form.salesperson" placeholder="请填写业务员" maxlength="64" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="交期">
                <el-date-picker
                  v-model="form.delivery_date"
                  type="date"
                  value-format="YYYY-MM-DD"
                  placeholder="选择交期"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="8">
              <el-form-item label="计税方式">
                <el-select v-model="form.tax_method" clearable style="width: 100%">
                  <el-option label="应税内含" value="应税内含" />
                  <el-option label="应税外加" value="应税外加" />
                  <el-option label="免税" value="免税" />
                  <el-option label="不计税" value="不计税" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="税率%">
                <el-input-number v-model="form.tax_rate" :min="0" :max="100" controls-position="right" style="width: 100%" />
                <div style="color: var(--erp-text-muted); font-size: 12px">整单只填一次，保存后每行都用这个交期和税率</div>
              </el-form-item>
            </el-col>
          </el-row>
          <div v-if="showProcessPicker" class="so-source-block">
            <div class="so-source-title">大工序（按型号在明细行勾选）</div>
            <p class="so-source-tip">
              每个型号各自勾选大工序（如 SMT → DIP → ICT测试 → ATE测试 → 三防涂覆 → 组装 → 整机测试）。勾了 SMT
              才出钢网，勾了 DIP 才出波峰治具，勾了测试类才出测试工装。
            </p>
            <div v-if="orderMajorSummary" class="so-major-summary">本单汇总：{{ orderMajorSummary }}</div>
          </div>
          <el-form-item label="强制BOM">
            <el-switch v-model="form.require_bom" />
            <span style="margin-left: 8px; color: var(--erp-text-muted); font-size: 12px">开启后进入「计划中」须行绑 BOM</span>
          </el-form-item>
          <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="2" /></el-form-item>
        </el-form>
        <div style="margin: 8px 0 12px; font-weight: 600">订单行</div>
        <div class="so-lines-wrap">
          <el-table :data="form.lines" border size="small" style="min-width: 1600px">
            <el-table-column label="货品类别" width="130">
              <template #default="{ row }">
                <el-select
                  v-model="row.goods_category"
                  filterable
                  allow-create
                  clearable
                  default-first-option
                  size="small"
                  placeholder="选择类别"
                  style="width: 100%"
                >
                  <el-option v-for="o in GOODS_CATEGORY_OPTS" :key="o.value" :label="o.label" :value="o.value" />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column label="货品编号" min-width="110">
              <template #default="{ row }"><el-input v-model="row.material_code" size="small" /></template>
            </el-table-column>
            <el-table-column label="货品名称" min-width="180">
              <template #default="{ row }">
                <el-input
                  v-model="row.material_name"
                  size="small"
                  placeholder="品名（自动带大工序）"
                  @blur="syncLineMaterialName(row)"
                />
              </template>
            </el-table-column>
            <el-table-column label="货品规格" min-width="120">
              <template #default="{ row }"><el-input v-model="row.spec" size="small" /></template>
            </el-table-column>
            <el-table-column v-if="showProcessPicker" label="大工序" min-width="360">
              <template #default="{ row }">
                <el-select
                  :model-value="row.major_processes || []"
                  multiple
                  clearable
                  size="small"
                  placeholder="勾选本型号大工序"
                  style="width: 100%"
                  @change="(v: string[]) => onLineMajorsChange(row, v)"
                >
                  <el-option
                    v-for="o in majorProcessOptions"
                    :key="o.code"
                    :label="o.label"
                    :value="o.code"
                  />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column label="单位" width="72">
              <template #default="{ row }"><el-input v-model="row.unit" size="small" /></template>
            </el-table-column>
            <el-table-column label="订单数量" width="100">
              <template #default="{ row }">
                <el-input-number v-model="row.qty" :min="0" size="small" controls-position="right" />
              </template>
            </el-table-column>
            <el-table-column label="已送货数" width="100">
              <template #default="{ row }">
                <el-input-number v-model="row.shipped_qty" :min="0" size="small" controls-position="right" />
              </template>
            </el-table-column>
            <el-table-column label="未送货数" width="90" align="right">
              <template #default="{ row }">{{ unshippedOf(row) }}</template>
            </el-table-column>
            <el-table-column label="已送货累计数" width="110">
              <template #default="{ row }">
                <el-input-number v-model="row.shipped_total" :min="0" size="small" controls-position="right" />
              </template>
            </el-table-column>
            <el-table-column label="退货数" width="100">
              <template #default="{ row }">
                <el-input-number v-model="row.return_qty" :min="0" size="small" controls-position="right" />
              </template>
            </el-table-column>
            <el-table-column label="成交单价" width="110">
              <template #default="{ row }">
                <el-input-number v-model="row.unit_price" :min="0" size="small" controls-position="right" />
              </template>
            </el-table-column>
            <el-table-column label="工程费" width="100">
              <template #default="{ row }">
                <el-input-number v-model="row.engineering_fee" :min="0" size="small" controls-position="right" />
              </template>
            </el-table-column>
            <el-table-column label="BOM编号" width="220">
              <template #default="{ row }">
                <el-select
                  :model-value="row.bom_model_id ?? undefined"
                  filterable
                  remote
                  reserve-keyword
                  clearable
                  size="small"
                  placeholder="输入BOM编号/成品编码搜索"
                  style="width: 100%"
                  :loading="bomSearching"
                  :remote-method="onBomRemoteSearch"
                  @visible-change="onBomDropdown"
                  @change="(v: number | undefined) => onLineBomChange(row, v)"
                >
                  <el-option
                    v-for="b in bomOptionsFor(row)"
                    :key="b.id"
                    :label="bomOptionLabel(b)"
                    :value="b.id"
                  />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column label="" width="56" fixed="right">
              <template #default="{ $index }">
                <el-button link type="danger" @click="form.lines.splice($index, 1)">删</el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
        <el-button style="margin-top: 8px" @click="form.lines.push(emptyLine())">加一行</el-button>
        <div class="so-source-block" style="margin-top: 14px">
          <div class="so-source-title">来源确认（按大工序必填）</div>
          <el-form label-width="100px" size="small">
            <el-row :gutter="12">
              <el-col :span="6">
                <el-form-item label="物料" required>
                  <el-select v-model="form.material_source" placeholder="请选择" style="width: 100%">
                    <el-option v-for="o in SO_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col v-if="needStencilSource" :span="6">
                <el-form-item label="钢网" required>
                  <el-select v-model="form.stencil_source" placeholder="请选择" style="width: 100%">
                    <el-option v-for="o in SO_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col v-if="needWaveSource" :span="6">
                <el-form-item label="波峰治具" required>
                  <el-select v-model="form.wave_fixture_source" placeholder="请选择" style="width: 100%">
                    <el-option v-for="o in SO_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col v-if="needTestSource" :span="6">
                <el-form-item label="测试工装" required>
                  <el-select v-model="form.test_fixture_source" placeholder="请选择" style="width: 100%">
                    <el-option v-for="o in SO_SOURCE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
                  </el-select>
                </el-form-item>
              </el-col>
            </el-row>
          </el-form>
        </div>
      </template>
      <template #footer>
        <el-button @click="open = false">关闭</el-button>
        <el-button
          v-if="form.id && canDelete({ id: form.id, status: form.status } as SalesOrder)"
          type="danger"
          plain
          :loading="acting === `${form.id}:delete`"
          @click="onDelete({ id: form.id, so_no: form.so_no, status: form.status } as SalesOrder)"
        >
          删除
        </el-button>
        <span v-if="!form.id || form.status === 'draft'" class="so-eng-confirm-hint">
          保存为草稿后，点订单号打开确认抽屉，点「提交财务审核」
        </span>
        <span v-else-if="form.status === 'pending_finance'" class="so-eng-confirm-hint">
          已提交。请回列表点订单号打开确认抽屉，点「财务确认」
        </span>
        <span v-else-if="form.status === 'pending_eng'" class="so-eng-confirm-hint">
          财务已过。请回列表展开本单点「订单核对」，完成 BOM / 生产工艺核对
        </span>
        <el-button
          v-if="form.id && form.status === 'draft'"
          type="success"
          :loading="acting === `${form.id}:submit`"
          @click="onSubmitFinance"
        >
          提交财务审核
        </el-button>
        <el-button
          v-if="form.id && (form.status === 'confirmed' || form.status === 'planning')"
          type="warning"
          :loading="acting === `${form.id}:reverse`"
          @click="onReverseSo"
        >
          反审
        </el-button>
        <el-button v-if="editable" type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="intelOpen" title="订单智能提醒" size="420px">
      <template v-if="drawerIntel">
        <p class="muted">{{ drawerIntel.object_no }} · {{ statusLabel(drawerIntel.status) }}</p>
        <el-empty v-if="!drawerIntel.alerts.length" description="暂无报警" />
        <div v-for="a in drawerIntel.alerts" :key="a.code" class="intel-line" :class="a.level">
          <div><strong>{{ a.title }}</strong></div>
          <div class="muted">{{ a.hint }}</div>
          <el-button
            v-if="a.action_path"
            type="primary"
            size="small"
            style="margin-top: 8px"
            @click="goIntelPath(a.action_path!, form.id); intelOpen = false"
          >
            {{ a.action_label || '去处理' }}
          </el-button>
        </div>
        <div v-if="drawerIntel.summary" class="sum">
          <div>订量 {{ drawerIntel.summary.ordered_qty }}</div>
          <div>已出 {{ drawerIntel.summary.shipped_qty }}</div>
          <div>加工单 {{ drawerIntel.summary.mo_count }}</div>
          <div>领料单 {{ drawerIntel.summary.issue_doc_count }}</div>
          <div>入库量 {{ drawerIntel.summary.fg_qty }}</div>
        </div>
      </template>
    </el-drawer>

    <el-drawer
      v-model="flowOpen"
      :title="`订单确认 · ${flowSoNo || (flowSoId ? '#' + flowSoId : '')}`"
      size="780px"
      destroy-on-close
      append-to-body
    >
      <div class="so-flow-drawer">
        <SoFlowPanel
          v-if="flowSoId > 0"
          :so-id="flowSoId"
          biz-inline
          @updated="onFlowUpdated"
          @need-bom="onFlowNeedBom"
          @need-eng-confirm="onFlowNeedEngConfirm"
        />
        <el-empty v-else description="无法加载确认链" />
        <div class="so-flow-drawer-foot">
          <el-button size="small" :disabled="!(flowSoId > 0)" @click="openEditFromFlow">修改本单</el-button>
          <el-button
            size="small"
            type="warning"
            :disabled="!(flowSoId > 0)"
            @click="openEngConfirmById(flowSoId)"
          >
            订单核对
          </el-button>
        </div>
      </div>
    </el-drawer>

    <SoEngConfirmDialog
      v-model="engConfirmOpen"
      :so-id="engConfirmSoId"
      @confirmed="onEngConfirmed"
    />

    <el-drawer
      v-model="docCheckOpen"
      :title="docCheckTitle"
      size="640px"
      destroy-on-close
      append-to-body
    >
      <div v-loading="docCheckLoading" class="so-doc-check">
        <template v-if="docCheckKey === 'bom_bind'">
          <p class="so-doc-hint">本单各行 BOM 绑定情况。</p>
          <el-table :data="docCheckLines" border size="small" max-height="480" empty-text="暂无行">
            <el-table-column type="index" label="#" width="44" />
            <el-table-column prop="material_code" label="料号" min-width="110" show-overflow-tooltip />
            <el-table-column prop="material_name" label="品名" min-width="120" show-overflow-tooltip />
            <el-table-column label="BOM编号" min-width="120" show-overflow-tooltip>
              <template #default="{ row }">
                <span :class="row.bom_model_id ? 'so-kit-ok' : 'so-kit-miss'">
                  {{ row.bom_no || (row.bom_model_id ? '已绑' : '未绑定') }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="88" align="center">
              <template #default="{ row }">
                <el-button
                  link
                  type="primary"
                  size="small"
                  :disabled="!row.bom_model_id"
                  @click="openBomLinesInCheck(row.bom_model_id)"
                >
                  明细
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </template>

        <template v-else-if="docCheckKey === 'bom_detail'">
          <p class="so-doc-hint">
            工程核对 BOM 明细：
            {{ docCheckEng?.eng_bom_check?.bom_detail || docCheckEng?.eng_bom_checked ? '已核对' : '未核对' }}
            <span v-if="docCheckEng?.eng_bom_checked_by">
              · {{ docCheckEng.eng_bom_checked_by }}
              <template v-if="docCheckEng.eng_bom_checked_at">
                · {{ formatDt(docCheckEng.eng_bom_checked_at) }}
              </template>
            </span>
          </p>
          <el-table :data="docCheckLines" border size="small" max-height="200" empty-text="暂无行" style="margin-bottom: 12px">
            <el-table-column prop="material_code" label="料号" min-width="100" show-overflow-tooltip />
            <el-table-column prop="bom_no" label="BOM" min-width="110" show-overflow-tooltip />
            <el-table-column label="明细行数" width="88" align="center">
              <template #default="{ row }">{{ row.eng_assets?.bom_line_count ?? '—' }}</template>
            </el-table-column>
            <el-table-column label="操作" width="88" align="center">
              <template #default="{ row }">
                <el-button
                  link
                  type="primary"
                  size="small"
                  :disabled="!row.bom_model_id"
                  @click="openBomLinesInCheck(row.bom_model_id)"
                >
                  打开
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <template v-if="docBomDetail">
            <el-descriptions :column="2" border size="small" style="margin-bottom: 10px">
              <el-descriptions-item label="BOM编号">{{ docBomDetail.purchase_no || '—' }}</el-descriptions-item>
              <el-descriptions-item label="成品">{{ docBomDetail.model_code || '—' }}</el-descriptions-item>
              <el-descriptions-item label="名称">{{ docBomDetail.model_name || '—' }}</el-descriptions-item>
              <el-descriptions-item label="行数">{{ docBomDetail.lines?.length || docBomDetail.line_count || 0 }}</el-descriptions-item>
            </el-descriptions>
            <el-table :data="docBomDetail.lines || []" border size="small" max-height="360" empty-text="无 BOM 行">
              <el-table-column prop="seq" label="序号" width="64" />
              <el-table-column prop="material_code" label="料号" min-width="110" show-overflow-tooltip />
              <el-table-column prop="material_name" label="名称" min-width="120" show-overflow-tooltip />
              <el-table-column prop="spec" label="规格" min-width="100" show-overflow-tooltip />
              <el-table-column prop="qty" label="用量" width="72" />
              <el-table-column prop="unit" label="单位" width="56" />
            </el-table>
          </template>
          <el-empty v-else description="点上方「打开」查看 BOM 用料明细" :image-size="48" />
        </template>

        <template v-else-if="docCheckKey === 'placement'">
          <p class="so-doc-hint">
            坐标资料：
            {{ docCheckEng?.eng_bom_check?.placement || docCheckEng?.eng_bom_checked ? '工程已勾核' : '工程未勾核' }}
          </p>
          <el-table :data="docCheckLines" border size="small" max-height="480" empty-text="暂无行">
            <el-table-column prop="material_code" label="料号" min-width="100" show-overflow-tooltip />
            <el-table-column prop="bom_no" label="BOM" min-width="100" show-overflow-tooltip />
            <el-table-column label="状态" width="100" align="center">
              <template #default="{ row }">
                <span :class="assetClass(row.eng_assets?.placement_asset_status)">
                  {{ assetLabel(row.eng_assets?.placement_asset_status, '坐标') }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="点数" width="72" align="center">
              <template #default="{ row }">{{ row.eng_assets?.placement_line_count ?? '—' }}</template>
            </el-table-column>
            <el-table-column label="说明" min-width="140" show-overflow-tooltip>
              <template #default="{ row }">{{ row.eng_assets?.placement_audit_message || '—' }}</template>
            </el-table-column>
            <el-table-column label="操作" width="88" align="center">
              <template #default="{ row }">
                <el-button
                  link
                  type="primary"
                  size="small"
                  :disabled="!row.eng_assets?.placement_file_id"
                  @click="goPlacement(row.eng_assets?.placement_file_id)"
                >
                  查看
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </template>

        <template v-else-if="docCheckKey === 'gerber'">
          <p class="so-doc-hint">
            Gerber 资料：
            {{ docCheckEng?.eng_bom_check?.gerber || docCheckEng?.eng_bom_checked ? '工程已勾核' : '工程未勾核' }}
          </p>
          <el-table :data="docCheckLines" border size="small" max-height="480" empty-text="暂无行">
            <el-table-column prop="material_code" label="料号" min-width="100" show-overflow-tooltip />
            <el-table-column prop="bom_no" label="BOM" min-width="100" show-overflow-tooltip />
            <el-table-column label="状态" width="100" align="center">
              <template #default="{ row }">
                <span :class="assetClass(row.eng_assets?.gerber_asset_status)">
                  {{ assetLabel(row.eng_assets?.gerber_asset_status, 'Gerber') }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="文件数" width="72" align="center">
              <template #default="{ row }">{{ row.eng_assets?.gerber_file_count ?? '—' }}</template>
            </el-table-column>
            <el-table-column label="说明" min-width="140" show-overflow-tooltip>
              <template #default="{ row }">{{ row.eng_assets?.gerber_audit_message || '—' }}</template>
            </el-table-column>
            <el-table-column label="操作" width="88" align="center">
              <template #default="{ row }">
                <el-button
                  link
                  type="primary"
                  size="small"
                  :disabled="!row.eng_assets?.gerber_package_id"
                  @click="goGerber(row.eng_assets?.gerber_package_id)"
                >
                  查看
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </template>

        <template v-else-if="docCheckKey === 'process'">
          <p class="so-doc-hint">
            生产工艺（MRS）：
            {{ docCheckEng?.eng_process_confirmed ? '已核对' : '未核对' }}
            <span v-if="docCheckEng?.so_confirmed_by || docCheckEng?.eng_bom_checked_by">
              · {{ docCheckEng.so_confirmed_by || docCheckEng.eng_bom_checked_by }}
            </span>
            <span v-if="docCheckEng?.so_confirmed_at || docCheckEng?.eng_bom_checked_at">
              · {{ formatDt(docCheckEng.so_confirmed_at || docCheckEng.eng_bom_checked_at) }}
            </span>
          </p>
          <div v-if="docProcessGroups.length" class="so-doc-process">
            <div v-for="g in docProcessGroups" :key="g.type_label" class="so-process-group">
              <div class="so-process-group-title">{{ g.type_label }}</div>
              <div class="so-process-grid">
                <el-tag
                  v-for="o in g.items"
                  :key="o.key"
                  size="small"
                  :type="o.on ? 'success' : 'info'"
                  effect="plain"
                  class="so-doc-proc-tag"
                >
                  {{ o.label }}{{ o.on ? '' : '（未选）' }}
                </el-tag>
              </div>
            </div>
          </div>
          <el-empty v-else description="暂无工序勾选" :image-size="48" />
        </template>

        <template v-else-if="docCheckKey === 'finance'">
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="订单状态">
              {{ statusLabel(docCheckEng?.status || docCheckSo?.status || '') }}
            </el-descriptions-item>
            <el-descriptions-item label="财务审核人">
              {{ docCheckEng?.finance_approved_by || '—' }}
            </el-descriptions-item>
            <el-descriptions-item label="财务审核时间">
              {{ formatDt(docCheckEng?.finance_approved_at) }}
            </el-descriptions-item>
            <el-descriptions-item label="快照">
              {{
                docCheckEng?.has_finance_confirm_snapshot || docCheckEng?.finance_confirm_snapshot
                  ? `已留存${docCheckEng.finance_confirm_snapshot?.saved_by ? ' · ' + docCheckEng.finance_confirm_snapshot.saved_by : ''}${docCheckEng.finance_confirm_snapshot?.saved_at ? ' · ' + formatDt(docCheckEng.finance_confirm_snapshot.saved_at) : ''}`
                  : '无'
              }}
            </el-descriptions-item>
            <el-descriptions-item label="订单金额">
              {{ docCheckEng?.total_amount ?? docCheckSo?.total_amount ?? '—' }}
            </el-descriptions-item>
          </el-descriptions>
        </template>
      </div>
    </el-drawer>
  </KgwListPage>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch, onActivated } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useListRefresh } from '@/composables/useListRefresh'
import KgwListPage from '@/components/kgw/KgwListPage.vue'
import SoFlowPanel from '@/components/sales/SoFlowPanel.vue'
import SoEngConfirmDialog from '@/components/sales/SoEngConfirmDialog.vue'
import SelectableDocLink from '@/components/SelectableDocLink.vue'
import { fetchSoIntel, fetchSoIntelBatch, type ObjectIntel } from '@/api/intelligence'
import {
  fetchEngBomDetail,
  fetchEngPendingOrder,
  type EngBomDetail,
  type EngLineAssets,
  type EngPendingOrder,
} from '@/api/engOrders'
import {
  bindSalesLineBom,
  createSalesOrder,
  deleteSalesOrder,
  exportSalesOrdersBlob,
  fetchProcessOptions,
  fetchSalesOrder,
  fetchSalesOrders,
  fetchMajorProcessOptions,
  reverseSalesOrder,
  setSalesOrderStatus,
  submitSalesOrderFinance,
  updateSalesOrder,
  SO_SOURCE_OPTIONS,
  type MajorProcessOption,
  type ProcessOption,
  type ProcessOptions,
  type SalesOrder,
  type SalesOrderLine,
} from '@/api/sales'
import { apiFetch, ApiError } from '@/api/http'
import { fetchCustomerByCode } from '@/api/master'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()

function defaultSalesperson() {
  return (auth.user?.display_name || auth.user?.username || '').trim()
}

const customerLookupLoading = ref(false)
let lastLookupCode = ''

async function onCustomerCodeLookup() {
  const code = (form.customer_code || '').trim()
  if (!code) return
  if (code === lastLookupCode && (form.customer_name || '').trim()) return
  customerLookupLoading.value = true
  try {
    const cust = await fetchCustomerByCode(code)
    form.customer_code = (cust.code || code).trim()
    form.customer_name = (cust.name || '').trim()
    lastLookupCode = form.customer_code
  } catch (e) {
    lastLookupCode = ''
    const msg =
      e instanceof ApiError
        ? e.message
        : e instanceof Error
          ? e.message
          : `未找到客户代码：${code}`
    ElMessage.warning(msg)
  } finally {
    customerLookupLoading.value = false
  }
}

type BomOption = {
  id: number
  model_code?: string
  model_name?: string
  purchase_no?: string
  version?: string
  is_active?: boolean
  bom_kind?: string
}

const bomOptions = ref<BomOption[]>([])
const bomSearchKeyword = ref('')
const bomSearching = ref(false)
let bomSearchTimer: ReturnType<typeof setTimeout> | undefined
let bomSearchSeq = 0

function bomKindWanted() {
  return pageCategory.value === 'finished' ? 'assembly' : pageCategory.value === 'board' ? 'board' : ''
}

function lineBomStub(row: SalesOrderLine): BomOption | null {
  if (!row.bom_model_id) return null
  return {
    id: row.bom_model_id,
    purchase_no: row.bom_no || '',
    model_code: row.material_code || '',
    model_name: row.material_name || '',
    bom_kind: bomKindWanted() || 'board',
  }
}

function mergeBomOptions(items: BomOption[]) {
  const byId = new Map<number, BomOption>()
  // 仅合并本次搜索结果，勿把其它行已选 BOM 塞进下拉（否则搜 1665 仍冒出无关项）
  for (const b of items || []) {
    if (!b?.id) continue
    const prev = byId.get(b.id)
    byId.set(b.id, prev ? { ...prev, ...b } : b)
  }
  bomOptions.value = [...byId.values()]
}

function bomMatchesKeyword(b: BomOption, kw: string) {
  const q = (kw || '').trim().toLowerCase()
  if (!q) return true
  const hay = [b.purchase_no, b.model_code, b.model_name, b.version, String(b.id)]
    .map((x) => String(x || '').toLowerCase())
    .join(' ')
  return hay.includes(q)
}

async function searchBoms(keyword: string) {
  const q = (keyword || '').trim()
  bomSearchKeyword.value = q
  const seq = ++bomSearchSeq
  bomSearching.value = true
  try {
    const params = new URLSearchParams({
      active_only: 'true',
      limit: q ? '300' : '80',
    })
    if (q) params.set('q', q)
    const kind = bomKindWanted()
    if (kind) params.set('bom_kind', kind)
    const res = await apiFetch<{ items: BomOption[] }>(`/planning/boms?${params}`)
    if (seq !== bomSearchSeq) return
    const items = (res.items || []).filter((b) => !q || bomMatchesKeyword(b, q))
    mergeBomOptions(items)
  } catch {
    if (seq !== bomSearchSeq) return
    mergeBomOptions([])
  } finally {
    if (seq === bomSearchSeq) bomSearching.value = false
  }
}

function onBomRemoteSearch(keyword: string) {
  if (bomSearchTimer) clearTimeout(bomSearchTimer)
  bomSearchTimer = setTimeout(() => {
    void searchBoms(keyword)
  }, 250)
}

function onBomDropdown(open: boolean) {
  if (open) void searchBoms(bomSearchKeyword.value || '')
}

function bomOptionLabel(b: BomOption) {
  const no = (b.purchase_no || '').trim()
  const code = (b.model_code || '').trim()
  const ver = (b.version || '').trim()
  const name = (b.model_name || '').trim()
  const head = no || code || `#${b.id}`
  const tail = [code && no ? code : '', ver, name].filter(Boolean).join(' · ')
  return tail ? `${head}（${tail}）` : head
}

function bomOptionsFor(row: SalesOrderLine) {
  const want = bomKindWanted()
  const kw = bomSearchKeyword.value
  let pool = bomOptions.value
  if (want) pool = pool.filter((b) => (b.bom_kind || 'board') === want)
  if (kw) pool = pool.filter((b) => bomMatchesKeyword(b, kw))
  // 无搜索词时带上本行已选便于回显；有关键字时不塞其它/本行无关项
  if (!kw && row.bom_model_id && !pool.some((b) => b.id === row.bom_model_id)) {
    const stub = lineBomStub(row)
    if (stub) return [stub, ...pool]
  }
  return pool
}

async function onLineBomChange(row: SalesOrderLine, bomId?: number | null) {
  if (!bomId) {
    row.bom_model_id = null
    row.bom_no = ''
    if (form.id && row.id) {
      try {
        await bindSalesLineBom(form.id, row.id, null)
      } catch (e) {
        ElMessage.error(e instanceof Error ? e.message : '解除 BOM 失败')
      }
    }
    return
  }
  const hit = bomOptions.value.find((b) => b.id === bomId)
  row.bom_model_id = bomId
  row.bom_no = (hit?.purchase_no || hit?.model_code || '').trim()
  if (!row.material_code && hit?.model_code) row.material_code = hit.model_code
  if (!stripMajorNameSuffix(row.material_name || '') && hit?.model_name) {
    row.material_name = hit.model_name || ''
  }
  syncLineMaterialName(row)
  if (form.id && row.id) {
    try {
      await bindSalesLineBom(form.id, row.id, bomId)
      ElMessage.success('BOM 已绑定')
      void load()
    } catch (e) {
      ElMessage.error(e instanceof Error ? e.message : '绑定失败')
    }
  }
}

const route = useRoute()
const router = useRouter()
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || route.query.highlight || 0)
  return n > 0 ? n : 0
})
const intelMap = ref<Record<number, ObjectIntel>>({})
const intelOpen = ref(false)
const drawerIntel = ref<ObjectIntel | null>(null)
const detailIntel = ref<ObjectIntel | null>(null)
const detailTab = ref('info')

const CATEGORY_OPTS = [
  { value: 'board', label: 'PCBA订单' },
  { value: 'finished', label: '成品订单' },
  { value: 'repair', label: '返修订单' },
  { value: 'self_purchase', label: '自购料订单' },
] as const
/** 订单行货品类别（与模块归类关键词对齐；可手输其它） */
const GOODS_CATEGORY_OPTS = [
  { value: 'PCBA', label: 'PCBA（单板）' },
  { value: '成品类', label: '成品类' },
  { value: '返修', label: '返修' },
  { value: '自购料', label: '自购料' },
] as const
const CATEGORY_LABELS: Record<string, string> = {
  board: 'PCBA订单',
  finished: '成品订单',
  repair: '返修订单',
  self_purchase: '自购料订单',
}
const CATEGORY_PATHS: Record<string, string> = {
  board: '/sales/orders/board',
  finished: '/sales/orders/finished',
  repair: '/sales/orders/repair',
  self_purchase: '/sales/orders/self-purchase',
}
const DEFAULT_GOODS_CATEGORY: Record<string, string> = {
  board: 'PCBA',
  finished: '成品类',
  repair: '返修',
  self_purchase: '自购料',
}
const pageCategory = computed(() => {
  const c = String(route.meta.orderCategory || '').trim()
  return c === 'board' || c === 'finished' || c === 'repair' || c === 'self_purchase' ? c : 'board'
})
const pageCategoryLabel = computed(() => CATEGORY_LABELS[pageCategory.value] || 'PCBA订单')

function defaultGoodsCategory() {
  return DEFAULT_GOODS_CATEGORY[pageCategory.value] || 'PCBA'
}

function pathForCategory(cat: string) {
  return CATEGORY_PATHS[cat] || CATEGORY_PATHS.board
}

type FlatSoRow = {
  _key: string
  so: SalesOrder
  line: SalesOrderLine
}

type SoColDef = {
  key: string
  label: string
  prop?: string
  width?: number
  minWidth?: number
  align?: 'left' | 'center' | 'right'
}

const COL_STORAGE_KEY = 'ems.sales.order.list.columns.v2'
const SO_COL_DEFS: SoColDef[] = [
  { key: 'so_no', label: 'PCBA订单号', prop: 'so.so_no', width: 150 },
  { key: 'customer_name', label: '客户名称', prop: 'so.customer_name', minWidth: 130 },
  { key: 'customer_code', label: '客户代码', prop: 'so.customer_code', width: 100 },
  { key: 'salesperson', label: '业务员', prop: 'so.salesperson', width: 90 },
  { key: 'delivery_date', label: '交期', prop: 'so.delivery_date', width: 110 },
  { key: 'tax_method', label: '计税方式', prop: 'so.tax_method', width: 90 },
  { key: 'tax_rate', label: '税率%', width: 72, align: 'right' },
  { key: 'require_bom', label: '强制BOM', width: 72, align: 'center' },
  { key: 'goods_category', label: '货品类别', prop: 'line.goods_category', width: 90 },
  { key: 'material_code', label: '货品编号', prop: 'line.material_code', minWidth: 110 },
  { key: 'material_name', label: '货品名称', prop: 'line.material_name', minWidth: 120 },
  { key: 'spec', label: '货品规格', prop: 'line.spec', minWidth: 120 },
  { key: 'unit', label: '单位', prop: 'line.unit', width: 64 },
  { key: 'qty', label: '订单数量', prop: 'line.qty', width: 90, align: 'right' },
  { key: 'shipped_qty', label: '已送货数', prop: 'line.shipped_qty', width: 90, align: 'right' },
  { key: 'unshipped_qty', label: '未送货数', width: 90, align: 'right' },
  { key: 'shipped_total', label: '已送货累计数', prop: 'line.shipped_total', width: 110, align: 'right' },
  { key: 'return_qty', label: '退货数', prop: 'line.return_qty', width: 90, align: 'right' },
  { key: 'unit_price', label: '成交单价', prop: 'line.unit_price', width: 90, align: 'right' },
  { key: 'engineering_fee', label: '工程费', prop: 'line.engineering_fee', width: 90, align: 'right' },
  { key: 'bom_no', label: 'BOM编号', prop: 'line.bom_no', width: 168 },
  { key: 'remark', label: '备注', prop: 'so.remark', minWidth: 100 },
  { key: 'status', label: '状态', width: 90 },
]
const colMeta = Object.fromEntries(SO_COL_DEFS.map((c) => [c.key, c])) as Record<string, SoColDef>
const defaultColOrder = () => SO_COL_DEFS.map((c) => c.key)
const defaultColVisible = () => Object.fromEntries(SO_COL_DEFS.map((c) => [c.key, true])) as Record<string, boolean>

const colOrder = ref<string[]>(defaultColOrder())
const colVisible = reactive<Record<string, boolean>>(defaultColVisible())
const headerDragKey = ref('')
const headerMenu = reactive({
  visible: false,
  x: 0,
  y: 0,
  key: '',
})

/** 成交单价默认脱敏，点击单元格才显示 */
const priceRevealed = reactive<Record<string, boolean>>({})
function togglePriceReveal(key: string) {
  priceRevealed[key] = !priceRevealed[key]
}

function loadColPrefs() {
  try {
    const raw = localStorage.getItem(COL_STORAGE_KEY)
    if (!raw) return
    const parsed = JSON.parse(raw) as { order?: string[]; visible?: Record<string, boolean> }
    const known = new Set(SO_COL_DEFS.map((c) => c.key))
    if (Array.isArray(parsed.order)) {
      const kept = parsed.order.filter((k) => known.has(k))
      for (const k of defaultColOrder()) {
        if (kept.includes(k)) continue
        const prev = defaultColOrder()[defaultColOrder().indexOf(k) - 1]
        const at = prev ? kept.indexOf(prev) : -1
        if (at >= 0) kept.splice(at + 1, 0, k)
        else kept.push(k)
      }
      colOrder.value = kept
    }
    if (parsed.visible && typeof parsed.visible === 'object') {
      for (const k of known) {
        if (typeof parsed.visible[k] === 'boolean') colVisible[k] = parsed.visible[k]
      }
    }
  } catch {
    /* ignore */
  }
}

function saveColPrefs() {
  localStorage.setItem(
    COL_STORAGE_KEY,
    JSON.stringify({ order: colOrder.value, visible: { ...colVisible } }),
  )
}

const visibleCols = computed(() =>
  colOrder.value.map((k) => colMeta[k]).filter((c): c is SoColDef => !!c && colVisible[c.key] !== false),
)

function onHeaderDragStart(key: string, e: DragEvent) {
  headerDragKey.value = key
  e.dataTransfer?.setData('text/plain', key)
  if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move'
}

function onHeaderDrop(targetKey: string) {
  const fromKey = headerDragKey.value
  headerDragKey.value = ''
  if (!fromKey || fromKey === targetKey) return
  const from = colOrder.value.indexOf(fromKey)
  const to = colOrder.value.indexOf(targetKey)
  if (from < 0 || to < 0) return
  const next = colOrder.value.slice()
  const [item] = next.splice(from, 1)
  next.splice(to, 0, item)
  colOrder.value = next
  saveColPrefs()
}

function closeHeaderMenu() {
  headerMenu.visible = false
  headerMenu.key = ''
}

function openHeaderMenu(key: string, e: MouseEvent) {
  headerMenu.key = key
  headerMenu.x = Math.min(e.clientX, window.innerWidth - 220)
  headerMenu.y = Math.min(e.clientY, window.innerHeight - 320)
  headerMenu.visible = true
}

function hideCol(key: string) {
  const shown = colOrder.value.filter((k) => colVisible[k] !== false)
  if (shown.length <= 1 && shown[0] === key) {
    ElMessage.warning('至少保留一列')
    return
  }
  colVisible[key] = false
  saveColPrefs()
  closeHeaderMenu()
}

function onDocClick() {
  if (headerMenu.visible) closeHeaderMenu()
}

function resetCols() {
  colOrder.value = defaultColOrder()
  const vis = defaultColVisible()
  for (const k of Object.keys(colVisible)) delete colVisible[k]
  Object.assign(colVisible, vis)
  saveColPrefs()
}

function openBomDetail(row: FlatSoRow) {
  const id = Number(row.line.bom_model_id || 0)
  if (!(id > 0)) {
    ElMessage.warning('本行尚未绑定 BOM，无法查看详情')
    return
  }
  void router.push({
    path: `/master/boms/${id}`,
    query: { from: route.path },
  })
}

function colText(row: FlatSoRow, key: string) {
  switch (key) {
    case 'so_no':
      return row.so.so_no || '—'
    case 'customer_name':
      return row.so.customer_name || '—'
    case 'customer_code':
      return row.so.customer_code || '—'
    case 'salesperson':
      return row.so.salesperson || '—'
    case 'delivery_date':
      return row.so.delivery_date || '—'
    case 'tax_method':
      return row.so.tax_method || '—'
    case 'tax_rate': {
      const lineTax = Number(row.line.tax_rate)
      const soTax = Number(row.so.tax_rate)
      if (Number.isFinite(lineTax) && lineTax > 0) return lineTax
      if (Number.isFinite(soTax) && soTax > 0) return soTax
      return 0
    }
    case 'require_bom':
      return row.so.require_bom ? '是' : '否'
    case 'goods_category':
      return row.line.goods_category || '—'
    case 'material_code':
      return row.line.material_code || '—'
    case 'material_name':
      return row.line.material_name || '—'
    case 'spec':
      return row.line.spec || '—'
    case 'unit':
      return row.line.unit || '—'
    case 'qty':
      return row.line.qty ?? 0
    case 'shipped_qty':
      return row.line.shipped_qty ?? 0
    case 'unshipped_qty':
      return unshippedOf(row.line)
    case 'shipped_total':
      return row.line.shipped_total ?? 0
    case 'return_qty':
      return row.line.return_qty ?? 0
    case 'unit_price':
      return row.line.unit_price ?? 0
    case 'engineering_fee':
      return row.line.engineering_fee ?? 0
    case 'bom_no':
      return row.line.bom_no || '—'
    case 'remark':
      return row.so.remark || '—'
    case 'status':
      return statusLabel(row.so.status)
    default:
      return '—'
  }
}

watch(colVisible, () => saveColPrefs(), { deep: true })

const SO_NEXT: Record<string, string[]> = {
  draft: ['void'],
  pending_finance: ['void'],
  pending_eng: ['void'],
  confirmed: ['planning', 'void'],
  planning: ['executing', 'void'],
  executing: ['partial_shipped', 'done', 'closed'],
  partial_shipped: ['done', 'closed'],
  done: ['closed'],
}

const statusOpts = [
  'draft',
  'pending_finance',
  'pending_eng',
  'confirmed',
  'planning',
  'executing',
  'partial_shipped',
  'done',
  'closed',
  'void',
]
const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  pending_finance: '待财务审核',
  pending_eng: '待工程核对',
  confirmed: '已确认',
  planning: '计划中',
  executing: '执行中',
  partial_shipped: '部分出货',
  done: '已完成',
  closed: '已关闭',
  void: '作废',
}
const KIND_LABEL: Record<string, string> = {
  kgw_import: '库管王导入',
  normal: '销售订单',
  sample: '打样转单',
  stock: '备货',
}
const loading = ref(false)
const saving = ref(false)
const acting = ref('')
const exporting = ref(false)
const selectedRows = ref<FlatSoRow[]>([])
const q = ref('')
const status = ref('')
const dateField = ref<'delivery' | 'doc'>('delivery')
const dateFrom = ref('')
const dateTo = ref('')
const dateRange = computed({
  get(): [string, string] | null {
    if (dateFrom.value && dateTo.value) return [dateFrom.value, dateTo.value]
    if (dateFrom.value) return [dateFrom.value, dateFrom.value]
    return null
  },
  set(v: [string, string] | null) {
    if (v && v.length === 2) {
      dateFrom.value = v[0] || ''
      dateTo.value = v[1] || ''
    } else {
      dateFrom.value = ''
      dateTo.value = ''
    }
  },
})
const page = ref(1)
const pageSize = ref(50)
const rows = ref<SalesOrder[]>([])
const total = ref(0)
const { listKey, refreshAfterAction } = useListRefresh({
  scope: 'sales',
  onRemote: (opts) => load(opts),
})

/** 操作成功后：本地立刻改状态/删行，再强制重挂表格并重拉列表 */
async function afterSoAction(opts?: {
  id?: number
  patch?: Partial<SalesOrder>
  remove?: boolean
  closeDialog?: boolean
}) {
  const id = opts?.id
  if (opts?.closeDialog && open.value && (!id || form.id === id)) {
    open.value = false
  }
  if (id && opts?.remove) {
    rows.value = rows.value.filter((r) => r.id !== id)
    total.value = Math.max(0, total.value - 1)
  } else if (id && opts?.patch) {
    rows.value = rows.value.map((r) => (r.id === id ? { ...r, ...opts.patch } : r))
    if (open.value && form.id === id) {
      Object.assign(form, opts.patch)
    }
  }
  selectedRows.value = []
  await refreshAfterAction(load, { soId: id, scope: 'sales' })
}

const flatRows = computed<FlatSoRow[]>(() => {
  const out: FlatSoRow[] = []
  for (const so of rows.value) {
    const lines = so.lines?.length ? so.lines : [emptyLine()]
    lines.forEach((line, i) => {
      out.push({
        // 带行下标，避免 line.id 缺失/重复导致展开只认第一行
        _key: `${so.id}-${i}-${line.id ?? 'n'}`,
        so,
        line,
      })
    })
  }
  return out
})
const expandedRowKeys = ref<string[]>([])
const open = ref(false)
const flowOpen = ref(false)
const flowSoId = ref(0)
const flowSoNo = ref('')
const engConfirmOpen = ref(false)
const engConfirmSoId = ref(0)

function soLinesOf(so: SalesOrder): SalesOrderLine[] {
  return (so.lines || []).filter((ln) => (ln.material_code || ln.material_name || ln.id))
}

/** 展开区只展示当前列表行对应的机型 */
function expandLineRows(row: FlatSoRow): SalesOrderLine[] {
  const ln = row.line
  if (!ln) return []
  if (ln.material_code || ln.material_name || ln.id) return [ln]
  return []
}

function lineAssetOk(ln: SalesOrderLine & { eng_assets?: EngLineAssets }, kind: 'placement' | 'gerber') {
  const a = ln.eng_assets
  if (!a) return false
  const st = kind === 'placement' ? a.placement_asset_status : a.gerber_asset_status
  const s = String(st || '').toLowerCase()
  return s === 'imported' || s === 'ok' || s === 'ready'
}

function lineDocChecks(so: SalesOrder, line: SalesOrderLine): Array<{ key: string; label: string; ok: boolean }> {
  const ln = line as SalesOrderLine & { eng_assets?: EngLineAssets }
  const needBom = so.require_bom !== false
  const bomOk = !needBom || Number(ln.bom_model_id || 0) > 0
  const chk = so.eng_bom_check || {}
  const viewers = (chk.line_viewers || {}) as Record<string, unknown>
  const lineKey = String(ln.id ?? `${ln.material_code || ''}|${ln.bom_model_id || ''}`)
  const lineViewed = Boolean(viewers[lineKey])
  const bomDetail =
    lineViewed || Boolean(chk.bom_detail) || Boolean(so.eng_bom_checked)
  const placement =
    lineAssetOk(ln, 'placement') || Boolean(chk.placement) || Boolean(so.eng_bom_checked)
  const gerber =
    lineAssetOk(ln, 'gerber') || Boolean(chk.gerber) || Boolean(so.eng_bom_checked)
  return [
    { key: 'bom_bind', label: 'BOM绑定', ok: bomOk },
    { key: 'bom_detail', label: 'BOM明细', ok: bomDetail },
    { key: 'placement', label: '坐标', ok: placement },
    { key: 'gerber', label: 'Gerber', ok: gerber },
    { key: 'process', label: '生产工艺', ok: Boolean(so.eng_process_confirmed) },
    {
      key: 'finance',
      label: '财务审核',
      ok:
        Boolean(so.finance_approved_by || so.finance_approved_at) ||
        ['pending_eng', 'confirmed', 'planning', 'executing', 'partial_shipped', 'done', 'closed'].includes(
          so.status,
        ),
    },
  ]
}

function soDocChecks(so: SalesOrder): Array<{ key: string; label: string; ok: boolean }> {
  const lines = soLinesOf(so)
  const needBom = so.require_bom !== false
  const bomOk =
    !needBom ||
    (lines.length > 0 && lines.every((ln) => Number(ln.bom_model_id || 0) > 0))
  const chk = so.eng_bom_check || {}
  const bomDetail = Boolean(chk.bom_detail) || Boolean(so.eng_bom_checked)
  const placement = Boolean(chk.placement) || Boolean(so.eng_bom_checked)
  const gerber = Boolean(chk.gerber) || Boolean(so.eng_bom_checked)
  return [
    { key: 'bom_bind', label: 'BOM绑定', ok: bomOk },
    { key: 'bom_detail', label: 'BOM明细', ok: bomDetail },
    { key: 'placement', label: '坐标', ok: placement },
    { key: 'gerber', label: 'Gerber', ok: gerber },
    { key: 'process', label: '生产工艺', ok: Boolean(so.eng_process_confirmed) },
    { key: 'finance', label: '财务审核', ok: Boolean(so.finance_approved_by || so.finance_approved_at) || ['pending_eng', 'confirmed', 'planning', 'executing', 'partial_shipped', 'done', 'closed'].includes(so.status) },
  ]
}

type DocCheckKey = 'bom_bind' | 'bom_detail' | 'placement' | 'gerber' | 'process' | 'finance'
type DocCheckLine = SalesOrderLine & { eng_assets?: EngLineAssets }

const DOC_CHECK_TITLES: Record<DocCheckKey, string> = {
  bom_bind: 'BOM绑定明细',
  bom_detail: 'BOM明细',
  placement: '坐标资料明细',
  gerber: 'Gerber资料明细',
  process: '生产工艺明细',
  finance: '财务审核明细',
}

const docCheckOpen = ref(false)
const docCheckLoading = ref(false)
const docCheckKey = ref<DocCheckKey>('bom_bind')
const docCheckSo = ref<SalesOrder | null>(null)
const docCheckEng = ref<EngPendingOrder | null>(null)
const docBomDetail = ref<EngBomDetail | null>(null)
/** 从展开行点开时，只看该机型 */
const docCheckFocusLine = ref<SalesOrderLine | null>(null)

const docCheckTitle = computed(() => {
  const no = docCheckSo.value?.so_no || (docCheckSo.value?.id ? `#${docCheckSo.value.id}` : '')
  const code = (docCheckFocusLine.value?.material_code || '').trim()
  const base = DOC_CHECK_TITLES[docCheckKey.value] || '资料明细'
  const head = code ? `${base} · ${code}` : base
  return no ? `${head} · ${no}` : head
})

function matchFocusLine(ln: DocCheckLine, focus: SalesOrderLine | null): boolean {
  if (!focus) return true
  if (focus.id && ln.id && Number(focus.id) === Number(ln.id)) return true
  const a = String(focus.material_code || '').trim()
  const b = String(ln.material_code || '').trim()
  if (a && b && a === b) return true
  return false
}

const docCheckLines = computed((): DocCheckLine[] => {
  const focus = docCheckFocusLine.value
  const fromEng = (docCheckEng.value?.lines || []) as DocCheckLine[]
  const all = fromEng.length
    ? fromEng.filter((ln) => ln.material_code || ln.material_name || ln.id)
    : (soLinesOf(docCheckSo.value || ({ lines: [] } as SalesOrder)) as DocCheckLine[])
  if (!focus) return all
  const hit = all.filter((ln) => matchFocusLine(ln, focus))
  return hit.length ? hit : all
})

const docProcessGroups = computed(() => {
  const eng = docCheckEng.value
  const opts = processStationList(eng?.process_options || processOptions.value)
  const steps = eng?.process_steps || {}
  const groups: { type_label: string; items: Array<ProcessOption & { on: boolean }> }[] = []
  const map = new Map<string, { type_label: string; items: Array<ProcessOption & { on: boolean }> }>()
  for (const o of opts) {
    const lab = o.type_label || (o.route_no ? '过站' : '订单要求')
    let g = map.get(lab)
    if (!g) {
      g = { type_label: lab, items: [] }
      map.set(lab, g)
      groups.push(g)
    }
    g.items.push({ ...o, on: steps[o.key] === true })
  }
  // 只看已选时更清晰；若全未选则仍展示全部方便对照
  const anyOn = groups.some((g) => g.items.some((i) => i.on))
  if (anyOn) {
    return groups
      .map((g) => ({ ...g, items: g.items.filter((i) => i.on) }))
      .filter((g) => g.items.length)
  }
  return groups
})

function assetLabel(status?: string, kind = '') {
  const s = String(status || '').toLowerCase()
  if (s === 'imported' || s === 'ok' || s === 'ready') return `${kind || '资料'}已导入`
  if (s === 'pending' || s === 'missing' || !s) return `${kind || '资料'}未导入`
  if (s === 'warn' || s === 'partial') return `${kind || '资料'}待完善`
  return status || '—'
}

function assetClass(status?: string) {
  const s = String(status || '').toLowerCase()
  if (s === 'imported' || s === 'ok' || s === 'ready') return 'so-kit-ok'
  if (s === 'warn' || s === 'partial') return 'so-kit-miss'
  return 'so-kit-miss'
}

async function openDocCheck(so: SalesOrder, key: string, focusLine?: SalesOrderLine | null) {
  const k = key as DocCheckKey
  if (!DOC_CHECK_TITLES[k]) return
  const id = Number(so?.id || 0)
  if (!(id > 0)) {
    ElMessage.warning('请先保存订单')
    return
  }
  docCheckKey.value = k
  docCheckSo.value = so
  docCheckFocusLine.value = focusLine || null
  docBomDetail.value = null
  docCheckOpen.value = true
  docCheckLoading.value = true
  try {
    docCheckEng.value = await fetchEngPendingOrder(id)
    if (k === 'bom_detail') {
      const lines = (docCheckEng.value.lines || []) as DocCheckLine[]
      const focus = focusLine
        ? lines.find((ln) => matchFocusLine(ln, focusLine) && Number(ln.bom_model_id || 0) > 0)
        : null
      const first =
        focus || lines.find((ln) => Number(ln.bom_model_id || 0) > 0)
      if (first?.bom_model_id) await openBomLinesInCheck(first.bom_model_id)
    }
  } catch (e) {
    docCheckEng.value = null
    // 工程接口不可用时仍可用列表数据看绑定/财务摘要
    if (k === 'placement' || k === 'gerber' || k === 'process') {
      ElMessage.warning(e instanceof Error ? e.message : '加载明细失败')
    }
  } finally {
    docCheckLoading.value = false
  }
}

async function openBomLinesInCheck(bomId?: number | null) {
  const id = Number(bomId || 0)
  if (!(id > 0)) {
    ElMessage.warning('未绑定 BOM')
    return
  }
  docCheckLoading.value = true
  try {
    docBomDetail.value = await fetchEngBomDetail(id)
    if (docCheckKey.value === 'bom_bind') docCheckKey.value = 'bom_detail'
  } catch (e) {
    docBomDetail.value = null
    ElMessage.error(e instanceof Error ? e.message : '加载 BOM 明细失败')
  } finally {
    docCheckLoading.value = false
  }
}

function goPlacement(fileId?: number | null) {
  const id = Number(fileId || 0)
  if (!(id > 0)) return
  docCheckOpen.value = false
  void router.push({ path: '/engineering/placements', query: { id: String(id) } })
}

function goGerber(packageId?: number | null) {
  const id = Number(packageId || 0)
  if (!(id > 0)) return
  docCheckOpen.value = false
  void router.push({ path: '/engineering/gerbers', query: { id: String(id) } })
}

function onExpandChange(row: FlatSoRow, expandedRows: FlatSoRow[]) {
  const keys = (expandedRows || [])
    .map((r) => r?._key)
    .filter((k): k is string => !!k)
  const lk = row?._key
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

function openOrderFlow(so: SalesOrder) {
  const id = Number(so?.id || 0)
  if (!(id > 0)) {
    ElMessage.warning('请先保存订单')
    return
  }
  flowSoId.value = id
  flowSoNo.value = (so.so_no || '').trim() || `#${id}`
  flowOpen.value = true
}

function onFlowNeedBom() {
  const id = flowSoId.value
  flowOpen.value = false
  if (id > 0) openEngConfirmById(id)
}

function onFlowNeedEngConfirm() {
  const id = flowSoId.value
  if (id > 0) openEngConfirmById(id)
}

function openEngConfirm(so: SalesOrder) {
  openEngConfirmById(Number(so?.id || 0))
}

function openEngConfirmById(id: number) {
  if (!(id > 0)) {
    ElMessage.warning('请先保存订单')
    return
  }
  engConfirmSoId.value = id
  engConfirmOpen.value = true
}

function openEditFromFlow() {
  const id = flowSoId.value
  if (!(id > 0)) return
  flowOpen.value = false
  void openEdit({ id } as SalesOrder)
}

async function onFlowUpdated() {
  await load()
}

async function onEngConfirmed() {
  await load()
  if (flowOpen.value && flowSoId.value > 0) {
    /* 抽屉内流程面板会因父级刷新后自行再拉时可再点刷新 */
  }
}

function statusLabel(s: string) {
  return STATUS_LABEL[s] || s
}
function kindLabel(k: string) {
  return KIND_LABEL[k] || k || '—'
}
function formatDt(v: unknown) {
  if (!v) return '—'
  const s = String(v)
  if (s.includes('T')) return s.replace('T', ' ').slice(0, 19)
  return s.slice(0, 19)
}

function withSoId(path: string, soId?: number | null) {
  if (!soId) return path
  const [p, qs = ''] = path.split('?')
  const params = new URLSearchParams(qs)
  if (!params.has('so_id')) params.set('so_id', String(soId))
  const s = params.toString()
  return s ? `${p}?${s}` : p
}

function goAgentCenter() {
  const q = (form.so_no || '').trim()
  void router.push(q ? `/agents/center?q=${encodeURIComponent(q)}` : '/agents/center')
}

function goIntelPath(path: string, soId?: number | null) {
  void router.push(withSoId(path, soId))
}

function emptyLine(): SalesOrderLine {
  return {
    goods_category: defaultGoodsCategory(),
    material_code: '',
    material_name: '',
    spec: '',
    qty: 1,
    unit: 'PCS',
    unit_price: 0,
    engineering_fee: 0,
    due_date: form.delivery_date || '',
    shipped_qty: 0,
    shipped_total: 0,
    return_qty: 0,
    tax_rate: form.tax_rate ?? 0,
    bom_no: '',
    bom_model_id: undefined,
    major_processes: [],
  }
}

function unshippedOf(row: SalesOrderLine) {
  const q = Number(row.qty || 0)
  const s = Number(row.shipped_qty || 0)
  return Math.max(0, Math.round((q - s) * 10000) / 10000)
}

function lineSummary(row: SalesOrder) {
  const lines = row.lines || []
  if (!lines.length) return '—'
  return lines
    .map((l) => {
      const name = (l.material_name || '').trim() || l.material_code || ''
      const code = l.material_code && l.material_name ? `[${l.material_code}]` : ''
      const spec = (l.spec || '').trim()
      return `${code}${name}${spec ? ` / ${spec}` : ''} ×${l.qty}`
    })
    .join('；')
}

const form = reactive({
  id: 0,
  so_no: '',
  order_category: 'board',
  customer_name: '',
  customer_code: '',
  external_po_no: '',
  delivery_date: '',
  tax_method: '',
  tax_rate: 0,
  material_source: '',
  stencil_source: '',
  wave_fixture_source: '',
  test_fixture_source: '',
  require_bom: false,
  remark: '',
  status: 'draft',
  doc_date: '',
  salesperson: '',
  status_name: '',
  total_amount: 0,
  lines: [
    {
      goods_category: 'PCBA',
      material_code: '',
      material_name: '',
      spec: '',
      qty: 1,
      unit: 'PCS',
      unit_price: 0,
      engineering_fee: 0,
      due_date: '',
      shipped_qty: 0,
      shipped_total: 0,
      return_qty: 0,
      tax_rate: 0,
      bom_no: '',
      bom_model_id: undefined,
    },
  ] as SalesOrderLine[],
})

const processOptions = ref<ProcessOptions>({ normal: [], special: [] })
const processSteps = reactive<Record<string, boolean>>({})
const majorProcessOptions = ref<MajorProcessOption[]>([
  { code: 'SMT', label: 'SMT' },
  { code: 'DIP', label: 'DIP' },
  { code: 'ICT', label: 'ICT测试' },
  { code: 'ATE', label: 'ATE测试' },
  { code: 'CONFORMAL', label: '三防涂覆' },
  { code: 'ASSY', label: '组装' },
  { code: 'FCT', label: '整机测试' },
])
const MAJOR_SOURCE: Record<string, 'smt' | 'wave' | 'test' | ''> = {
  SMT: 'smt',
  DIP: 'wave',
  ICT: 'test',
  ATE: 'test',
  CONFORMAL: '',
  ASSY: '',
  FCT: 'test',
}

/** 货品名称后缀用短名，贴近现场习惯：SMT-DIP-测试-三防 */
const MAJOR_NAME_SHORT: Record<string, string> = {
  SMT: 'SMT',
  DIP: 'DIP',
  ICT: '测试',
  ATE: '测试',
  CONFORMAL: '三防',
  ASSY: '组装',
  FCT: '测试',
}

/** 强制依赖明细大工序变化（el-table 行内改数组时保障刷新） */
const majorsTick = ref(0)

function resolveMajorCode(raw: string): string {
  const key = String(raw || '').trim()
  if (!key) return ''
  if (MAJOR_SOURCE[key] !== undefined) return key
  const upper = key.toUpperCase()
  if (MAJOR_SOURCE[upper] !== undefined) return upper
  const byLabel = majorProcessOptions.value.find((o) => o.label === key || o.code === key)
  return byLabel?.code || ''
}

function majorSourceOf(raw: string): 'smt' | 'wave' | 'test' | '' {
  const code = resolveMajorCode(raw)
  return (code && MAJOR_SOURCE[code]) || ''
}

function orderedMajorCodes(raws: string[] | undefined | null): string[] {
  const order = new Map(majorProcessOptions.value.map((o, i) => [o.code, i]))
  const seen = new Set<string>()
  const codes: string[] = []
  for (const raw of raws || []) {
    const c = resolveMajorCode(raw)
    if (!c || seen.has(c)) continue
    seen.add(c)
    codes.push(c)
  }
  codes.sort((a, b) => (order.get(a) ?? 99) - (order.get(b) ?? 99))
  return codes
}

function majorNameSuffixParts(raws: string[] | undefined | null): string[] {
  const parts: string[] = []
  const seenLab = new Set<string>()
  for (const c of orderedMajorCodes(raws)) {
    const lab =
      MAJOR_NAME_SHORT[c] || majorProcessOptions.value.find((o) => o.code === c)?.label || c
    if (!lab || seenLab.has(lab)) continue
    seenLab.add(lab)
    parts.push(lab)
  }
  return parts
}

function stripMajorNameSuffix(name: string): string {
  return String(name || '')
    .replace(/（[^）]*）\s*$/u, '')
    .replace(/\([^)]*\)\s*$/u, '')
    .trim()
}

function syncLineMaterialName(row: SalesOrderLine) {
  const base = stripMajorNameSuffix(row.material_name || '')
  const parts = majorNameSuffixParts(row.major_processes)
  row.material_name = parts.length ? `${base}（${parts.join('-')}）` : base
}

function onLineMajorsChange(row: SalesOrderLine, codes: string[]) {
  row.major_processes = orderedMajorCodes(codes)
  majorsTick.value += 1
  syncLineMaterialName(row)
}

const lineMajorsSignature = computed(() => {
  void majorsTick.value
  return (form.lines || [])
    .map((ln) => (ln.major_processes || []).map(resolveMajorCode).filter(Boolean).join(','))
    .join('|')
})

const orderMajorSummary = computed(() => {
  void lineMajorsSignature.value
  const seen = new Set<string>()
  const codes: string[] = []
  for (const ln of form.lines || []) {
    for (const raw of ln.major_processes || []) {
      const c = resolveMajorCode(raw)
      if (!c || seen.has(c)) continue
      seen.add(c)
      codes.push(c)
    }
  }
  const order = new Map(majorProcessOptions.value.map((o, i) => [o.code, i]))
  codes.sort((a, b) => (order.get(a) ?? 99) - (order.get(b) ?? 99))
  return codes
    .map((c) => majorProcessOptions.value.find((o) => o.code === c)?.label || c)
    .join(' → ')
})

const TEST_ROUTE_NOS = new Set(['W13', 'W16', 'W24'])
const SMT_ROUTE_NOS = new Set(['W02', 'W03', 'W04', 'W05', 'W06', 'W07', 'W30', 'W31', 'W34', 'W35'])

function processStationList(opts: ProcessOptions): ProcessOption[] {
  if (opts.stations?.length) return opts.stations
  return [...(opts.normal || []), ...(opts.special || [])]
}

const showProcessPicker = computed(() => {
  const cat = (form.order_category || pageCategory.value || '').trim()
  return cat === 'board' || cat === 'finished'
})

const processGroups = computed(() => {
  const groups: { type_label: string; items: ProcessOption[] }[] = []
  const map = new Map<string, { type_label: string; items: ProcessOption[] }>()
  for (const o of processStationList(processOptions.value)) {
    const lab = o.type_label || (o.route_no ? '过站' : '订单要求')
    let g = map.get(lab)
    if (!g) {
      g = { type_label: lab, items: [] }
      map.set(lab, g)
      groups.push(g)
    }
    g.items.push(o)
  }
  return groups
})

const sourceNeeds = computed(() => {
  if (!showProcessPicker.value) {
    return { material: true, stencil: true, wave: true, test: true }
  }
  void lineMajorsSignature.value
  let needSmt = false
  let needWave = false
  let needTest = false
  for (const ln of form.lines || []) {
    for (const raw of ln.major_processes || []) {
      const src = majorSourceOf(raw)
      if (src === 'smt') needSmt = true
      if (src === 'wave') needWave = true
      if (src === 'test') needTest = true
    }
  }
  // 兼容旧单：无大工序时仍按细站勾选推断
  if (!needSmt && !needWave && !needTest) {
    for (const o of processStationList(processOptions.value)) {
      if (!processSteps[o.key]) continue
      const routeNo = String(o.route_no || o.key || '').toUpperCase()
      const typ = String(o.type || '').toUpperCase()
      const label = String(o.label || '')
      const isTest = typ === 'ATE' || TEST_ROUTE_NOS.has(routeNo) || label.includes('测试')
      if (typ === 'SMT' || SMT_ROUTE_NOS.has(routeNo)) needSmt = true
      if (typ === 'DIP' && !isTest) needWave = true
      if (isTest) needTest = true
    }
  }
  return { material: true, stencil: needSmt, wave: needWave, test: needTest }
})

const needStencilSource = computed(() => sourceNeeds.value.stencil)
const needWaveSource = computed(() => sourceNeeds.value.wave)
const needTestSource = computed(() => sourceNeeds.value.test)

function resetProcessSteps(saved?: Record<string, boolean> | null, useDefault = false) {
  Object.keys(processSteps).forEach((k) => delete processSteps[k])
  const opts = processStationList(processOptions.value)
  const src = saved || {}
  for (const o of opts) {
    if (saved) {
      processSteps[o.key] = src[o.key] === true
    } else if (useDefault) {
      processSteps[o.key] = o.default_on === true
    } else {
      processSteps[o.key] = false
    }
  }
}

function hasPassStationSelected() {
  const hasMajor = (form.lines || []).some((ln) => (ln.major_processes || []).length > 0)
  if (hasMajor) return true
  return processStationList(processOptions.value).some((o) => o.route_no && !!processSteps[o.key])
}

function lineHasMajor(ln: SalesOrderLine) {
  return (ln.major_processes || []).length > 0
}

watch(
  () => [needStencilSource.value, needWaveSource.value, needTestSource.value] as const,
  ([stencil, wave, test]) => {
    if (!stencil) form.stencil_source = ''
    if (!wave) form.wave_fixture_source = ''
    if (!test) form.test_fixture_source = ''
  },
)

const majorProcessLoaded = ref(false)
async function ensureProcessOptions() {
  if (!majorProcessLoaded.value) {
    try {
      const res = await fetchMajorProcessOptions()
      if (res.items?.length) majorProcessOptions.value = res.items
    } catch {
      /* keep defaults */
    }
    majorProcessLoaded.value = true
  }
  if (processStationList(processOptions.value).length) return
  try {
    processOptions.value = await fetchProcessOptions()
  } catch {
    processOptions.value = { normal: [], special: [] }
  }
}

const dialogTitle = computed(() => {
  if (!form.id) return `新建${pageCategoryLabel.value}`
  return `${CATEGORY_LABELS[form.order_category] || '销售订单'} ${form.so_no || ''} · ${statusLabel(form.status)}`
})

const editable = computed(() => !form.id || form.status === 'draft')

function nextStatuses(s: string) {
  return SO_NEXT[s] || []
}

async function load(opts?: { quiet?: boolean }) {
  const quiet = !!opts?.quiet && rows.value.length > 0
  if (!quiet) loading.value = true
  try {
    const res = await fetchSalesOrders({
      q: q.value || undefined,
      status: status.value || undefined,
      order_category: pageCategory.value,
      date_field: dateField.value,
      date_from: dateFrom.value || undefined,
      date_to: dateTo.value || undefined,
      page: page.value,
      page_size: pageSize.value,
    })
    rows.value = res.items || []
    total.value = res.total ?? rows.value.length
    selectedRows.value = []
    // quiet 重拉跳过智能分析 POST，避免多余请求与界面抖动
    if (!quiet) void loadIntelForRows(rows.value.slice(0, 20))
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    if (!quiet) loading.value = false
  }
}

function onSelectionChange(rowsSel: FlatSoRow[]) {
  selectedRows.value = rowsSel || []
}

async function onExportXlsx() {
  if (!selectedRows.value.length) {
    ElMessage.warning('请先勾选要导出的订单')
    return
  }
  exporting.value = true
  try {
    const line_ids = selectedRows.value.map((r) => r.line.id).filter((id): id is number => !!id && id > 0)
    const so_ids = [
      ...new Set(
        selectedRows.value.filter((r) => !r.line.id).map((r) => r.so.id).filter((id) => !!id),
      ),
    ]
    if (!line_ids.length && !so_ids.length) {
      ElMessage.warning('勾选行缺少可导出标识，请刷新后重试')
      return
    }
    const { blob, filename } = await exportSalesOrdersBlob({ line_ids, so_ids })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    ElMessage.success(`已导出 ${selectedRows.value.length} 行`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
  } finally {
    exporting.value = false
  }
}

async function loadIntelForRows(list: SalesOrder[]) {
  const ids = list.map((r) => r.id).filter((id) => !!id)
  if (!ids.length) return
  try {
    const res = await fetchSoIntelBatch(ids)
    const next: Record<number, ObjectIntel> = { ...intelMap.value }
    for (const [k, v] of Object.entries(res.items || {})) {
      const id = Number(k)
      if (id && v) next[id] = v
    }
    intelMap.value = next
  } catch {
    /* 批量失败时不挡列表 */
  }
}

async function openIntel(row: SalesOrder) {
  try {
    drawerIntel.value = await fetchSoIntel(row.id)
    intelMap.value = { ...intelMap.value, [row.id]: drawerIntel.value }
    intelOpen.value = true
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '提醒加载失败')
  }
}

function onSearch() {
  page.value = 1
  load()
}

function onPageSizeChange() {
  page.value = 1
  load()
}

async function openEdit(row?: SalesOrder, tab: string = 'info') {
  detailIntel.value = null
  detailTab.value = tab
  await ensureProcessOptions()
  if (!row) {
    Object.assign(form, {
      id: 0,
      so_no: '',
      order_category: pageCategory.value,
      customer_name: '',
      customer_code: '',
      external_po_no: '',
      delivery_date: '',
      tax_method: '',
      tax_rate: 0,
      material_source: '',
      stencil_source: '',
      wave_fixture_source: '',
      test_fixture_source: '',
      require_bom: false,
      remark: '',
      status: 'draft',
      doc_date: '',
      salesperson: defaultSalesperson(),
      status_name: '',
      total_amount: 0,
      lines: [emptyLine()],
    })
    resetProcessSteps(null, false)
    open.value = true
    return
  }
  try {
    const d = await fetchSalesOrder(row.id)
    if (d.process_options) processOptions.value = d.process_options
    Object.assign(form, {
      id: d.id,
      so_no: d.so_no,
      order_category: d.order_category || pageCategory.value,
      customer_name: d.customer_name || '',
      customer_code: d.customer_code || '',
      external_po_no: d.so_no || d.external_po_no || '',
      delivery_date: d.delivery_date || (d.lines || []).find((l) => l.due_date)?.due_date || '',
      tax_method: d.tax_method || '',
      tax_rate: d.tax_rate || (d.lines || []).find((l) => Number(l.tax_rate) > 0)?.tax_rate || 0,
      material_source: d.material_source || '',
      stencil_source: d.stencil_source || '',
      wave_fixture_source: d.wave_fixture_source || '',
      test_fixture_source: d.test_fixture_source || '',
      require_bom: !!d.require_bom,
      remark: d.remark || '',
      status: d.status,
      doc_date: d.doc_date || '',
      salesperson: d.salesperson || '',
      status_name: d.status_name || '',
      total_amount: d.total_amount || 0,
      lines: (d.lines || []).map((l) => ({
        ...emptyLine(),
        ...l,
        major_processes: [...(l.major_processes || [])],
      })),
    })
    resetProcessSteps(d.process_steps || {}, false)
    open.value = true
    try {
      detailIntel.value = await fetchSoIntel(row.id)
      intelMap.value = { ...intelMap.value, [row.id]: detailIntel.value }
    } catch {
      detailIntel.value = null
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载详情失败')
  }
}

async function onSave() {
  const isNew = !form.id
  // 本模块内新增：类型固定为当前下级模块
  const saveCategory = isNew ? pageCategory.value : form.order_category || pageCategory.value
  if (!saveCategory) {
    ElMessage.warning('订单类型无效')
    return
  }
  const soNo = (form.so_no || '').trim()
  if (isNew && !soNo) {
    ElMessage.warning('请填写PCBA订单号')
    return
  }
  if (!form.customer_name?.trim()) {
    ElMessage.warning('请填写客户名称')
    return
  }
  if (!form.salesperson?.trim()) {
    ElMessage.warning('请填写业务员')
    return
  }
  if (showProcessPicker.value) {
    if (!hasPassStationSelected()) {
      ElMessage.warning('请为型号勾选大工序（如 SMT、DIP、ICT测试）')
      return
    }
    const miss = (form.lines || []).find((ln) => !lineHasMajor(ln))
    if (miss) {
      const name = (miss.material_name || miss.material_code || '明细行').trim()
      ElMessage.warning(`请为型号「${name}」勾选大工序`)
      return
    }
  }
  if (!form.material_source) {
    ElMessage.warning('请确认物料来源（客供 / 采购 / 部分采购）')
    return
  }
  if (needStencilSource.value && !form.stencil_source) {
    ElMessage.warning('已勾 SMT 工序，请确认钢网来源（客供 / 采购 / 部分采购）')
    return
  }
  if (needWaveSource.value && !form.wave_fixture_source) {
    ElMessage.warning('已勾 DIP 工序，请确认波峰治具来源（客供 / 采购 / 部分采购）')
    return
  }
  if (needTestSource.value && !form.test_fixture_source) {
    ElMessage.warning('已勾测试工序，请确认测试工装来源（客供 / 采购 / 部分采购）')
    return
  }
  saving.value = true
  try {
    for (const ln of form.lines || []) syncLineMaterialName(ln)
    const body = {
      order_category: saveCategory,
      so_no: soNo,
      customer_name: form.customer_name,
      customer_code: form.customer_code,
      external_po_no: soNo || form.external_po_no,
      delivery_date: form.delivery_date,
      salesperson: form.salesperson.trim(),
      tax_method: form.tax_method,
      tax_rate: form.tax_rate,
      material_source: form.material_source,
      stencil_source: needStencilSource.value ? form.stencil_source : '',
      wave_fixture_source: needWaveSource.value ? form.wave_fixture_source : '',
      test_fixture_source: needTestSource.value ? form.test_fixture_source : '',
      require_bom: form.require_bom,
      remark: form.remark,
      process_steps: { ...processSteps },
      lines: form.lines.map((l) => ({
        ...l,
        major_processes: [...(l.major_processes || [])],
        shipped_total: l.shipped_total ?? l.shipped_qty ?? 0,
        tax_rate: form.tax_rate ?? 0,
        due_date: form.delivery_date || l.due_date || '',
      })),
    }
    if (form.id) await updateSalesOrder(form.id, body)
    else await createSalesOrder(body)
    form.order_category = saveCategory
    ElMessage.success(
      isNew
        ? `已保存为草稿并归入「${CATEGORY_LABELS[saveCategory] || saveCategory}」，请提交财务审核`
        : saveCategory !== pageCategory.value
          ? `已保存，订单已归入「${CATEGORY_LABELS[saveCategory] || saveCategory}」`
          : form.status === 'draft'
            ? '已保存为草稿，请提交财务审核'
            : '已保存',
    )
    open.value = false
    if (saveCategory !== pageCategory.value) {
      await router.push(pathForCategory(saveCategory))
    } else {
      await refreshAfterAction(load)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
  } finally {
    saving.value = false
  }
}

async function onStatus(row: SalesOrder, next: string) {
  acting.value = `${row.id}:${next}`
  try {
    await setSalesOrderStatus(row.id, next)
    ElMessage.success(`已 → ${statusLabel(next)}`)
    await afterSoAction({
      id: row.id,
      patch: { status: next, status_name: statusLabel(next) },
      remove: next === 'void',
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '状态变更失败')
  } finally {
    acting.value = ''
  }
}

async function onSubmitFinance() {
  if (!form.id) return
  try {
    await ElMessageBox.confirm(`提交 ${form.so_no} 给财务审核？`, '提交财务审核', {
      type: 'info',
      confirmButtonText: '提交',
    })
  } catch {
    return
  }
  acting.value = `${form.id}:submit`
  try {
    const d = await submitSalesOrderFinance(form.id)
    ElMessage.success('已提交财务审核')
    form.status = d.status
    await afterSoAction({
      id: form.id,
      patch: { status: d.status, status_name: d.status_name || statusLabel(d.status) },
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '提交失败')
  } finally {
    acting.value = ''
  }
}

async function onReverseSo() {
  if (!form.id) return
  try {
    await ElMessageBox.confirm(
      `反审销售订单 ${form.so_no}？\n\n将回到草稿，可改来源后保存，再提交财务审核 → 工程核对。\n若已有采购/生产计划或加工单，须先反审或作废下游。`,
      '反审',
      { type: 'warning', distinguishCancelAndClose: true },
    )
  } catch {
    return
  }
  acting.value = `${form.id}:reverse`
  try {
    const d = await reverseSalesOrder(form.id)
    ElMessage.success('已反审回草稿，可改来源后保存，再请工程核对')
    await afterSoAction({
      id: form.id,
      patch: { status: d.status, status_name: d.status_name || statusLabel(d.status) },
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反审失败')
  } finally {
    acting.value = ''
  }
}

function canDelete(row: SalesOrder) {
  const s = row.status || ''
  return s === 'draft' || s === 'void' || (SO_NEXT[s] || []).includes('void')
}

async function onDelete(row: SalesOrder) {
  const hard = row.status === 'draft' || row.status === 'void'
  const tip = hard
    ? `确认删除销售订单 ${row.so_no}？删除后不可恢复。`
    : `确认作废销售订单 ${row.so_no}？执行中及之后的订单不可删除。`
  try {
    await ElMessageBox.confirm(tip, '删除销售订单', {
      type: 'warning',
      confirmButtonText: hard ? '删除' : '作废',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  acting.value = `${row.id}:delete`
  try {
    const r = await deleteSalesOrder(row.id)
    ElMessage.success(r.message || '已处理')
    // 硬删或作废：列表立刻去掉该单，再重拉；弹窗同步关掉
    await afterSoAction({ id: row.id, remove: true, closeDialog: true })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  } finally {
    acting.value = ''
  }
}

async function onBindBom(row: SalesOrderLine) {
  if (!form.id || !row.id) return
  try {
    await bindSalesLineBom(form.id, row.id, row.bom_model_id ?? null)
    ElMessage.success('BOM 已绑定')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '绑定失败')
  }
}

onMounted(async () => {
  loadColPrefs()
  document.addEventListener('click', onDocClick)
  void searchBoms('')
  void ensureProcessOptions()
  await load()
  await openFromQuery()
  soListPrimed = true
})

let soListPrimed = false
onActivated(() => {
  if (!soListPrimed) return
  void load({ quiet: true })
})

watch(
  () => [route.query.highlight, route.query.so_id, route.query.eng_confirm],
  () => {
    void openFromQuery()
  },
)

async function openFromQuery() {
  const hid = Number(route.query.highlight || route.query.so_id || 0)
  if (!(hid > 0)) return
  const wantEng = String(route.query.eng_confirm || '') === '1'
  if (wantEng) {
    openEngConfirmById(hid)
    return
  }
  await openEdit({ id: hid } as SalesOrder)
  // 流程链「绑 BOM」深链：打开订单后可直达导入
  if (String(route.query.highlight || '') && form.require_bom) {
    const need = (form.lines || []).some((l) => !l.bom_model_id)
    if (need) {
      try {
        await ElMessageBox.confirm('本单需绑定工程 BOM。下一步：导入 BOM 或在行上选择已有 BOM。', '绑 BOM', {
          type: 'warning',
          confirmButtonText: '去 BOM 导入',
          cancelButtonText: '本页绑定',
        })
        await router.push(`/master/bom-import?so_id=${hid}`)
      } catch {
        /* 本页绑定 */
      }
    }
  }
}

watch(
  () => pageCategory.value,
  () => {
    page.value = 1
    void load()
  },
)

onUnmounted(() => {
  document.removeEventListener('click', onDocClick)
})
</script>

<style scoped>
.so-flow-drawer {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 200px;
}
.so-flow-drawer-foot {
  display: flex;
  justify-content: flex-end;
  padding-top: 8px;
  border-top: 1px solid var(--erp-border, #e5e7eb);
}
.so-kit-expand {
  padding: 10px 14px 14px 28px;
  background: #f8fafc;
  border-top: 1px solid #e7ebf0;
}
.so-kit-hint {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--erp-text-muted);
}
.so-kit-checks {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}
.so-kit-chip {
  display: inline-flex;
  align-items: center;
  font-size: 12px;
  padding: 3px 10px;
  border-radius: 2px;
  border: 1px solid #cbd5e1;
  background: #fff;
  color: #64748b;
  cursor: pointer;
  font: inherit;
  line-height: 1.4;
  transition: box-shadow 0.12s, border-color 0.12s;
}
.so-kit-chip:hover {
  box-shadow: 0 0 0 2px rgba(26, 111, 181, 0.18);
  border-color: var(--erp-primary, #1a6fb5);
}
.so-kit-chip.is-ok {
  color: #237804;
  border-color: #95de64;
  background: #f6ffed;
}
.so-kit-chip.is-miss {
  color: #ad6800;
  border-color: #ffd666;
  background: #fffbe6;
}
.so-doc-check {
  min-height: 120px;
}
.so-doc-hint {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--erp-text-muted);
  line-height: 1.5;
}
.so-doc-process {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.so-doc-proc-tag {
  margin: 2px 4px 2px 0;
}
.so-kit-lines {
  width: 100%;
  background: #fff;
}
.so-kit-ok {
  color: #237804;
}
.so-kit-miss {
  color: #d48806;
}
.so-kit-actions {
  margin-top: 8px;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.so-kit-expand-tip {
  margin: 0;
  padding: 10px 16px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.so-type-hint {
  margin-top: 4px;
  font-size: 12px;
  color: var(--erp-text-muted);
  line-height: 1.3;
}
.so-col-header {
  display: inline-block;
  width: 100%;
  cursor: grab;
  user-select: none;
}
.so-col-header.is-dragging {
  opacity: 0.55;
}
.col-hint {
  margin: 0 0 12px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.col-setting-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: calc(100vh - 200px);
  overflow: auto;
}
.col-setting-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border: 1px solid var(--erp-border);
  border-radius: 2px;
  background: #fafafa;
  cursor: grab;
}
.col-setting-moves {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
}
.muted {
  color: var(--erp-text-muted);
  font-size: 12px;
}
.so-eng-confirm-hint {
  margin-right: 12px;
  font-size: 12px;
  color: #b88230;
}
.code {
  color: var(--erp-text-muted);
  margin-right: 4px;
  font-size: 12px;
}
.lv-critical {
  color: #c45656;
}
.lv-warning {
  color: #b88230;
}
.lv-info {
  color: #909399;
}
.intel-box {
  margin: 0 0 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.so-lines-wrap {
  overflow-x: auto;
  border: 1px solid var(--erp-border);
}
.so-source-block {
  margin: 4px 0 12px;
  padding: 10px 12px 2px;
  border: 1px solid var(--erp-border);
  border-radius: 2px;
  background: #fafafa;
}
.so-source-title {
  font-weight: 600;
  font-size: 13px;
  margin-bottom: 6px;
}
.so-major-summary {
  margin-top: 6px;
  font-size: 13px;
  color: var(--erp-text);
}
.so-source-tip {
  margin: 0 0 10px;
  font-size: 12px;
  color: #b88230;
  line-height: 1.45;
}
.so-process-group {
  margin-top: 6px;
}
.so-process-group-title {
  font-size: 12px;
  color: var(--erp-text-muted);
  margin-bottom: 4px;
}
.so-process-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  margin-bottom: 8px;
}
.intel-line {
  border: 1px solid var(--erp-border);
  padding: 8px 10px;
  border-radius: 2px;
  background: #fafafa;
  font-size: 13px;
}
.intel-line.critical {
  border-color: #fbc4c4;
  background: #fef0f0;
}
.intel-line.warning {
  border-color: #f5dab1;
  background: #fdf6ec;
}
.so-bom-cell {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  max-width: 100%;
}
.so-price-cell {
  cursor: pointer;
  user-select: none;
  display: inline-block;
  min-width: 48px;
  text-align: right;
}
.so-price-masked {
  letter-spacing: 1px;
  color: var(--erp-text-muted, #909399);
}
.so-bom-empty {
  color: var(--erp-text-muted, #909399);
  margin-right: 2px;
}
.sum {
  margin-top: 16px;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
  font-size: 13px;
  color: var(--erp-text-muted);
}
</style>

<style>
.so-header-menu {
  position: fixed;
  z-index: 4000;
  min-width: 200px;
  max-height: min(70vh, 480px);
  overflow: auto;
  padding: 8px 0;
  background: #fff;
  border: 1px solid #dcdfe6;
  box-shadow: 0 6px 16px rgba(0, 0, 0, 0.12);
}
.so-header-menu-title {
  padding: 4px 12px 8px;
  font-size: 12px;
  color: #909399;
}
.so-header-menu-item {
  display: flex;
  align-items: center;
  padding: 4px 12px;
  cursor: pointer;
}
.so-header-menu-item:hover {
  background: #f5f7fa;
}
.so-header-menu-action {
  display: block;
  width: 100%;
  border: 0;
  background: transparent;
  text-align: left;
  padding: 8px 12px;
  font-size: 13px;
  color: #303133;
  cursor: pointer;
}
.so-header-menu-action:hover {
  background: #f5f7fa;
}
.so-header-menu-divider {
  height: 1px;
  margin: 6px 0;
  background: #ebeef5;
}
</style>

