<template>
  <div class="erp-content" :class="{ 'scan-page': flowMode }">
    <div class="erp-page-card" :class="{ 'scan-shell': flowMode }">
      <div v-if="!flowMode" class="erp-page-toolbar">
        <div>
          <h2 style="margin: 0; font-size: 18px">{{ pageTitle }}</h2>
          <p style="margin: 4px 0 0; color: var(--erp-text-muted); font-size: 13px">
            {{ flowHint }}
          </p>
        </div>
        <div style="display: flex; gap: 8px; flex-wrap: wrap; align-items: center">
          <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
          <el-input
            v-model="q"
            clearable
            placeholder="订单号 / 加工单 / 料号 / 批次"
            style="width: 240px"
            @keyup.enter="onSearch"
            @clear="onClearSearch"
          />
          <el-select v-model="station" clearable filterable placeholder="工序" style="width: 200px">
            <el-option
              v-for="s in options"
              :key="s.code"
              :label="stationOptionLabel(s)"
              :value="s.code"
            />
          </el-select>
          <el-button :loading="loading" @click="onSearch">查询</el-button>
          <el-button @click="onExport">导出</el-button>
          <el-button @click="onTrace">追溯</el-button>
          <el-button type="primary" @click="openCreate">录入</el-button>
        </div>
      </div>
      <div class="erp-page-body" :class="{ 'scan-body': flowMode }">
        <template v-if="flowMode && isW40RepairDesk">
          <RepairDeskPanel
            :purchase-no="scanPo || focusQ"
            :so-id="routeSoId || undefined"
            :initial-barcode="routeRepairBarcode"
            :segment="routeRepairSegment"
          />
        </template>
        <template v-else-if="flowMode">
          <div class="scan-desk">
            <header class="scan-hero">
              <div class="scan-hero-main">
                <p class="scan-kicker">工序过站</p>
                <h1 class="scan-title">{{ pageTitle }}</h1>
                <p class="scan-sub">{{ flowHint }}</p>
              </div>
              <div class="scan-hero-side">
                <div
                  class="scan-stat"
                  :title="
                    focusModel
                      ? `料号 ${focusModel}${focusQty ? ' · 本行 ' + focusQty : ''} 数量`
                      : '须带料号认套数；同单多机型未选料号时显示 —'
                  "
                >
                  <strong>{{ heroOrderQty != null ? heroOrderQty : '—' }}</strong>
                  <span>订单</span>
                </div>
                <div
                  class="scan-stat"
                  :title="
                    focusModel
                      ? `料号 ${focusModel}${focusQty ? ' · 本行 ' + focusQty : ''} 在本站已扫（按打印区间对齐）；列表最多显示200条`
                      : '一单多机型时须先点待做选料号，否则不显示已扫，避免把其它机型加在一起'
                  "
                >
                  <strong>{{ heroStationDone != null ? heroStationDone : '—' }}</strong>
                  <span>本站已扫</span>
                </div>
                <el-button
                  v-if="isSmtFaceStation"
                  type="primary"
                  plain
                  @click="openMachineBoards"
                >
                  机台明细
                </el-button>
                <FlowBacklink v-if="routeSoId" :so-id="routeSoId" />
              </div>
            </header>

            <section class="scan-console" :class="{ 'is-fail': scanResult === 'fail' && !isRepair }">
              <div class="scan-console-meta">
                <label class="scan-field scan-order-field">
                  <span>订单</span>
                  <el-input
                    ref="orderScanRef"
                    v-model="orderScanCode"
                    size="large"
                    clearable
                    autocomplete="off"
                    autocorrect="off"
                    spellcheck="false"
                    enterkeyhint="done"
                    placeholder="扫码找单：板码 / 订单号 / 工单号，回车"
                    :disabled="orderScanBusy"
                    @keydown.enter="guardScanIme"
                    @keyup.enter="onOrderScanEnter"
                  />
                  <el-autocomplete
                    v-model="scanPo"
                    :fetch-suggestions="queryScanOrders"
                    value-key="purchase_no"
                    clearable
                    size="large"
                    placeholder="模糊搜订单号 / 料号 / 品名"
                    :trigger-on-focus="true"
                    @select="onPickScanOrder"
                  >
                    <template #default="{ item }">
                      <div class="scan-ord-opt">
                        <strong>{{ item.purchase_no }}</strong>
                        <span>{{ item.product_goods_no || '' }}</span>
                      </div>
                      <div class="scan-ord-opt-sub">
                        {{ item.product_goods_name || item.customer_name || '' }}
                      </div>
                    </template>
                  </el-autocomplete>
                </label>
                <div v-if="isMainSubBindStation" class="scan-field scan-result-field">
                  <span>模式</span>
                  <div class="scan-result-toggle" role="group" aria-label="扫码模式">
                    <button
                      type="button"
                      class="scan-result-btn is-pass"
                      :class="{ active: scanBindMode === 'single' }"
                      :disabled="!!engForcedScanMode && engForcedScanMode !== 'single'"
                      @click="setScanBindMode('single')"
                    >
                      单码
                    </button>
                    <button
                      type="button"
                      class="scan-result-btn is-fail"
                      :class="{ active: scanBindMode === 'bind' }"
                      :disabled="!!engForcedScanMode && engForcedScanMode !== 'bind'"
                      @click="setScanBindMode('bind')"
                    >
                      绑料
                    </button>
                    <button
                      v-if="isAssyStation"
                      type="button"
                      class="scan-result-btn is-unbind"
                      :class="{ active: scanBindMode === 'unbind' }"
                      @click="setScanBindMode('unbind')"
                    >
                      解绑
                    </button>
                  </div>
                  <span v-if="engForcedScanMode" class="scan-mode-forced-hint">
                    工程强制{{ engForcedScanMode === 'bind' ? '绑料' : '单码' }}
                  </span>
                </div>
                <label v-if="needBind" class="scan-field">
                  <span>物料批次</span>
                  <el-input v-model="materialLot" clearable size="large" placeholder="先扫批次" />
                </label>
                <div v-if="!isRepair && !pluginBindActive && !unbindActive" class="scan-field scan-result-field">
                  <span>结果</span>
                  <div class="scan-result-toggle" role="group" aria-label="过站结果">
                    <button
                      type="button"
                      class="scan-result-btn is-pass"
                      :class="{ active: scanResult === 'pass' }"
                      @click="scanResult = 'pass'"
                    >
                      合格
                    </button>
                    <button
                      type="button"
                      class="scan-result-btn is-fail"
                      :class="{ active: scanResult === 'fail' }"
                      @click="scanResult = 'fail'"
                    >
                      不良→维修
                    </button>
                  </div>
                </div>
              </div>
              <label class="scan-field scan-code-field">
                <span>{{ unbindActive ? '副码' : pluginBindActive ? '主码' : '板码' }}</span>
                <el-input
                  ref="barcodeInputRef"
                  v-model="barcode"
                  size="large"
                  class="scan-code-input"
                  autocomplete="off"
                  autocorrect="off"
                  spellcheck="false"
                  enterkeyhint="done"
                  :disabled="pluginBindPending"
                  :placeholder="pluginBindPlaceholder"
                  @keydown.enter="guardScanIme"
                  @keyup.enter="onBarcodeEnter"
                />
              </label>
              <div v-if="unbindActive" class="plugin-bind-panel">
                <div class="plugin-bind-head">
                  <strong>{{ pageTitle }} · 副码解绑</strong>
                  <span class="muted">扫哪个副码只解哪个；同主码其它副码不动；解后可再绑任意主码</span>
                </div>
              </div>
              <div v-if="pluginBindActive" class="plugin-bind-panel">
                <div class="plugin-bind-head">
                  <strong v-if="pendingBarcode">主码 {{ pendingBarcode }}</strong>
                  <strong v-else>{{ pageTitle }} · 主码+副码</strong>
                  <span class="muted">
                    主码无关键字符 · 每个副码必填关键字符 · 扫入须含该字符 · 副码全局唯一 ·
                    组装：主码=本单打印登记板码；副码按关键字符
                  </span>
                  <el-button v-if="pendingBarcode" link type="danger" @click="cancelPluginBind">
                    取消主码
                  </el-button>
                </div>
                <div class="plugin-bind-count">
                  <span>副码数</span>
                  <el-input-number
                    v-model="pluginBindCount"
                    :min="1"
                    :max="bindSlotMax"
                    size="small"
                    @change="syncPluginSlots"
                  />
                  <el-button size="small" @click="addPluginSlot">+ 副码行</el-button>
                </div>
                <div class="plugin-bind-slots">
                  <div
                    v-for="(slot, idx) in pluginSlots"
                    :key="idx"
                    class="plugin-bind-slot is-pair"
                  >
                    <span class="slot-lab">关键字符</span>
                    <el-input
                      :ref="(el) => setPluginRuleRef(el, idx)"
                      v-model="slot.rule"
                      size="large"
                      :clearable="!isRuleLocked(idx)"
                      :readonly="isRuleLocked(idx)"
                      :placeholder="isRuleLocked(idx) ? '关键字符已固定' : '手输关键字符（禁空格）'"
                      @change="persistBindRules"
                      @keyup.enter="onPluginRuleEnter(idx)"
                    />
                    <el-button
                      v-if="isRuleLocked(idx)"
                      link
                      type="primary"
                      @click="unlockPluginRule(idx)"
                    >
                      改
                    </el-button>
                    <span class="slot-lab">副码</span>
                    <el-input
                      :ref="(el) => setPluginLotRef(el, idx)"
                      v-model="slot.lot"
                      size="large"
                      clearable
                      :disabled="!pendingBarcode"
                      :placeholder="
                        pendingBarcode
                          ? (slot.rule || '').trim()
                            ? `扫副码（须含 ${(slot.rule || '').trim()}）`
                            : '先填关键字符再扫副码'
                          : '先扫主码'
                      "
                      @keyup.enter="onPluginLotEnter(idx)"
                    />
                    <el-button
                      v-if="pluginSlots.length > 1"
                      link
                      type="danger"
                      @click="removePluginSlot(idx)"
                    >
                      删
                    </el-button>
                  </div>
                </div>
                <div class="plugin-bind-actions">
                  <el-button
                    type="primary"
                    :loading="scanning"
                    :disabled="!pendingBarcode"
                    @click="submitPluginBind"
                  >
                    绑定并过站
                  </el-button>
                </div>
              </div>
              <p class="scan-console-tip">
                {{
                  unbindActive
                    ? '焦点在副码框 · 扫副码回车即解绑，可连续解'
                    : pluginBindPending
                      ? allBindRulesFilled
                        ? '主码已锁：直接扫副码，扫完自动跳下一行'
                        : '主码已锁：先填关键字符（填后固定），再扫副码'
                      : pluginBindActive
                        ? '可先填关键字符（填后固定复用），再扫主码；副码连扫自动跳行'
                        : '焦点保持在板码框 · 连续扫不用点鼠标'
                }}
              </p>
            </section>

            <div
              v-if="matBanner && !matBanner.pickOk"
              class="scan-banner is-warn"
            >
              <span>本单尚未领料（{{ matBanner.issued }}/{{ matBanner.qty }} 套），过站可能被卡</span>
              <el-button type="warning" plain @click="router.push(matBanner.pickPath)">去发料</el-button>
            </div>
            <div v-if="lastNextHint" class="scan-banner is-info">
              <span>{{ lastNextHint }}</span>
              <el-button v-if="lastNextPath" type="primary" link @click="router.push(lastNextPath)">
                {{ lastNextReadyFg ? '去成品入库' : '去下一站' }}
              </el-button>
            </div>

            <div class="scan-panels">
              <section class="scan-panel">
                <div class="scan-panel-head">
                  <h3>{{ pendingActive ? '待过板码' : '待做' }}</h3>
                  <span v-if="pendingActive" class="muted">
                    {{ pendingPo }}{{ focusModel ? ' · ' + focusModel : '' }} · {{ pendingBoards.length }} 条
                  </span>
                  <span v-else-if="focusQ" class="muted">{{ focusQ }}</span>
                  <span v-else class="muted">点一行带入订单/板码</span>
                  <el-button
                    v-if="pendingActive || (scanPo || focusQ)"
                    link
                    type="primary"
                    size="small"
                    :loading="pendingLoading"
                    @click.stop="loadPendingBoards({ force: true })"
                  >
                    刷新板码
                  </el-button>
                  <el-button
                    type="warning"
                    plain
                    size="small"
                    :loading="pendingExporting"
                    :disabled="!(scanPo || focusQ)"
                    title="导出本单本站尚未过站的板码明细"
                    @click.stop="exportPendingBoards"
                  >
                    导出待过板码
                  </el-button>
                </div>
                <el-table
                  :data="waitingPanelRows"
                  border
                  size="small"
                  max-height="320"
                  highlight-current-row
                  class="scan-table"
                  v-loading="pendingLoading && pendingActive"
                  :empty-text="
                    pendingActive
                      ? '本单本站已全部过站，或无打印区间可展开'
                      : focusQ
                        ? '这一单不在待做里，可直接扫板码'
                        : '暂无待做（缺料 / 上站未过 / 未勾本工序）'
                  "
                  @row-click="pickWaiting"
                >
                  <el-table-column prop="mo_no" label="加工单" width="140" />
                  <el-table-column prop="purchase_no" label="订单" min-width="140" show-overflow-tooltip />
                  <el-table-column prop="model_code" label="料号" width="130" show-overflow-tooltip />
                  <el-table-column v-if="!pendingActive" prop="wait_qty" label="待过" width="64" align="right" />
                  <el-table-column prop="barcode" label="板码" min-width="160" show-overflow-tooltip>
                    <template #default="{ row }">
                      {{ row.barcode || (row.wait_qty ? row.hint || '扫实物板码' : '') }}
                    </template>
                  </el-table-column>
                </el-table>
              </section>
              <section class="scan-panel">
                <div class="scan-panel-head">
                  <h3>已扫</h3>
                  <span class="muted">
                    {{
                      (scanPo || focusQ)
                        ? `本单${focusModel ? ' · 料号 ' + focusModel : ''}${focusMoNo ? ' · ' + focusMoNo : ''}；按订单拉取最近 200 条`
                        : '未选单时显示本站全局最近 200 条；点左侧待做按订单/料号查序列号'
                    }}
                  </span>
                </div>
                <el-table
                  :data="recentShown"
                  border
                  size="small"
                  max-height="320"
                  class="scan-table"
                  empty-text="还没有扫码"
                  :row-class-name="recentRowClass"
                  @row-click="onRecentRowClick"
                >
                  <el-table-column type="index" label="序号" width="56" align="center" />
                  <el-table-column prop="scanned_at" label="时间" width="160" />
                  <el-table-column label="结果" width="110">
                    <template #default="{ row }">
                      <span :class="row.result === 'fail' ? 'scan-tag is-fail' : 'scan-tag is-pass'">
                        {{ row.result_label || (row.result === 'fail' ? '不良→维修' : '合格') }}
                      </span>
                      <span v-if="row.result === 'fail' && row.repair_status !== 'closed'" class="scan-go-repair">
                        点进维修
                      </span>
                    </template>
                  </el-table-column>
                  <el-table-column prop="purchase_no" label="订单" min-width="130" show-overflow-tooltip />
                  <el-table-column prop="model_code" label="料号" width="120" show-overflow-tooltip />
                  <el-table-column prop="barcode" label="板码" min-width="150" show-overflow-tooltip />
                  <el-table-column prop="operator" label="操作人" width="88" />
                </el-table>
              </section>
            </div>
          </div>
        </template>
        <template v-else>
        <el-table v-if="traceItems.length" :data="traceItems" border size="small" style="margin-bottom: 12px">
          <el-table-column prop="mo_no" label="加工单" width="160" />
          <el-table-column prop="so_no" label="订单" width="120" />
          <el-table-column prop="material_code" label="料号" width="140" />
          <el-table-column prop="qty" label="加工数" width="80" />
          <el-table-column prop="issued_sets" label="已领套数" width="90" />
          <el-table-column label="各工序最近结果" min-width="280">
            <template #default="{ row }">
              <span v-for="st in row.latest" :key="st.station">
                <template v-if="st.result">{{ st.station_name }}{{ st.result === 'pass' ? '合格' : '不合格' }}；</template>
              </span>
            </template>
          </el-table-column>
        </el-table>
        <el-table
          v-loading="loading"
          :data="board"
          border
          stripe
          size="small"
          max-height="calc(100vh - 280px)"
          :empty-text="station ? '这一道暂时没有待做的单' : '没有在制加工单'"
        >
          <el-table-column prop="mo_no" label="加工单" width="160" />
          <el-table-column prop="so_no" label="订单" width="140" />
          <el-table-column prop="material_code" label="料号" width="140" />
          <el-table-column prop="material_name" label="品名" min-width="140" show-overflow-tooltip />
          <el-table-column prop="qty" label="加工数" width="80" />
          <el-table-column prop="issued_sets" label="已领" width="70" />
          <el-table-column prop="fg_qty" label="已入" width="70" />
          <el-table-column prop="status_name" label="状态" width="80" />
          <el-table-column label="卡在" width="110">
            <template #default="{ row }">{{ row.stuck || '—' }}</template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="110" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.next_station || row.stuck === '领料'"
                link
                type="primary"
                @click="openCreate(row)"
              >{{ row.action }}</el-button>
              <span v-else style="color: var(--erp-text-muted)">{{ row.action }}</span>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="rows.length" style="margin-top: 16px; color: var(--erp-text-muted); font-size: 13px">已录入明细</div>
        <el-table v-if="rows.length" :data="rows" border size="small" style="margin-top: 8px" max-height="280">
          <el-table-column prop="created_at" label="时间" width="170" />
          <el-table-column prop="so_no" label="订单" width="120" />
          <el-table-column prop="mo_no" label="加工单" width="160" />
          <el-table-column prop="material_code" label="料号" width="140" />
          <el-table-column prop="station_name" label="工序" width="90" />
          <el-table-column prop="result_name" label="结果" width="80" />
          <el-table-column prop="qty" label="数量" width="70" />
          <el-table-column prop="fail_qty" label="不合格" width="80" />
          <el-table-column prop="lot_no" label="批次" width="120" />
          <el-table-column prop="fixture_no" label="夹具/针床" width="120" />
          <el-table-column prop="operator" label="操作人" width="90" />
          <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip />
        </el-table>
        </template>
      </div>
    </div>

    <el-dialog v-model="open" title="录入工序" width="480px">
      <el-form label-width="90px">
        <el-form-item label="加工单号"><el-input v-model="form.mo_no" /></el-form-item>
        <el-form-item label="工序">
          <el-select v-model="form.station" filterable style="width: 100%">
            <el-option
              v-for="s in options"
              :key="s.code"
              :label="stationOptionLabel(s)"
              :value="s.code"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="结果">
          <el-radio-group v-model="form.result">
            <el-radio label="pass">合格</el-radio>
            <el-radio label="fail">不合格</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="数量"><el-input-number v-model="form.qty" :min="0.0001" /></el-form-item>
        <el-form-item v-if="form.result === 'fail'" label="不合格数">
          <el-input-number v-model="form.fail_qty" :min="0" />
        </el-form-item>
        <el-form-item label="批次"><el-input v-model="form.lot_no" /></el-form-item>
        <el-form-item label="夹具/针床"><el-input v-model="form.fixture_no" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="open = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>

    <el-drawer
      v-model="machineBoardsOpen"
      :title="`SMT-AOI-${smtFaceSide} 机台明细`"
      size="88%"
    >
      <div v-loading="machineBoardsLoading">
        <div v-if="machineBoards" class="machine-boards-summary">
          <span>合计 {{ machineBoards.total }}</span>
          <el-tag type="success" size="small">PASS {{ machineBoards.pass_count }}</el-tag>
          <el-tag type="danger" size="small">FAIL {{ machineBoards.fail_count }}</el-tag>
          <el-tag type="info" size="small">其他 {{ machineBoards.unknown_count }}</el-tag>
          <el-radio-group v-model="machineBoardsFilter" size="small" @change="reloadMachineBoards">
            <el-radio-button label="">全部</el-radio-button>
            <el-radio-button label="PASS">PASS</el-radio-button>
            <el-radio-button label="FAIL">FAIL</el-radio-button>
          </el-radio-group>
        </div>
        <el-input
          v-model="machineBoardsKeyword"
          clearable
          placeholder="输入条码查询"
          style="margin: 10px 0 12px"
          @keyup.enter="reloadMachineBoards"
          @clear="reloadMachineBoards"
        >
          <template #append>
            <el-button @click="reloadMachineBoards">搜索</el-button>
          </template>
        </el-input>
        <el-table
          :data="machineBoards?.items || []"
          size="small"
          border
          stripe
          max-height="620"
          empty-text="暂无机台明细"
        >
          <el-table-column type="index" label="#" width="48" align="center" />
          <el-table-column prop="barcode" label="板码" min-width="200" show-overflow-tooltip />
          <el-table-column prop="model_code" label="料号" width="120" show-overflow-tooltip />
          <el-table-column prop="result" label="结果" width="72" />
          <el-table-column prop="side" label="面" width="56" />
          <el-table-column prop="machine" label="机台" width="80" show-overflow-tooltip />
          <el-table-column prop="defect_pairs" label="不良" min-width="160" show-overflow-tooltip />
          <el-table-column prop="tested_at" label="测试时间" width="160" show-overflow-tooltip />
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, nextTick, onActivated, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSyncedSearchQuery } from '@/composables/useSyncedSearchQuery'
import { ElMessage, ElMessageBox } from 'element-plus'
import { NextStepPresets, offerNextStep } from '@/utils/nextStep'
import {
  createStation,
  fetchMoFusion,
  fetchMos,
  fetchStationBoard,
  fetchStationOptions,
  fetchStations,
  traceStations,
  type StationBoardRow,
  type StationRecord,
} from '@/api/production'
import { downloadExcel } from '@/utils/exportExcel'
import {
  checkBindMainBarcode,
  checkBindSubBarcode,
  unbindSubBarcode,
  fetchBindRecords,
  exportPendingBarcodesExcel,
  fetchPendingBarcodes,
  fetchProcessScans,
  fetchRecentScans,
  fetchRequiredScanMode,
  fetchWaitingBoards,
  submitProcessScan,
  type ProcessScanResult,
  type ProcessStation,
} from '@/api/processScan'
import { fetchOrders, lookupOrderByBarcode } from '@/api/orders'
import type { SrmOrder } from '@/types/order'
import { preloadScanVoice, speakScanMessage, unlockScanVoice } from '@/utils/scanVoice'
import FlowBacklink from '@/components/FlowBacklink.vue'
import RepairDeskPanel from '@/components/production/RepairDeskPanel.vue'
import { fetchOrderBoards, type OrderBoardSummary } from '@/api/laser'
import { useTabsStore } from '@/stores/tabs'
const { canOps } = usePagePerms('prd-floor')


const route = useRoute()
const router = useRouter()
const tabs = useTabsStore()

const STATION_ENTRY_CACHE_KEY = 'ems.stationEntry.v1'

/** 只要带了工序即可进站；单号用于预填，缺失不踢回（避免 keep-alive/深链误清 query） */
function hasStationEntryContext(q: typeof route.query = route.query) {
  if (String(q.station || '').trim()) return true
  // URL 被误清时，用订单进度写下的进站缓存兜底
  try {
    const raw = sessionStorage.getItem(STATION_ENTRY_CACHE_KEY)
    if (!raw) return false
    const obj = JSON.parse(raw) as { station?: string; at?: number }
    if (!obj?.station) return false
    if (obj.at && Date.now() - Number(obj.at) > 30 * 60 * 1000) return false
    return true
  } catch {
    return false
  }
}

function isStationsRoute() {
  const p = String(route.path || '')
  return p === '/production/stations' || p === '/production/floor'
}

let rejectingStandalone = false
function rejectStandaloneStationEntry() {
  // keep-alive 下组件未销毁：切到订单进度等页时 route.query 变化也会进 watch，绝不能误踢
  if (!isStationsRoute()) return
  if (hasStationEntryContext()) return
  if (rejectingStandalone) return
  rejectingStandalone = true
  ElMessage.warning('请从订单进度进入对应工序扫码')
  tabs.closeTab(route.fullPath || '/production/stations')
  void router.replace('/orders').finally(() => {
    window.setTimeout(() => {
      rejectingStandalone = false
    }, 400)
  })
}
const { q, syncRouteFromInput, seedFromRoute, ensureInitialSeed, isSyncingFromInput } =
  useSyncedSearchQuery({
    clearKeys: ['so_id'],
    seedFromSoId: true,
  })
const routeSoId = computed(() => {
  const n = Number(route.query.so_id || 0)
  return Number.isFinite(n) && n > 0 ? n : 0
})
/** 刚扫成功后的非阻断下一步提示（批量扫不弹窗抢焦点） */
const lastNextHint = ref('')
const lastNextPath = ref('')
const lastNextReadyFg = ref(false)
const station = ref('')
const loading = ref(false)
const saving = ref(false)
const open = ref(false)
const options = ref<Array<{ code: string; name: string; label?: string; type?: string }>>([])
const board = ref<StationBoardRow[]>([])
const rows = ref<StationRecord[]>([])
const traceItems = ref<Array<{
  mo_no: string
  so_no: string
  material_code: string
  qty: number
  issued_sets: number
  latest: Array<{ station: string; station_name: string; result: string }>
}>>([])
const form = reactive({
  mo_no: '',
  station: 'W01',
  result: 'pass',
  qty: 1,
  fail_qty: 0,
  lot_no: '',
  fixture_no: '',
  remark: '',
})

/** 旧书签/链接里的 W → 本厂码（只做归一，不当业务真相） */
const W_TO_PLANT: Record<string, string> = {
  W01: 'prep',
  W04: 'smt_bind',
  W05: 'pre_oven',
  W07: 'smt',
  W10: 'plugin',
  W13: 'ict',
  W14: 'post_solder',
  W15: 'burn',
  W16: 'ate',
  W17: 'coating',
  W21: 'assy',
  W24: 'assy_fct',
  W28: 'packing',
  W40: 'repair',
  W41: 'repair_qa',
  W42: 'pre_oven',
  W44: 'post_solder',
}

const FLOW_NAMES: Record<string, string> = {
  smt_load: 'SMT上板',
  spi: 'SPI检测',
  smt_bind: 'SMT绑料过站',
  smt_bind_t: 'SMT绑料过站T',
  smt_bind_b: 'SMT绑料过站B',
  smt: 'AOI检验',
  smt_t: 'AOI检验—T',
  smt_b: 'AOI检验—B',
  prep: '成型确认',
  dip_load: 'DIP上板',
  plugin: 'DIP插件',
  plugin_bind: 'DIP插件绑料',
  pre_oven: 'DIP-炉前AOI',
  post_oven: 'DIP-炉后AOI',
  ict: 'ICT测试',
  post_solder: '后焊',
  post_solder_bind: '后焊绑料',
  burn: '软件烧录',
  ate: 'ATE测试',
  coating_load: '涂覆上板',
  coating_pre: '涂覆前点胶',
  coating_post: '涂覆后点胶',
  coating: '涂覆QC检验',
  qa: 'QA',
  packing: '包装',
  pallet_pack: '栈板包装',
  assy: '组装绑',
  assy_fct: '组装ATE测试',
  assy_aging: '组装老化',
  assy_pack: '整机包装',
  assy_pallet: '组装栈板包装',
  repair: '返工维修',
  repair_qa: '维修QA',
}
const SCAN_STATIONS = new Set([
  'smt_load',
  'spi',
  'smt_bind',
  'smt_bind_t',
  'smt_bind_b',
  'smt',
  'smt_t',
  'smt_b',
  // prep：成型确认为人工确认，不进扫码台
  'dip_load',
  'plugin',
  'plugin_bind',
  'pre_oven',
  'post_oven',
  'ict',
  'post_solder',
  'post_solder_bind',
  'burn',
  'ate',
  'coating_load',
  'coating_pre',
  'coating_post',
  'coating',
  'qa',
  'packing',
  'pallet_pack',
  'assy',
  'assy_fct',
  'assy_aging',
  'assy_pack',
  'assy_pallet',
  'repair',
  'repair_qa',
])

const BIND_STATIONS = new Set(['smt_bind', 'smt_bind_t', 'smt_bind_b', 'plugin_bind'])
const REPAIR_STATIONS = new Set(['repair', 'repair_qa'])
/** 组装 / 插件 / 后焊：可选手码或绑料（主+副） */
const MAIN_SUB_BIND_STATIONS = new Set(['assy', 'plugin', 'plugin_bind', 'post_solder', 'post_solder_bind'])
const SCAN_BIND_MODE_KEY = 'ems.scanBindMode'
const SCAN_BIND_RULES_KEY = 'ems.scanBindRules'

function normalizeStationCode(code: string) {
  const s = (code || '').trim()
  if (!s) return ''
  const up = s.toUpperCase()
  if (W_TO_PLANT[up]) return W_TO_PLANT[up]
  return s.toLowerCase()
}

function isScanStation(code: string) {
  const plant = normalizeStationCode(code)
  return !!plant && SCAN_STATIONS.has(plant)
}

function isBindStation(code: string) {
  return BIND_STATIONS.has(normalizeStationCode(code))
}

function isRepairStation(code: string) {
  return REPAIR_STATIONS.has(normalizeStationCode(code))
}

function isMainSubBindStationCode(code: string) {
  return MAIN_SUB_BIND_STATIONS.has(normalizeStationCode(code))
}

/** 工序下拉只显示中文名，不带站码 */
function stationOptionLabel(s: { code?: string; name?: string; label?: string }) {
  const name = String(s?.name || '').trim()
  if (name) return name
  const code = String(s?.code || '').trim()
  const plant = normalizeStationCode(code) || code
  if (plant && FLOW_NAMES[plant]) return FLOW_NAMES[plant]
  const lab = String(s?.label || '').trim()
  const sep = lab.indexOf(' · ')
  if (sep >= 0) {
    const right = lab.slice(sep + 3).trim()
    if (right) return right
  }
  return lab || code
}

const barcode = ref('')
const scanPo = ref('')
/** 扫码找单（板码/订单号/工单）；与下方模糊搜并存 */
const orderScanCode = ref('')
const orderScanBusy = ref(false)
const orderScanRef = ref<{ focus?: () => void; input?: HTMLInputElement; $el?: HTMLElement } | null>(null)
let orderScanTimer: ReturnType<typeof setTimeout> | undefined
/** 待做行点选的料号/加工单：已扫列表按此过滤，避免一单多机型共用同一个「已扫」数 */
const focusModel = ref('')
/** 同料多行：订单进度带入的销售行 + 打印数量，本站已扫按打印区间对齐 */
const focusLineKey = ref('')
const focusQty = ref<number | null>(null)
const focusMoNo = ref('')
const materialLot = ref('')
const scanResult = ref<'pass' | 'fail'>('pass')
const scanning = ref(false)
/** 单码连扫队列：枪响立刻入队，不因上一枪接口/刷屏丢码；卡控仍按序打现有过站接口 */
const scanQueue = ref<string[]>([])
let scanPumpActive = false
const SCAN_QUEUE_MAX = 40
const barcodeInputRef = ref<{ focus?: () => void; input?: HTMLInputElement; $el?: HTMLElement } | null>(null)
const focusTimers: number[] = []

/** 订单模糊建议（与订单进度同一套 keyword） */
async function queryScanOrders(q: string, cb: (rows: SrmOrder[]) => void) {
  try {
    const rows = await fetchOrders({
      keyword: (q || '').trim() || undefined,
      page: 1,
      page_size: 20,
      biz_kind: 'processing',
      include_device_stats: false,
    })
    cb(Array.isArray(rows) ? rows : [])
  } catch {
    cb([])
  }
}

function applyScanOrder(po: string, model?: string) {
  const pn = (po || '').trim()
  if (!pn) return
  scanPo.value = pn
  const mc = (model || '').trim()
  if (mc) focusModel.value = mc
  focusMoNo.value = ''
  void loadFlow()
  void resolveScanBindMode()
  focusBarcode()
}

function onPickScanOrder(item: SrmOrder) {
  applyScanOrder(item.purchase_no || '', item.product_goods_no || '')
}

function clearOrderScanTimer() {
  if (orderScanTimer) {
    clearTimeout(orderScanTimer)
    orderScanTimer = undefined
  }
}

function onOrderScanEnter(ev: KeyboardEvent) {
  if (ev.isComposing || ev.key === 'Process') return
  clearOrderScanTimer()
  void resolveOrderByScan()
}

watch(orderScanCode, (v) => {
  clearOrderScanTimer()
  const text = (v || '').trim()
  if (!text || orderScanBusy.value) return
  // 过短不自动认，避免扫板码前几位误认单；短单号请回车
  if (text.length < 6) return
  orderScanTimer = setTimeout(() => {
    if (orderScanBusy.value) return
    if ((orderScanCode.value || '').trim() !== text) return
    void resolveOrderByScan(text)
  }, 450)
})

function pickOrderFromFuzzyRows(code: string, rows: SrmOrder[]): SrmOrder | null {
  const c = String(code || '').trim().toUpperCase()
  if (!c || !rows.length) return null
  const byPo = rows.filter((r) => String(r.purchase_no || '').trim().toUpperCase() === c)
  if (byPo.length === 1) return byPo[0]
  const byWo = rows.filter((r) => String(r.workorder_no || '').trim().toUpperCase() === c)
  if (byWo.length === 1) return byWo[0]
  const byGoods = rows.filter((r) => String(r.product_goods_no || '').trim().toUpperCase() === c)
  if (byGoods.length === 1) return byGoods[0]
  if (rows.length === 1) return rows[0]
  return null
}

async function resolveOrderByScan(forced?: string) {
  if (orderScanBusy.value) return
  const code = String((forced ?? orderScanCode.value) || '').trim()
  if (!code) return
  orderScanBusy.value = true
  try {
    const hit = await lookupOrderByBarcode(code)
    if (hit.ok && (hit.purchase_no || '').trim()) {
      const pn = hit.purchase_no!.trim()
      applyScanOrder(pn, hit.model_code || '')
      orderScanCode.value = ''
      ElMessage.success(hit.message || `已认单 ${pn}`)
      speakScanMessage('认单成功', 'ok')
      return
    }
    // 板码 API 未命中时：用订单模糊接口精确认工单/料号
    const rows = await fetchOrders({
      keyword: code,
      page: 1,
      page_size: 20,
      biz_kind: 'processing',
      include_device_stats: false,
    })
    const fuzzy = pickOrderFromFuzzyRows(code, Array.isArray(rows) ? rows : [])
    if (fuzzy) {
      applyScanOrder(fuzzy.purchase_no || '', fuzzy.product_goods_no || '')
      orderScanCode.value = ''
      ElMessage.success(`已认单 ${fuzzy.purchase_no}`)
      speakScanMessage('认单成功', 'ok')
      return
    }
    ElMessage.error(hit.message || `未找到订单：${code}`)
    speakScanMessage('未找到订单', 'err')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '找单失败')
    speakScanMessage('找单失败', 'err')
  } finally {
    orderScanBusy.value = false
  }
}

/** single=单码过站；bind=主码+副码；unbind=扫副码解绑（组装） */
const scanBindMode = ref<'single' | 'bind' | 'unbind'>('single')
/** 工程工序设定强制；null=旧单未设，可自由切 */
const engForcedScanMode = ref<'single' | 'bind' | null>(null)
const pendingBarcode = ref('')
const pluginBindCount = ref(1)
const pluginSlots = ref<{ rule: string; lot: string }[]>([{ rule: '', lot: '' }])
/** 关键字符锁定：填过且未点「改」则 readonly，连扫不清 */
const pluginRuleLocked = ref<boolean[]>([false])
const pluginLotRefs: Array<{ focus?: () => void; input?: HTMLInputElement; $el?: HTMLElement } | null> = []
const pluginRuleRefs: Array<{ focus?: () => void; input?: HTMLInputElement; $el?: HTMLElement } | null> = []

function isRuleLocked(idx: number) {
  const rule = (pluginSlots.value[idx]?.rule || '').trim()
  return !!rule && !!pluginRuleLocked.value[idx]
}

const allBindRulesFilled = computed(() =>
  pluginSlots.value.every((s) => !!(s.rule || '').trim()),
)

function syncRuleLocks() {
  const n = pluginSlots.value.length
  const cur = pluginRuleLocked.value.slice(0, n)
  while (cur.length < n) {
    const i = cur.length
    cur.push(!!(pluginSlots.value[i]?.rule || '').trim())
  }
  pluginRuleLocked.value = cur
}

function unlockPluginRule(idx: number) {
  const next = [...pluginRuleLocked.value]
  next[idx] = false
  pluginRuleLocked.value = next
  focusPluginRule(idx)
}

function rulesStorageKey(st: string, po: string) {
  return `${SCAN_BIND_RULES_KEY}.${normalizeStationCode(st) || st}.${(po || '').trim().toUpperCase()}`
}

function persistBindRules() {
  const po = (scanPo.value || focusQ.value || '').trim()
  if (!po || !isMainSubBindStationCode(station.value)) return
  const rules = pluginSlots.value.map((s) => (s.rule || '').trim())
  try {
    localStorage.setItem(rulesStorageKey(station.value, po), JSON.stringify(rules))
  } catch {
    /* ignore */
  }
  // 凡有内容即锁定；已点「改」解锁的保持 false，直到再次回车确认
  pluginRuleLocked.value = pluginSlots.value.map((s, i) => {
    const has = !!(s.rule || '').trim()
    if (!has) return false
    return pluginRuleLocked.value[i] !== false
  })
}

function restoreBindRules() {
  const po = (scanPo.value || focusQ.value || '').trim()
  if (!po || !isMainSubBindStationCode(station.value)) return
  try {
    const raw = localStorage.getItem(rulesStorageKey(station.value, po))
    if (!raw) return
    const parsed = JSON.parse(raw) as unknown
    if (!Array.isArray(parsed) || !parsed.length) return
    const cleaned = parsed.map((x) => String(x || '').trim())
    if (!cleaned.some(Boolean)) return
    pluginBindCount.value = Math.max(1, Math.min(20, cleaned.length))
    pluginSlots.value = cleaned.map((rule) => ({ rule, lot: '' }))
    pluginRuleLocked.value = cleaned.map((r) => !!r)
  } catch {
    /* ignore */
  }
}

const BIND_MODE_STATION_LAST = '__LAST__'
let bindModeResolveSeq = 0
let bindModeResolveTimer: ReturnType<typeof setTimeout> | undefined

function bindModeStorageKey(st: string, po: string) {
  return `${SCAN_BIND_MODE_KEY}.${normalizeStationCode(st) || st}.${(po || '').trim().toUpperCase()}`
}

function readStoredBindMode(st: string, po: string): 'single' | 'bind' | null {
  if (!(po || '').trim()) return null
  try {
    const v = localStorage.getItem(bindModeStorageKey(st, po))
    if (v === 'single' || v === 'bind') return v
  } catch {
    /* ignore */
  }
  return null
}

function writeStoredBindMode(st: string, po: string, mode: 'single' | 'bind') {
  try {
    // 工位级偏好：无订单时点「绑料」也要记住，避免稍后认单/异步结果闪回单码
    localStorage.setItem(bindModeStorageKey(st, BIND_MODE_STATION_LAST), mode)
    const pn = (po || '').trim()
    if (pn) localStorage.setItem(bindModeStorageKey(st, pn), mode)
  } catch {
    /* ignore */
  }
}

async function resolveScanBindMode() {
  const seq = ++bindModeResolveSeq
  if (!isMainSubBindStationCode(station.value)) {
    scanBindMode.value = 'single'
    engForcedScanMode.value = null
    return
  }
  // 解绑为组装显式模式，不被订单历史/异步认单打回；离开组装则退出解绑
  if (scanBindMode.value === 'unbind') {
    if (normalizeStationCode(station.value) === 'assy') return
    scanBindMode.value = 'single'
  }
  const po = (scanPo.value || focusQ.value || '').trim()
  const mc = (focusModel.value || '').trim()
  // 工程工序强制优先于本地记忆
  if (po) {
    try {
      const st = normalizeStationCode(station.value) || station.value
      const out = await fetchRequiredScanMode({
        purchase_no: po,
        station: st,
        model_code: mc || undefined,
      })
      if (seq !== bindModeResolveSeq) return
      if (out.forced && (out.mode === 'single' || out.mode === 'bind')) {
        engForcedScanMode.value = out.mode
        if (scanBindMode.value !== 'unbind') {
          scanBindMode.value = out.mode
          if (out.mode === 'bind') restoreBindRules()
          else cancelPluginBind()
        }
        return
      }
    } catch {
      if (seq !== bindModeResolveSeq) return
    }
  }
  engForcedScanMode.value = null
  const stored = readStoredBindMode(station.value, po)
  const stationLast = readStoredBindMode(station.value, BIND_MODE_STATION_LAST)
  let next: 'single' | 'bind'
  if (stored) {
    next = stored
  } else if (!po) {
    // 无订单时不要把已切的绑料打回单码（连扫/清输入会触发）
    next =
      scanBindMode.value === 'bind' || stationLast === 'bind' ? 'bind' : 'single'
  } else {
    // 该订单本站曾有绑料记录 → 默认绑料；否则跟工位上次选择，再默认单码
    try {
      const st = normalizeStationCode(station.value) || station.value
      const out = await fetchBindRecords({ purchase_no: po, station: st, limit: 1 })
      if (seq !== bindModeResolveSeq) return
      if ((out.items || []).length > 0) next = 'bind'
      else if (stationLast === 'bind' || scanBindMode.value === 'bind') next = 'bind'
      else next = 'single'
    } catch {
      if (seq !== bindModeResolveSeq) return
      next =
        scanBindMode.value === 'bind' || stationLast === 'bind' ? 'bind' : 'single'
    }
  }
  if (seq !== bindModeResolveSeq) return
  // 主码已锁、正在扫副码：禁止被异步认单结果闪回单码（面板会整块消失）
  if (
    next === 'single' &&
    scanBindMode.value === 'bind' &&
    (pendingBarcode.value.trim() || pluginSlots.value.some((s) => !!(s.lot || '').trim()))
  ) {
    return
  }
  scanBindMode.value = next
  if (next === 'bind') restoreBindRules()
}

function scheduleResolveScanBindMode(delayMs = 280) {
  if (bindModeResolveTimer) clearTimeout(bindModeResolveTimer)
  bindModeResolveTimer = setTimeout(() => {
    bindModeResolveTimer = undefined
    void resolveScanBindMode()
  }, delayMs)
}

function setScanBindMode(mode: 'single' | 'bind' | 'unbind') {
  if (
    (mode === 'single' || mode === 'bind') &&
    engForcedScanMode.value &&
    engForcedScanMode.value !== mode
  ) {
    ElMessage.warning(
      `工程已设定本站须${engForcedScanMode.value === 'bind' ? '绑料' : '单码'}过站，不可切换`,
    )
    return
  }
  scanBindMode.value = mode
  if (mode === 'single' || mode === 'bind') {
    writeStoredBindMode(station.value, scanPo.value || focusQ.value, mode)
  }
  if (mode === 'bind') {
    restoreBindRules()
    syncPluginSlots()
  } else {
    cancelPluginBind()
  }
  ElMessage.info(
    mode === 'unbind'
      ? '解绑模式：扫副码只解该副码，可再绑任意主码'
      : mode === 'bind'
        ? '绑料模式：主码 + 副码'
        : '单码模式：扫板码直接过站',
  )
  focusBarcode()
}

function emptyPluginSlot() {
  return { rule: '', lot: '' }
}

function clearFocusTimers() {
  while (focusTimers.length) window.clearTimeout(focusTimers.pop())
}

function focusBarcodeOnce() {
  const inst = barcodeInputRef.value
  inst?.focus?.()
  const native = inst?.input || (inst?.$el?.querySelector?.('input') as HTMLInputElement | null | undefined)
  native?.focus()
}

function focusBarcode() {
  clearFocusTimers()
  void nextTick(() => {
    focusBarcodeOnce()
    for (const ms of [30, 120, 280]) focusTimers.push(window.setTimeout(focusBarcodeOnce, ms))
  })
}
const waiting = ref<Array<{ barcode: string; purchase_no: string; model_code: string; mo_no?: string; wait_qty?: number; so_id?: number | null; hint?: string }>>([])
/** 选单后展开的本站未过站板码（不进连扫热刷新） */
const pendingBoards = ref<
  Array<{ barcode: string; purchase_no: string; model_code: string; mo_no?: string; wait_qty?: number; so_id?: number | null }>
>([])
const pendingLoading = ref(false)
const pendingExporting = ref(false)
const pendingPo = ref('')
const pendingActive = computed(() => !!(pendingPo.value && (scanPo.value || focusQ.value)))
/** 右上角只显示本单真实数量；绝不拿「列表最多200条」冒充订单/已扫 */
const heroStationDone = ref<number | null>(null)
const heroOrderQty = ref<number | null>(null)
const HERO_STORE_PREFIX = 'ems.stationHero.'

function normModelKey(v: string) {
  return String(v || '')
    .trim()
    .toUpperCase()
    .replace(/\s+/g, '')
}

function heroStoreKey(po = '', model = '', lineKey = '', qty: number | null = null) {
  const st = (station.value || '').trim().toLowerCase()
  const p = String(po || '').trim().toUpperCase()
  const m = normModelKey(model || focusModel.value)
  const lk = String(lineKey || focusLineKey.value || '').trim()
  const qn =
    qty != null && qty > 0
      ? String(qty)
      : focusQty.value != null && focusQty.value > 0
        ? String(focusQty.value)
        : ''
  // 同料多行必须带 line/qty，禁止 234/729 共用一个「已扫」缓存
  return `${HERO_STORE_PREFIX}${st}|${p}|${m}|${lk}|${qn}`
}

function saveHeroStats(po: string, qty: number | null, done: number | null, model = '') {
  try {
    const mc = String(model || focusModel.value || '').trim()
    sessionStorage.setItem(
      heroStoreKey(po, mc, focusLineKey.value, qty),
      JSON.stringify({
        po,
        model: mc,
        line_key: focusLineKey.value.trim() || '',
        qty,
        done,
        at: Date.now(),
      }),
    )
  } catch {
    /* ignore */
  }
}

function restoreHeroStats(
  poHint = '',
  modelHint = '',
): { po: string; model: string; qty: number | null; done: number | null } | null {
  try {
    const raw = sessionStorage.getItem(
      heroStoreKey(poHint, modelHint || focusModel.value, focusLineKey.value, focusQty.value),
    )
    if (!raw) return null
    const data = JSON.parse(raw) as {
      po?: string
      model?: string
      line_key?: string
      qty?: number | null
      done?: number | null
    }
    const po = String(data.po || '').trim()
    if (!po) return null
    const cachedLk = String(data.line_key || '').trim()
    const wantLk = focusLineKey.value.trim()
    if (wantLk && cachedLk && wantLk !== cachedLk) return null
    const cachedQty =
      data.qty == null || Number.isNaN(Number(data.qty)) ? null : Number(data.qty)
    if (
      focusQty.value != null &&
      focusQty.value > 0 &&
      cachedQty != null &&
      Math.abs(cachedQty - focusQty.value) > 0.5
    ) {
      return null
    }
    return {
      po,
      model: String(data.model || '').trim(),
      qty: cachedQty,
      done: data.done == null || Number.isNaN(Number(data.done)) ? null : Number(data.done),
    }
  } catch {
    return null
  }
}
const recent = ref<
  Array<{
    barcode: string
    purchase_no: string
    model_code: string
    operator: string
    scanned_at: string
    result?: string
    result_label?: string
    repair_id?: number | null
  }>
>([])
const matBanner = ref<{
  issued: number
  qty: number
  locked: boolean
  pickOk: boolean
  pickLabel: string
  pickPath: string
} | null>(null)

async function loadMatBanner() {
  const key = (focusQ.value || scanPo.value || '').trim()
  if (!key) {
    matBanner.value = null
    return
  }
  try {
    const list = await fetchMos({ q: key, page_size: 8 })
    const mos = (list.items || []).filter(
      (m) => m?.id && !['void', 'closed', 'fg_done'].includes(String(m.status || '')),
    )
    if (!mos.length) {
      matBanner.value = null
      return
    }
    // 同销售单多加工单：找第一张「领料卡点未满足」的；线边已够/已领齐不算未领
    let chosen = mos[0]
    let fusion = await fetchMoFusion(chosen.id)
    let pickOk =
      fusion.material.pick_ok === true ||
      (fusion.material.pick_ok == null && Number(fusion.material.issued_sets || 0) > 0)
    if (pickOk) {
      for (const mo of mos.slice(1, 5)) {
        const fus = await fetchMoFusion(mo.id)
        const ok =
          fus.material.pick_ok === true ||
          (fus.material.pick_ok == null && Number(fus.material.issued_sets || 0) > 0)
        if (!ok) {
          chosen = mo
          fusion = fus
          pickOk = false
          break
        }
      }
    }
    const issued = Number(fusion.material.issued_sets || 0)
    const pickLabel = String(fusion.material.pick_label || (pickOk ? '已领' : '领料'))
    const parts = [`mo_id=${chosen.id}`]
    if (chosen.source_so_id) parts.push(`so_id=${chosen.source_so_id}`)
    if (chosen.mo_no) parts.push(`q=${encodeURIComponent(chosen.mo_no)}`)
    const ordersPath = `/production/orders?${parts.join('&')}`
    const draftMat = (fusion.material.docs || []).find(
      (d) => d.kind === 'issue' && (d.status === 'draft' || d.status === 'confirmed'),
    )
    const pickParts = draftMat?.id
      ? [
          `id=${draftMat.id}`,
          chosen.source_so_id ? `so_id=${chosen.source_so_id}` : '',
          chosen.mo_no ? `q=${encodeURIComponent(chosen.mo_no)}` : '',
        ].filter(Boolean)
      : []
    matBanner.value = {
      issued,
      qty: Number(fusion.material.qty || chosen.qty || 0),
      locked: Boolean(fusion.material.lock),
      pickOk,
      pickLabel,
      pickPath:
        !pickOk && pickParts.length
          ? `/warehouse/material?${pickParts.join('&')}`
          : ordersPath,
    }
  } catch {
    matBanner.value = null
  }
}

const flowMode = computed(() => !!FLOW_NAMES[station.value] || isScanStation(station.value))
const needBind = computed(() => isBindStation(station.value))
const isRepair = computed(() => isRepairStation(station.value))
const isAssyStation = computed(() => normalizeStationCode(station.value) === 'assy')
const isMainSubBindStation = computed(() => isMainSubBindStationCode(station.value))
/** 组装 / 插件 / 后焊：仅绑料模式启用主码+副码面板 */
const pluginBindActive = computed(
  () => isMainSubBindStation.value && scanBindMode.value === 'bind',
)
/** 组装：扫副码解绑 */
const unbindActive = computed(
  () => isAssyStation.value && scanBindMode.value === 'unbind',
)
const pluginBindPending = computed(() => pluginBindActive.value && !!pendingBarcode.value.trim())
const bindSlotMax = computed(() => 20)
const pluginBindPlaceholder = computed(() => {
  if (unbindActive.value) return '扫副码回车解绑'
  if (pluginBindPending.value) return `已锁定 ${pendingBarcode.value}`
  if (pluginBindActive.value) return '直接扫主码（主码无需关键字符）'
  if (needBind.value) return '再扫板码，回车过站'
  return '扫板码，回车过站'
})
/** W40：专用返工维修台（待修列表 + 扫码开工 + 留档） */
const isW40RepairDesk = computed(() => station.value.toUpperCase() === 'W40')
const isSmtFaceStation = computed(() => station.value === 'smt_t' || station.value === 'smt_b')
const smtFaceSide = computed<'T' | 'B'>(() => (station.value === 'smt_b' ? 'B' : 'T'))
const machineBoardsOpen = ref(false)
const machineBoardsLoading = ref(false)
const machineBoards = ref<OrderBoardSummary | null>(null)
const machineBoardsKeyword = ref('')
const machineBoardsFilter = ref('')
const routeRepairBarcode = computed(() => String(route.query.barcode || '').trim())
/** 可选：smt / dip / test / assy，来自维修菜单或 ?segment= */
const routeRepairSegment = computed(() => String(route.query.segment || '').trim().toLowerCase())
const focusQ = computed(() => String(route.query.q || '').trim())

function cancelPluginBind() {
  pendingBarcode.value = ''
  // 取消主码：清副码，保留关键字符与锁定状态
  pluginSlots.value = pluginSlots.value.map((s) => ({ rule: s.rule, lot: '' }))
  persistBindRules()
  focusBarcode()
}

/** 校验单条：关键字符须出现在副码中 + 本批不重复 */
function validatePluginLot(idx: number): string | null {
  const slot = pluginSlots.value[idx]
  const rule = (slot?.rule || '').trim()
  const s = (slot?.lot || '').trim()
  if (!rule) return '请先填关键字符'
  if (/\s/.test(rule)) return '关键字符不能含空格'
  if (!s) return '请扫副码'
  if (!s.includes(rule)) return '不一致'
  const dupIdx = pluginSlots.value.findIndex((x, i) => i !== idx && (x.lot || '').trim() === s)
  if (dupIdx >= 0) return `与副码 ${dupIdx + 1} 重复`
  return null
}

function syncPluginSlots() {
  const max = bindSlotMax.value
  const n = Math.max(1, Math.min(max, Number(pluginBindCount.value) || 1))
  pluginBindCount.value = n
  const cur = pluginSlots.value
  if (cur.length === n) {
    syncRuleLocks()
    return
  }
  if (cur.length < n) {
    pluginSlots.value = [
      ...cur,
      ...Array.from({ length: n - cur.length }, () => emptyPluginSlot()),
    ]
  } else {
    pluginSlots.value = cur.slice(0, n)
  }
  syncRuleLocks()
}

function addPluginSlot() {
  if (pluginSlots.value.length >= bindSlotMax.value) return
  pluginBindCount.value = pluginSlots.value.length + 1
  pluginSlots.value.push(emptyPluginSlot())
  syncRuleLocks()
}

function removePluginSlot(idx: number) {
  if (pluginSlots.value.length <= 1) return
  pluginSlots.value.splice(idx, 1)
  pluginRuleLocked.value.splice(idx, 1)
  pluginBindCount.value = pluginSlots.value.length
  persistBindRules()
}

function setPluginLotRef(el: unknown, idx: number) {
  pluginLotRefs[idx] = (el as { focus?: () => void; input?: HTMLInputElement; $el?: HTMLElement } | null) || null
}

function setPluginRuleRef(el: unknown, idx: number) {
  pluginRuleRefs[idx] = (el as { focus?: () => void; input?: HTMLInputElement; $el?: HTMLElement } | null) || null
}

function focusPluginLot(idx: number) {
  void nextTick(() => {
    const inst = pluginLotRefs[idx]
    inst?.focus?.()
    const native = inst?.input || (inst?.$el?.querySelector?.('input') as HTMLInputElement | null | undefined)
    native?.focus?.()
    native?.select?.()
  })
}

function focusPluginRule(idx: number) {
  void nextTick(() => {
    const inst = pluginRuleRefs[idx]
    inst?.focus?.()
    const native = inst?.input || (inst?.$el?.querySelector?.('input') as HTMLInputElement | null | undefined)
    native?.focus?.()
    native?.select?.()
  })
}

/** 跳到该行：无关键字符先填关键字符，否则扫副码 */
function focusBindRow(idx: number) {
  const rule = (pluginSlots.value[idx]?.rule || '').trim()
  if (!rule) focusPluginRule(idx)
  else focusPluginLot(idx)
}

function onPluginRuleEnter(idx: number) {
  const rule = (pluginSlots.value[idx]?.rule || '').trim()
  if (!rule) {
    ElMessage.warning('请先填关键字符')
    focusPluginRule(idx)
    return
  }
  if (/\s/.test(pluginSlots.value[idx]?.rule || '')) {
    ElMessage.warning('关键字符不能含空格')
    focusPluginRule(idx)
    return
  }
  const next = [...pluginRuleLocked.value]
  next[idx] = true
  pluginRuleLocked.value = next
  persistBindRules()
  if (pendingBarcode.value.trim()) focusPluginLot(idx)
  else if (idx < pluginSlots.value.length - 1 && !(pluginSlots.value[idx + 1]?.rule || '').trim()) {
    focusPluginRule(idx + 1)
  } else {
    focusBarcode()
  }
}

async function onPluginLotEnter(idx: number) {
  const err = validatePluginLot(idx)
  if (err) {
    ElMessage.warning(err)
    if (err === '不一致') speakScanMessage('不一致', 'err')
    else if (/重复|已绑/.test(err)) speakScanMessage(err, 'err')
    const slot = pluginSlots.value[idx]
    if (slot && (err === '不一致' || /重复|已绑/.test(err))) slot.lot = ''
    focusPluginLot(idx)
    return
  }
  const lot = (pluginSlots.value[idx]?.lot || '').trim()
  const rule = (pluginSlots.value[idx]?.rule || '').trim()
  if (scanning.value) return
  scanning.value = true
  try {
    const chk = await checkBindSubBarcode({
      station: station.value as ProcessStation,
      barcode: lot,
      rule,
      purchase_no: scanPo.value.trim(),
      main_barcode: pendingBarcode.value.trim(),
    })
    if (chk.status === 'blocked' || chk.status === 'already_scanned') {
      const msg = chk.message || '副码不能过站'
      ElMessage.error(msg)
      speakScanMessage(/不一致/.test(msg) ? '不一致' : '失败', 'err')
      const slot = pluginSlots.value[idx]
      if (slot) slot.lot = ''
      focusPluginLot(idx)
      return
    }
    // 每个副码 PASS 语音；齐套后再过主码
    speakScanMessage('通过', 'ok')
    ElMessage.success(`副码 ${idx + 1} pass`)
  } catch (e) {
    const msg = e instanceof Error ? e.message : '副码校验失败'
    ElMessage.error(msg)
    speakScanMessage('失败', 'err')
    const slot = pluginSlots.value[idx]
    if (slot) slot.lot = ''
    focusPluginLot(idx)
    return
  } finally {
    scanning.value = false
  }
  if (idx < pluginSlots.value.length - 1) {
    focusBindRow(idx + 1)
    return
  }
  void submitPluginBind()
}
const waitingShown = computed(() => {
  const k = focusQ.value.toLowerCase()
  if (!k) return waiting.value
  return waiting.value.filter((r) =>
    [r.purchase_no, r.mo_no, r.model_code, r.barcode].some((x) => String(x || '').toLowerCase().includes(k)),
  )
})
const waitingPanelRows = computed(() => {
  if (pendingActive.value) return pendingBoards.value
  return waitingShown.value
})

async function loadPendingBoards(opts?: { force?: boolean }) {
  if (!flowMode.value || !isScanStation(station.value)) {
    pendingBoards.value = []
    pendingPo.value = ''
    return
  }
  const po = (scanPo.value || focusQ.value || '').trim()
  if (!po) {
    pendingBoards.value = []
    pendingPo.value = ''
    return
  }
  // 同单已加载且非强制：不重复打接口（连扫绝不进这里）
  if (!opts?.force && pendingPo.value === po && !pendingLoading.value) return
  pendingLoading.value = true
  pendingPo.value = po
  try {
    syncLineBindingFromEntry()
    const lineKey = focusLineKey.value.trim() || String(route.query.line_key || '').trim()
    const lineQtyRaw =
      focusQty.value ??
      heroOrderQty.value ??
      Number(route.query.qty ?? route.query.batch_pur_qty)
    const lineQty =
      lineQtyRaw != null && Number(lineQtyRaw) > 0 ? Number(lineQtyRaw) : null
    const data = await fetchPendingBarcodes(station.value, {
      purchase_no: po,
      model_code: focusModel.value.trim() || undefined,
      ...(lineKey ? { line_key: lineKey } : {}),
      ...(lineQty != null ? { batch_pur_qty: lineQty } : {}),
      limit: 5000,
    })
    pendingBoards.value = data.items || []
  } catch (e) {
    pendingBoards.value = []
    // 404=旧 shop 未加载该路由：静默，不挡连扫；其它错误才提示
    const status = e && typeof e === 'object' && 'status' in e ? Number((e as { status?: number }).status) : 0
    if (status !== 404) {
      ElMessage.error(e instanceof Error ? e.message : '加载待过板码失败')
    }
  } finally {
    pendingLoading.value = false
  }
}

function removePendingBarcodeLocal(code: string) {
  const c = (code || '').trim()
  if (!c || !pendingBoards.value.length) return
  pendingBoards.value = pendingBoards.value.filter((r) => (r.barcode || '').trim() !== c)
}

function triggerBlobDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.rel = 'noopener'
  a.style.display = 'none'
  document.body.appendChild(a)
  a.click()
  window.setTimeout(() => {
    a.remove()
    URL.revokeObjectURL(url)
  }, 1500)
}

async function exportPendingBoards() {
  const po = (scanPo.value || focusQ.value || '').trim()
  if (!po) {
    ElMessage.warning('请先填订单号或点左侧待做选单，再导出待过板码')
    return
  }
  pendingExporting.value = true
  try {
    // 服务端生成明细文件；不阻塞扫码输入框
    const { blob, filename } = await exportPendingBarcodesExcel(station.value, {
      purchase_no: po,
      model_code: focusModel.value.trim() || undefined,
      limit: 20000,
    })
    triggerBlobDownload(blob, filename)
    // 同步刷新左侧明细（失败不影响已下载的文件）
    void loadPendingBoards({ force: true })
    ElMessage.success('已导出待过板码明细')
    focusBarcode()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导出失败')
    focusBarcode()
  } finally {
    pendingExporting.value = false
  }
}

function pickWaiting(row: {
  purchase_no?: string
  mo_no?: string
  model_code?: string
  barcode?: string
  so_id?: number | null
  wait_qty?: number
  qty?: number
  batch_pur_qty?: number
  line_key?: string
}) {
  const po = (row.purchase_no || '').trim()
  if (po) scanPo.value = po
  focusModel.value = String(row.model_code || '').trim()
  focusMoNo.value = String(row.mo_no || '').trim()
  const lk = String(row.line_key || '').trim()
  if (lk) focusLineKey.value = lk
  const qn = Number(row.batch_pur_qty ?? row.qty ?? 0)
  if (Number.isFinite(qn) && qn > 0) {
    focusQty.value = qn
    heroOrderQty.value = qn
  }
  if ((row.barcode || '').trim()) barcode.value = row.barcode!.trim()
  if (row.so_id && !routeSoId.value) {
    void router.replace({
      query: {
        ...route.query,
        so_id: String(row.so_id),
        ...(po ? { q: po } : {}),
        ...(lk ? { line_key: lk } : {}),
        ...(qn > 0 ? { qty: String(qn), batch_pur_qty: String(qn) } : {}),
      },
    })
  }
  focusBarcode()
  // 选单后再展开本单待过板码；不阻塞扫码焦点
  if (po) {
    void loadPendingBoards({ force: true })
    void loadOrderHeroStats()
    if (flowMode.value) void loadRecentPanel().catch(() => undefined)
  }
  ElMessage.info(
    (row.barcode || '').trim()
      ? `已带入板码，回车过站`
      : `已选 ${row.mo_no || po || '本单'}${focusModel.value ? ' · ' + focusModel.value : ''}${
          focusQty.value ? ' · 本行 ' + focusQty.value : ''
        }，扫实物板码后回车过站`,
  )
}
const recentShown = computed(() => {
  const k = (focusQ.value || scanPo.value || '').trim().toLowerCase()
  const model = focusModel.value.trim().toLowerCase()
  let rows = recent.value
  if (k) {
    rows = rows.filter((r) => String(r.purchase_no || '').toLowerCase().includes(k))
  }
  // 点了待做某一料号：只显示该机型已扫，不再整单混在一起
  if (model) {
    rows = rows.filter((r) => String(r.model_code || '').toLowerCase() === model)
  }
  return rows
})

function recentRowClass({ row }: { row: { result?: string; repair_status?: string } }) {
  if (row?.result !== 'fail') return ''
  if (row.repair_status === 'closed') return 'is-fail-row'
  return 'is-fail-row is-clickable'
}

/** 不良站 → 对应维修菜单 */
function repairDeskPath(failStation?: string, opts?: { q?: string; barcode?: string }) {
  const st = String(failStation || station.value || '')
    .trim()
    .toUpperCase()
  let seg = 'dip'
  const n = st.startsWith('W') && /^\d+$/.test(st.slice(1)) ? Number(st.slice(1)) : NaN
  if (['SMT', 'PREP'].includes(st) || (!Number.isNaN(n) && (n <= 7 || [30, 31, 34, 35].includes(n)))) {
    seg = 'smt'
  } else if (
    ['ICT', 'ATE', 'BURN', 'ASSY_FCT'].includes(st) ||
    (!Number.isNaN(n) && [13, 15, 16, 24].includes(n))
  ) {
    seg = 'test'
  } else if (
    ['PLUGIN', 'PRE_OVEN', 'POST_SOLDER'].includes(st) ||
    (!Number.isNaN(n) && (n <= 14 || [36, 38, 39, 42, 44].includes(n)))
  ) {
    seg = 'dip'
  } else if (st && st !== 'W40' && st !== 'W41') {
    seg = 'assy'
  }
  const params = new URLSearchParams()
  if (opts?.q) params.set('q', opts.q)
  if (opts?.barcode) params.set('barcode', opts.barcode)
  const qs = params.toString()
  return `/production/repairs/${seg}${qs ? `?${qs}` : ''}`
}

function onRecentRowClick(row: {
  result?: string
  repair_status?: string
  barcode?: string
  purchase_no?: string
  repair_id?: number | null
}) {
  if (row?.result !== 'fail') return
  if (row.repair_status === 'closed') {
    ElMessage.info('该维修单已关闭')
    return
  }
  const code = (row.barcode || '').trim()
  const po = (row.purchase_no || scanPo.value || focusQ.value || '').trim()
  void router.push(repairDeskPath(station.value, { q: po, barcode: code }))
}
const pageTitle = computed(() => {
  const st = station.value
  if (isAssyStation.value) return '组装'
  if (FLOW_NAMES[st]) return FLOW_NAMES[st]
  const hit = options.value.find((s) => s.code === st || String(s.code).toUpperCase() === st.toUpperCase())
  return hit?.name || st || '工序'
})
const flowHint = computed(() => {
  if (isW40RepairDesk.value)
    return '返工维修台：看全部待修板，扫码认板开始修；修好必填不良现象、位号、怎么修好，再去维修QA。'
  if (isRepair.value) return '维修QA：扫板码关维修单后回原站重测。'
  if (isMainSubBindStation.value) {
    if (scanBindMode.value === 'unbind') {
      return `${pageTitle.value}·解绑：扫副码只解该条；同主码其它副码保留；解后可再绑任意主码。`
    }
    if (engForcedScanMode.value === 'bind' || scanBindMode.value === 'bind') {
      return engForcedScanMode.value === 'bind'
        ? `${pageTitle.value}·工程强制绑料：主码+副码齐套过站。`
        : `${pageTitle.value}·绑料：主码直接扫；副码填关键字符后扫入，齐套绑定过站。本单模式会记住。`
    }
    if (engForcedScanMode.value === 'single') {
      return `${pageTitle.value}·工程强制单码：扫板码直接过站。`
    }
    return `${pageTitle.value}·单码：扫板码直接过站。可切「绑料」做主码+副码；本单模式会记住。`
  }
  if (needBind.value) return '绑料站：先扫物料批次，再扫板码过站。'
  if (station.value === 'smt_t' || station.value === 'smt_b')
    return 'SMT AOI 面扫：机台已过的板不必再扫；漏扫/未挂单板用手工补差，与机台按板码去重合并。'
  if (station.value === 'prep' || station.value === 'W01')
    return '成型不支持扫码：请回订单进度，在「成型」列点标签确认完成/未完成。'
  if (isScanStation(station.value)) return '扫板码就过这一站。不合格可选「不良→维修」。须按工艺顺序过站。'
  return '在制加工单。点右边按钮记当前卡住的工序。'
})

async function reloadMachineBoards() {
  const po = (scanPo.value || focusQ.value || '').trim()
  if (!po) {
    machineBoards.value = null
    return
  }
  machineBoardsLoading.value = true
  try {
    machineBoards.value = await fetchOrderBoards(po, '', machineBoardsKeyword.value.trim(), {
      result: machineBoardsFilter.value || undefined,
      side: smtFaceSide.value,
      includeItems: true,
      limit: 500,
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载机台明细失败')
  } finally {
    machineBoardsLoading.value = false
  }
}

async function openMachineBoards() {
  const po = (scanPo.value || focusQ.value || '').trim()
  if (!po) {
    ElMessage.warning('请先填写订单号')
    return
  }
  machineBoardsKeyword.value = ''
  machineBoardsFilter.value = 'PASS'
  machineBoardsOpen.value = true
  await reloadMachineBoards()
}

async function onSearch() {
  await syncRouteFromInput()
  if (q.value.trim()) scanPo.value = q.value.trim()
  await load()
  await loadFlow()
  await loadMatBanner()
}

async function onClearSearch() {
  q.value = ''
  await syncRouteFromInput()
  await load()
  await loadFlow()
  await loadMatBanner()
}

async function load() {
  await ensureInitialSeed()
  loading.value = true
  try {
    const [boardRes, recRes] = await Promise.all([
      fetchStationBoard(q.value, station.value),
      fetchStations(q.value, station.value),
    ])
    board.value = boardRes.items || []
    rows.value = recRes.items || []
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '查询失败')
  } finally {
    loading.value = false
  }
}

function openCreate(row?: StationBoardRow) {
  if (row?.stuck === '领料') {
    const query: Record<string, string> = {}
    if (row.mo_no) query.q = row.mo_no
    if (routeSoId.value) query.so_id = String(routeSoId.value)
    router.push({ path: '/warehouse/material', query })
    return
  }
  if (row) {
    form.mo_no = row.mo_no
    form.station = row.next_station || 'W01'
    form.qty = row.qty || 1
    form.result = 'pass'
    form.fail_qty = 0
    form.lot_no = ''
    form.fixture_no = ''
    form.remark = ''
  } else {
    form.mo_no = q.value
    if (station.value) form.station = station.value
  }
  open.value = true
}

async function onSave() {
  saving.value = true
  try {
    await createStation({ ...form })
    ElMessage.success('已录入')
    open.value = false
    q.value = form.mo_no
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '录入失败')
  } finally {
    saving.value = false
  }
}

function onExport() {
  if (!board.value.length && !rows.value.length) {
    ElMessage.warning('没有可导出的数据')
    return
  }
  if (board.value.length) {
    downloadExcel(
      '工序在制',
      ['加工单', '订单', '料号', '品名', '加工数', '已领', '已入', '状态', '卡在'],
      board.value.map((r) => [
        r.mo_no,
        r.so_no,
        r.material_code,
        r.material_name,
        r.qty,
        r.issued_sets,
        r.fg_qty,
        r.status_name,
        r.stuck || r.action,
      ]),
    )
    return
  }
  downloadExcel(
    '工序记录',
    ['时间', '订单', '加工单', '料号', '工序', '结果', '数量', '不合格', '批次', '夹具', '操作人', '备注'],
    rows.value.map((r) => [
      r.created_at,
      r.so_no,
      r.mo_no,
      r.material_code,
      r.station_name,
      r.result_name,
      r.qty,
      r.fail_qty,
      r.lot_no,
      r.fixture_no,
      r.operator,
      r.remark,
    ]),
  )
}

async function onTrace() {
  if (!q.value.trim()) {
    ElMessage.warning('请输入订单号、加工单号或料号')
    return
  }
  try {
    traceItems.value = (await traceStations(q.value.trim())).items || []
    await load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '追溯失败')
  }
}

/** 每次拉「已扫」前从 URL/进站缓存重读本行，避免 keep-alive 残留上一行 */
function syncLineBindingFromEntry() {
  let entry: {
    line_key?: string
    qty?: number
    model?: string
    purchase_no?: string
    q?: string
  } | null = null
  try {
    const raw = sessionStorage.getItem(STATION_ENTRY_CACHE_KEY)
    if (raw) entry = JSON.parse(raw) as typeof entry
  } catch {
    entry = null
  }
  const lk = String(route.query.line_key || entry?.line_key || '').trim()
  if (lk) focusLineKey.value = lk
  const qtyRaw = route.query.qty ?? route.query.batch_pur_qty ?? entry?.qty
  const qtyN = Number(qtyRaw)
  if (Number.isFinite(qtyN) && qtyN > 0) {
    focusQty.value = qtyN
    heroOrderQty.value = qtyN
  }
  const mc = String(route.query.model || route.query.model_code || entry?.model || '').trim()
  if (mc && !focusModel.value.trim()) focusModel.value = mc
  const po = String(
    route.query.q || route.query.purchase_no || entry?.q || entry?.purchase_no || '',
  ).trim()
  if (po && !scanPo.value.trim()) scanPo.value = po
}

async function loadOrderHeroStats() {
  if (!flowMode.value || !isScanStation(station.value)) return
  syncLineBindingFromEntry()
  let po = (scanPo.value || focusQ.value || '').trim()
  let model = focusModel.value.trim()
  // 刷新后 URL/输入框可能丢订单号：用本站上次记住的单，避免右上角掉回「列表200」
  if (!po) {
    const cached = restoreHeroStats('', model)
    if (cached?.po) {
      po = cached.po
      if (!scanPo.value.trim()) scanPo.value = cached.po
      if (cached.model && !focusModel.value.trim()) focusModel.value = cached.model
      model = focusModel.value.trim() || cached.model
      if (cached.qty != null && focusQty.value == null) {
        focusQty.value = cached.qty
        heroOrderQty.value = cached.qty
      }
      // 有本行绑定则禁止用旧缓存已扫（否则 234 行会闪出 729 的 383）
      if (cached.done != null && !focusLineKey.value.trim() && focusQty.value == null) {
        heroStationDone.value = cached.done
      }
    } else {
      return
    }
  }
  try {
    const mos = await fetchMos({ q: po, limit: 80 })
    const items = (mos.items || []).filter((m) => {
      const so = String(m.source_so_no || '').trim().toUpperCase()
      const poU = po.toUpperCase()
      return so === poU || so.includes(poU) || poU.includes(so)
    })
    const modelKeys = [
      ...new Set(
        items
          .map((m) => normModelKey(m.material_code || ''))
          .filter(Boolean),
      ),
    ]
    const multiModel = modelKeys.length > 1
    const modelKey = normModelKey(model)
    // 一单多机型：必须带料号才统计，禁止把其它机型加总成「本站已扫」
    if (multiModel && !modelKey) {
      heroOrderQty.value = null
      heroStationDone.value = null
      return
    }

    let lineKey =
      focusLineKey.value.trim() ||
      String(route.query.line_key || '').trim()
    let lineQtyRaw =
      focusQty.value ??
      heroOrderQty.value ??
      Number(route.query.qty ?? route.query.batch_pur_qty)
    let lineQty =
      lineQtyRaw != null && Number(lineQtyRaw) > 0 ? Number(lineQtyRaw) : null

    // 先锁定本行数量，再拉已扫：禁止「订单取 MO=234、已扫却整料号 544」
    const sameModelMos = modelKey
      ? items.filter((m) => normModelKey(m.material_code || '') === modelKey)
      : items
    if (lineQty == null) {
      const moNo = focusMoNo.value.trim().toUpperCase()
      let hit =
        moNo
          ? sameModelMos.find((m) => String(m.mo_no || '').trim().toUpperCase() === moNo)
          : undefined
      if (!hit && sameModelMos.length === 1) hit = sameModelMos[0]
      if (!hit && sameModelMos.length > 1) {
        const qtySet = [
          ...new Set(sameModelMos.map((m) => Number(m.qty || 0)).filter((n) => n > 0)),
        ]
        if (qtySet.length === 1) hit = sameModelMos[0]
      }
      const hq = Number(hit?.qty || 0)
      if (hq > 0) lineQty = hq
    }
    // 无加工单/URL 未带数量：回落销售订单行 batch_pur_qty（如 2000），禁止用「已扫+待做」反推出 594 这种假订单数
    if (lineQty == null && (model || lineKey)) {
      try {
        const rows = await fetchOrders({
          page: 1,
          page_size: 30,
          purchase_no: po,
          ...(model ? { product_goods_no: model } : {}),
          ...(lineKey ? { line_key: lineKey } : {}),
        })
        const matched = (rows || []).filter((r) => {
          const samePo =
            String(r.purchase_no || '').trim().toUpperCase() === po.toUpperCase()
          if (!samePo) return false
          if (lineKey && String(r.line_key || '').trim() === lineKey) return true
          if (!modelKey) return true
          return normModelKey(r.product_goods_no || '') === modelKey
        })
        const qtySet = [
          ...new Set(matched.map((r) => Number(r.batch_pur_qty || 0)).filter((n) => n > 0)),
        ]
        if (qtySet.length === 1) {
          lineQty = qtySet[0]
          if (!lineKey) {
            const lk0 = String(matched[0]?.line_key || '').trim()
            if (lk0) lineKey = lk0
          }
        }
      } catch {
        /* ignore */
      }
    }
    if (lineKey) focusLineKey.value = lineKey
    if (lineQty != null) {
      focusQty.value = lineQty
      heroOrderQty.value = lineQty
    }
    // 同料多行：没有本行数量/行键时禁止整料号合计（否则 234 会显示 544）
    if (!lineKey && lineQty == null && modelKey) {
      const qtySet = [
        ...new Set(sameModelMos.map((m) => Number(m.qty || 0)).filter((n) => n > 0)),
      ]
      if (qtySet.length > 1) {
        heroStationDone.value = null
        if (heroOrderQty.value == null) heroOrderQty.value = null
        return
      }
    }
    const scans = await fetchProcessScans(po, {
      station: station.value as ProcessStation,
      limit: 1,
      ...(model ? { model_code: model } : {}),
      ...(lineKey ? { line_key: lineKey } : {}),
      ...(lineQty != null ? { batch_pur_qty: lineQty } : {}),
    })
    const done = Number(scans.total_distinct ?? scans.total ?? 0)
    heroStationDone.value = done

    // 订单进度带入的本行数量优先（同料多行禁止拿错加工单）
    if (lineQty != null) {
      heroOrderQty.value = lineQty
      saveHeroStats(po, heroOrderQty.value, heroStationDone.value, model)
      return
    }

    let hit = modelKey
      ? items.find((m) => normModelKey(m.material_code || '') === modelKey)
      : undefined
    // 无料号时：仅当同单加工单套数唯一才显示，避免一单多机型串数
    if (!hit && !modelKey && items.length) {
      const qtys = [
        ...new Set(items.map((m) => Number(m.qty || 0)).filter((n) => n > 0)),
      ]
      if (qtys.length === 1) hit = items[0]
    }
    // 同料多加工单：数量与 focus 接近的优先
    if (modelKey && items.length > 1 && lineQty == null) {
      const sameModel = items.filter(
        (m) => normModelKey(m.material_code || '') === modelKey,
      )
      if (sameModel.length === 1) hit = sameModel[0]
    }
    let qty = Number(hit?.qty || 0)
    // 禁止再用「已扫+待做」冒充订单数（会把 2000 显示成 594）
    if (qty > 0) heroOrderQty.value = qty
    else heroOrderQty.value = null
    saveHeroStats(po, heroOrderQty.value, heroStationDone.value, model)
  } catch {
    // 失败保留上次数字，绝不回退成列表长度 200
    const cached = restoreHeroStats(po, model)
    if (cached?.po === po && normModelKey(cached.model) === normModelKey(model)) {
      if (cached.qty != null) {
        focusQty.value = cached.qty
        heroOrderQty.value = cached.qty
      }
      if (cached.done != null && focusQty.value != null) heroStationDone.value = cached.done
    }
  }
}

/** 已扫面板：有订单时按本单+本站拉序列号；无单才用本站全局最近 200（否则旧单会被挤出列表） */
async function loadRecentPanel() {
  if (!isScanStation(station.value)) {
    recent.value = []
    return
  }
  const po = (scanPo.value || focusQ.value || '').trim()
  const model = focusModel.value.trim()
  if (po) {
    syncLineBindingFromEntry()
    const lineKey =
      focusLineKey.value.trim() ||
      String(route.query.line_key || '').trim()
    let lineQtyRaw =
      focusQty.value ??
      heroOrderQty.value ??
      Number(route.query.qty ?? route.query.batch_pur_qty)
    let lineQty =
      lineQtyRaw != null && Number(lineQtyRaw) > 0 ? Number(lineQtyRaw) : null
    // 点了加工单但未带 qty：用 MO 数量锁行，避免已扫混进另一行打印段
    if (lineQty == null && focusMoNo.value.trim()) {
      try {
        const mos = await fetchMos({ q: po, limit: 80 })
        const moNo = focusMoNo.value.trim().toUpperCase()
        const hit = (mos.items || []).find(
          (m) => String(m.mo_no || '').trim().toUpperCase() === moNo,
        )
        const hq = Number(hit?.qty || 0)
        if (hq > 0) lineQty = hq
      } catch {
        /* ignore */
      }
    }
    if (lineKey) focusLineKey.value = lineKey
    if (lineQty != null) {
      focusQty.value = lineQty
      heroOrderQty.value = lineQty
    }
    // 同料多行无本行参数：不拉整料号已扫，避免 234 行刷出 2611200 段
    if (!lineKey && lineQty == null && model) {
      recent.value = []
      return
    }
    const data = await fetchProcessScans(po, {
      station: station.value as ProcessStation,
      limit: 200,
      ...(model ? { model_code: model } : {}),
      ...(lineKey ? { line_key: lineKey } : {}),
      ...(lineQty != null ? { batch_pur_qty: lineQty } : {}),
    })
    recent.value = (data.items || []).map((r) => ({
      barcode: r.barcode || '',
      purchase_no: data.purchase_no || po,
      model_code: r.model_code || '',
      operator: r.operator || '',
      scanned_at: r.scanned_at || '',
      result: 'pass' as const,
      result_label: '合格',
      repair_id: null,
      repair_status: '',
    }))
    // 右侧列表拉齐后，同步本站已扫（与列表同一过滤）
    if (typeof data.total_distinct === 'number' || typeof data.total === 'number') {
      heroStationDone.value = Number(data.total_distinct ?? data.total ?? 0)
    }
    return
  }
  recent.value = (await fetchRecentScans(station.value)).items || []
}

async function loadFlow() {
  if (!flowMode.value) {
    waiting.value = []
    recent.value = []
    matBanner.value = null
    return
  }
  // 待做/已扫/物料横幅互不影响：单项失败不堵连扫
  try {
    waiting.value = (await fetchWaitingBoards(station.value)).items || []
  } catch {
    waiting.value = []
  }
  try {
    await loadRecentPanel()
  } catch {
    /* 保留上一屏已扫 */
  }
  await Promise.allSettled([loadMatBanner(), loadOrderHeroStats()])
}

/** 过站跳转/下一站：补齐 so_id + 本行料号/行键/数量，避免串到同料另一行 */
function withSoPath(path: string) {
  if (!path) return path
  const [base, qs = ''] = path.split('?')
  const params = new URLSearchParams(qs)
  const sid = routeSoId.value
  if (sid > 0 && !params.has('so_id')) params.set('so_id', String(sid))
  const po = (scanPo.value || focusQ.value || '').trim()
  if (po && !params.has('q')) params.set('q', po)
  if (po && !params.has('purchase_no')) params.set('purchase_no', po)
  const model = focusModel.value.trim()
  if (model && !params.has('model')) params.set('model', model)
  const lk = focusLineKey.value.trim()
  if (lk && !params.has('line_key')) params.set('line_key', lk)
  const qty = focusQty.value
  if (qty != null && qty > 0) {
    if (!params.has('qty')) params.set('qty', String(qty))
    if (!params.has('batch_pur_qty')) params.set('batch_pur_qty', String(qty))
  }
  const s = params.toString()
  return s ? `${base}?${s}` : base
}

function noteNextAfterScan(res: ProcessScanResult) {
  const path = withSoPath((res.next_path || '').trim())
  lastNextPath.value = path
  lastNextReadyFg.value = !!res.ready_for_fg
  if (res.ready_for_fg) {
    lastNextHint.value = '末站已过，可生成成品入库'
    return
  }
  if (res.repair_id) {
    lastNextHint.value = res.message || '已送维修'
    return
  }
  const nxt = (res.next_station || '').trim().toUpperCase()
  if (nxt && nxt !== station.value.toUpperCase()) {
    const name = FLOW_NAMES[nxt] || nxt
    lastNextHint.value = `下一站 ${nxt} · ${name}（可继续扫本站）`
    return
  }
  if (path) {
    lastNextHint.value = res.message || '可继续'
    return
  }
  lastNextHint.value = ''
}

/** 批量扫不打断；仅维修/成品入库等例外才确认跳转 */
async function guideAfterScan(res: ProcessScanResult) {
  noteNextAfterScan(res)
  const path = withSoPath((res.next_path || '').trim())
  if (!path) return
  const st = station.value.toUpperCase()
  if (st === 'W40') {
    await offerNextStep(router, NextStepPresets.afterStationToRepairQa(path))
    return
  }
  if (st === 'W41') {
    await offerNextStep(
      router,
      NextStepPresets.afterStationRepairQaDone(
        path,
        res.fail_station_label || res.fail_station || '原站',
      ),
    )
    return
  }
  if (res.repair_id) {
    const po = (res.purchase_no || scanPo.value || focusQ.value || '').trim()
    const desk = repairDeskPath(station.value, {
      q: po,
      barcode: (res.barcode || '').trim() || undefined,
    })
    await offerNextStep(
      router,
      NextStepPresets.afterStationSentRepair(desk || path, res.message || undefined),
    )
    return
  }
  if (res.ready_for_fg) {
    await offerNextStep(router, NextStepPresets.afterStationReadyFg(path))
  }
}

/** 待做/已扫刷新节流：连扫时合并请求，避免每枪都撞冷缓存 */
let flowRefreshTimer: ReturnType<typeof setTimeout> | null = null
function scheduleFlowRefresh() {
  if (flowRefreshTimer) clearTimeout(flowRefreshTimer)
  flowRefreshTimer = setTimeout(() => {
    flowRefreshTimer = null
    void loadFlow()
  }, 450)
}

/** 扫码成功后的 UI 刷新：永不 await 弹窗；待做/已扫后台节流刷 */
function afterScanUi(res: ProcessScanResult, opts?: { continuous?: boolean }) {
  try {
    // 连扫主路径不弹确认框；维修/成品等引导仅队列空闲时挂条
    if (!opts?.continuous) {
      void guideAfterScan(res)
    } else {
      noteNextAfterScan(res)
      const st = station.value.toUpperCase()
      const needGuide =
        st === 'W40' || st === 'W41' || !!res.repair_id || !!res.ready_for_fg
      if (needGuide && scanQueue.value.length === 0) {
        void guideAfterScan(res)
      }
    }
  } catch {
    /* 引导失败不影响连扫 */
  }
  scheduleFlowRefresh()
}

function enqueueProcessScan(code: string) {
  const c = (code || '').trim()
  if (!c) return
  if (scanQueue.value.length >= SCAN_QUEUE_MAX) {
    ElMessage.warning(`扫码过快（队列 ${SCAN_QUEUE_MAX}），请稍候`)
    speakScanMessage('请稍候', 'warn')
    return
  }
  // 连扫枪抖动：连续相同码只保留一发
  const last = scanQueue.value[scanQueue.value.length - 1]
  if (last && last === c) return
  scanQueue.value.push(c)
  scanning.value = true
  void pumpScanQueue()
}

async function pumpScanQueue() {
  if (scanPumpActive) return
  scanPumpActive = true
  scanning.value = true
  try {
    while (scanQueue.value.length) {
      const code = scanQueue.value.shift() || ''
      if (!code) continue
      try {
        await runProcessScan(code, [], [], { continuous: true })
      } catch (e) {
        const msg = e instanceof Error ? e.message : '扫码失败'
        ElMessage.error(msg)
        speakScanMessage('失败', 'err')
      }
      // 让出事件循环，保证输入框能收下枪下一发
      await new Promise<void>((r) => window.setTimeout(r, 0))
    }
  } finally {
    scanPumpActive = false
    scanning.value = false
    focusBarcode()
  }
}

async function runProcessScan(
  code: string,
  lots: string[] = [],
  rules: string[] = [],
  opts?: { continuous?: boolean },
) {
  const continuous = !!opts?.continuous
  const wantFail = !isRepair.value && scanResult.value === 'fail'
  const res = await submitProcessScan({
    station: station.value as ProcessStation,
    barcode: code,
    purchase_no: scanPo.value.trim(),
    model_code: focusModel.value.trim() || undefined,
    line_key: focusLineKey.value.trim() || undefined,
    batch_pur_qty: focusQty.value != null && focusQty.value > 0 ? focusQty.value : undefined,
    material_lot: lots.length ? '' : materialLot.value.trim(),
    material_lots: lots.length ? lots : undefined,
    material_lot_rules: lots.length ? rules : undefined,
    result: isRepair.value ? 'pass' : scanResult.value,
  })
  if (res.status === 'ok') {
    const msg = res.message || '已扫'
    ElMessage.success(msg)
    // 语音：通过 / 失败（勾选不良过站）
    speakScanMessage(wantFail ? '失败' : '通过', wantFail ? 'err' : 'ok')
    if (needBind.value) materialLot.value = ''
    if (scanResult.value === 'fail') scanResult.value = 'pass'
    pendingBarcode.value = ''
    // 本地剔除已过站板码，不额外打 pending 接口（不影响连扫）
    removePendingBarcodeLocal(res.barcode || code)
    // 成功后清空序列号，保留各物料关键字便于连扫
    pluginSlots.value = pluginSlots.value.map((s) => ({ rule: s.rule, lot: '' }))
    const pn = (res.purchase_no || '').trim()
    if (pn && !scanPo.value.trim()) scanPo.value = pn
    const mc = String(res.model_code || '').trim()
    if (mc) focusModel.value = mc
    // 先本地 +1，后台 loadFlow 再校准；禁止把刷新挂在扫码锁上
    if (!wantFail && typeof heroStationDone.value === 'number') {
      heroStationDone.value += 1
    }
    afterScanUi(res, { continuous })
  } else if (res.status === 'already_scanned') {
    const msg = res.message || '已扫过'
    ElMessage.warning(msg)
    speakScanMessage('已扫过', 'warn')
    removePendingBarcodeLocal(res.barcode || code)
    scheduleFlowRefresh()
  } else {
    const msg = res.message || '不能过站'
    ElMessage.error(msg)
    speakScanMessage(isMainSubBindStation.value && /不一致/.test(msg) ? '不一致' : '失败', 'err')
    // 连扫不弹确认框，避免卡死队列；只提示
    if (!continuous && /领料|未领|没领/.test(msg)) {
      try {
        await ElMessageBox.confirm(msg + '\n\n去发料计划？', '不能过站', {
          type: 'warning',
          confirmButtonText: '去发料',
          cancelButtonText: '继续扫',
        })
        const path =
          matBanner.value?.pickPath ||
          (scanPo.value.trim()
            ? `/warehouse/material?q=${encodeURIComponent(scanPo.value.trim())}`
            : '/warehouse/material')
        await router.push(path)
      } catch {
        /* 继续扫 */
      }
    }
  }
}

async function submitPluginBind() {
  if (scanning.value) return
  const code = pendingBarcode.value.trim()
  if (!code) {
    ElMessage.warning('请先扫主码')
    focusBarcode()
    return
  }
  for (let i = 0; i < pluginSlots.value.length; i++) {
    const err = validatePluginLot(i)
    if (err) {
      ElMessage.warning(err)
      if (err === '不一致') speakScanMessage('不一致', 'err')
      focusPluginLot(i)
      return
    }
  }
  const lots = pluginSlots.value.map((s) => (s.lot || '').trim())
  const rules = pluginSlots.value.map((s) => (s.rule || '').trim())
  scanning.value = true
  try {
    await runProcessScan(code, lots, rules)
  } catch (e) {
    const msg = e instanceof Error ? e.message : '扫码失败'
    ElMessage.error(msg)
    speakScanMessage(/不一致/.test(msg) ? '不一致' : '不通过', 'err')
  } finally {
    scanning.value = false
    // 成功后主码已清、关键字符保留；焦点回主码框连扫下一板
    if (pendingBarcode.value.trim()) focusBindRow(0)
    else focusBarcode()
  }
}

function guardScanIme(ev: KeyboardEvent) {
  if (ev.isComposing || ev.key === 'Process') ev.preventDefault()
}

function onBarcodeEnter(ev: KeyboardEvent) {
  if (ev.isComposing || ev.key === 'Process') return
  void onScan()
}

async function onScan() {
  if (pluginBindPending.value) {
    focusPluginLot(0)
    return
  }
  const code = barcode.value.trim()
  if (!code) {
    focusBarcode()
    return
  }
  if (!isScanStation(station.value)) return
  // 扫枪回车属用户手势：解锁浏览器音频，保证本枪及后续能播报
  unlockScanVoice()
  // 组装解绑：扫副码 → 只解这一条（多步交互，仍串行）
  if (unbindActive.value) {
    if (scanPumpActive || scanning.value) return
    scanning.value = true
    barcode.value = ''
    try {
      const res = await unbindSubBarcode({
        barcode: code,
        station: station.value,
      })
      ElMessage.success(res.message || `已解绑 ${code}`)
      speakScanMessage('解绑成功', 'ok')
      scheduleFlowRefresh()
    } catch (e) {
      const msg = e instanceof Error ? e.message : '解绑失败'
      ElMessage.error(msg)
      speakScanMessage('解绑失败', 'err')
    } finally {
      scanning.value = false
      focusBarcode()
    }
    return
  }
  if (needBind.value && !materialLot.value.trim()) {
    ElMessage.warning('绑料站请先扫物料批次')
    return
  }
  // 组装/插件/后焊：先锁主码（先查本站是否已扫），再扫副码（多步，仍串行）
  if (pluginBindActive.value) {
    if (scanPumpActive || scanning.value) return
    scanning.value = true
    barcode.value = ''
    try {
      const chk = await checkBindMainBarcode({
        station: station.value as ProcessStation,
        barcode: code,
        purchase_no: scanPo.value.trim(),
      })
      if (chk.status === 'already_scanned') {
        const msg = chk.message || '该主码本站已扫过，不能再绑'
        ElMessage.warning(msg)
        speakScanMessage('已扫过', 'warn')
        return
      }
      if (chk.status === 'blocked') {
        const msg = chk.message || '不能锁定主码'
        ElMessage.error(msg)
        speakScanMessage('失败', 'err')
        return
      }
      pendingBarcode.value = code
      syncPluginSlots()
      if (allBindRulesFilled.value) {
        ElMessage.success('主码已锁定，请扫副码')
        focusPluginLot(0)
      } else {
        ElMessage.success('主码已锁定：请填关键字符后再扫副码')
        focusBindRow(0)
      }
    } catch (e) {
      const msg = e instanceof Error ? e.message : '主码校验失败'
      ElMessage.error(msg)
      speakScanMessage('失败', 'err')
    } finally {
      scanning.value = false
      if (!pendingBarcode.value.trim()) focusBarcode()
    }
    return
  }
  // 单码连扫：立刻清框入队，下一枪不等上一枪接口
  barcode.value = ''
  focusBarcode()
  enqueueProcessScan(code)
}

function applyStationEntryCache() {
  let cached: {
    station?: string
    q?: string
    purchase_no?: string
    model?: string
    line_key?: string
    qty?: number
  } | null = null
  try {
    const raw = sessionStorage.getItem(STATION_ENTRY_CACHE_KEY)
    if (raw) cached = JSON.parse(raw) as typeof cached
  } catch {
    cached = null
  }
  const st = String(route.query.station || cached?.station || '').trim()
  if (st) station.value = normalizeStationCode(st) || st
  const po = String(
    route.query.q || route.query.purchase_no || q.value || cached?.q || cached?.purchase_no || '',
  ).trim()
  if (po) {
    if (!q.value.trim()) q.value = po
    scanPo.value = po
  } else if (q.value.trim()) {
    scanPo.value = q.value.trim()
  }
  const routeModel = String(
    route.query.model || route.query.model_code || cached?.model || '',
  ).trim()
  if (routeModel) focusModel.value = routeModel
  const lk = String(route.query.line_key || cached?.line_key || '').trim()
  const prevLk = focusLineKey.value.trim()
  if (lk) focusLineKey.value = lk
  const qtyRaw = route.query.qty ?? route.query.batch_pur_qty ?? cached?.qty
  const qtyN = Number(qtyRaw)
  const prevQty = focusQty.value
  if (Number.isFinite(qtyN) && qtyN > 0) {
    focusQty.value = qtyN
    heroOrderQty.value = qtyN
  }
  // 换行（234↔729）立刻丢掉上一行的已扫，避免先闪 383 再变 161
  if ((lk && lk !== prevLk) || (qtyN > 0 && prevQty != null && Math.abs(qtyN - prevQty) > 0.5)) {
    heroStationDone.value = null
  }
}

async function bootstrapStationEntry() {
  if (!isStationsRoute()) return
  if (!hasStationEntryContext()) {
    rejectStandaloneStationEntry()
    return
  }
  preloadScanVoice()
  await ensureInitialSeed()
  applyStationEntryCache()
  const bc = route.query.barcode
  if (typeof bc === 'string' && bc.trim()) barcode.value = bc.trim()
  // 先恢复本站上次进度；同料多行已带 line/qty 时禁止灌入上一行「已扫」
  if (!scanPo.value.trim() || heroOrderQty.value == null) {
    const cached = restoreHeroStats(scanPo.value, focusModel.value)
    if (cached?.po) {
      if (!scanPo.value.trim()) scanPo.value = cached.po
      if (cached.model && !focusModel.value.trim()) focusModel.value = cached.model
      if (cached.qty != null && focusQty.value == null) heroOrderQty.value = cached.qty
      if (
        cached.done != null &&
        !focusLineKey.value.trim() &&
        focusQty.value == null
      ) {
        heroStationDone.value = cached.done
      }
    }
  }
  try {
    // ATE 人工过站只从订单进度旁「扫」进入，下拉里不提供切换到 ATE
    options.value = ((await fetchStationOptions()).items || []).filter((x) => {
      const c = String(x.code || '').trim().toLowerCase()
      return c !== 'ate' && c !== 'w16'
    })
  } catch {
    options.value = []
  }
  await load()
  await loadFlow()
  await resolveScanBindMode()
  if ((scanPo.value || focusQ.value || '').trim()) void loadPendingBoards({ force: true })
  // 页签名用工序名，不再显示「工序过站」模块感
  if (pageTitle.value) tabs.openTab(route.fullPath, pageTitle.value)
  focusBarcode()
}

onMounted(() => {
  void bootstrapStationEntry()
})

onActivated(() => {
  // keep-alive 再进：仅在本路由时对齐工序/单号，勿在订单页误踢
  if (!isStationsRoute()) return
  if (!hasStationEntryContext()) {
    rejectStandaloneStationEntry()
    return
  }
  applyStationEntryCache()
  // 同料多行从订单进度再点进来：必须按本行重拉「已扫」，不能沿用上一行缓存
  void loadOrderHeroStats()
  if (flowMode.value) void loadRecentPanel().catch(() => undefined)
  if (pageTitle.value) tabs.openTab(route.fullPath, pageTitle.value)
  focusBarcode()
})

onBeforeUnmount(() => {
  clearFocusTimers()
  clearOrderScanTimer()
  if (bindModeResolveTimer) clearTimeout(bindModeResolveTimer)
  if (pendingLoadTimer) clearTimeout(pendingLoadTimer)
})

let pendingLoadTimer: ReturnType<typeof setTimeout> | null = null
function schedulePendingLoad() {
  if (pendingLoadTimer) clearTimeout(pendingLoadTimer)
  pendingLoadTimer = setTimeout(() => {
    pendingLoadTimer = null
    void loadPendingBoards({ force: true })
  }, 400)
}

watch(scanPo, (po, prev) => {
  if (!focusQ.value) void loadMatBanner()
  void loadOrderHeroStats()
  if (flowMode.value) void loadRecentPanel().catch(() => undefined)
  // 防抖：订单框输入/认单回填会连跳，避免模式来回闪
  scheduleResolveScanBindMode()
  // 订单变化才展开待过板码；同单连扫不重拉
  if ((po || '').trim() !== (prev || '').trim()) schedulePendingLoad()
})

watch(
  () => station.value,
  () => {
    cancelPluginBind()
    void resolveScanBindMode()
  },
)

watch(focusModel, () => {
  void loadOrderHeroStats()
  if (flowMode.value) void loadRecentPanel().catch(() => undefined)
})

watch(
  () =>
    [
      route.path,
      route.query.station,
      route.query.barcode,
      route.query.model,
      route.query.model_code,
      route.query.q,
      route.query.purchase_no,
      route.query.so_id,
      route.query.line_key,
      route.query.qty,
      route.query.batch_pur_qty,
    ] as const,
  ([path, st, bc, model, modelCode, rq, purchaseNo, lineKey, qty, batchQty]) => {
    // keep-alive：停在订单进度等页时 query 变化也会触发，必须先认 path
    if (path !== '/production/stations' && path !== '/production/floor') return
    if (!hasStationEntryContext()) {
      rejectStandaloneStationEntry()
      return
    }
    if (typeof st === 'string' && st) station.value = normalizeStationCode(st) || st
    if (typeof bc === 'string' && bc.trim()) {
      barcode.value = bc.trim()
      focusBarcode()
    }
    const mc = String(model || modelCode || '').trim()
    if (mc) focusModel.value = mc
    const po = String(rq || purchaseNo || '').trim()
    if (po && !scanPo.value.trim()) scanPo.value = po
    const lk = String(lineKey || '').trim()
    const prevLk = focusLineKey.value.trim()
    if (lk) focusLineKey.value = lk
    const qtyN = Number(qty ?? batchQty)
    const prevQty = focusQty.value
    let lineChanged = false
    if (Number.isFinite(qtyN) && qtyN > 0) {
      if (prevQty == null || Math.abs(qtyN - prevQty) > 0.5) lineChanged = true
      focusQty.value = qtyN
      heroOrderQty.value = qtyN
    }
    if (lk && lk !== prevLk) lineChanged = true
    if (lineChanged) {
      heroStationDone.value = null
      void loadOrderHeroStats()
      if (flowMode.value) void loadRecentPanel().catch(() => undefined)
    }
    if (pageTitle.value) tabs.openTab(route.fullPath, pageTitle.value)
  },
)

watch([focusLineKey, focusQty], () => {
  if (!isStationsRoute()) return
  void loadOrderHeroStats()
  if (flowMode.value) void loadRecentPanel().catch(() => undefined)
})

watch(
  () => [route.query.q, route.query.so_id],
  async () => {
    if (isSyncingFromInput()) return
    await seedFromRoute()
    if (q.value.trim()) scanPo.value = q.value.trim()
    await load()
    await loadFlow()
    await loadMatBanner()
  },
)

watch(
  () => String(route.query.station || ''),
  async (st) => {
    const plant = normalizeStationCode(st) || st
    if (plant === station.value) return
    station.value = plant
    await load()
    await loadFlow()
    focusBarcode()
  },
)
</script>

<style scoped>
.scan-page {
  --scan-ink: #13233a;
  --scan-muted: #5b6b7c;
  --scan-line: #d7e0ea;
  --scan-panel: #f4f7fb;
  --scan-accent: #0f766e;
  --scan-warn: #b45309;
  --scan-fail: #b91c1c;
  --scan-font: "Segoe UI Variable", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}

.scan-shell {
  overflow: hidden;
  border: 0;
  background:
    radial-gradient(1200px 420px at 8% -10%, rgba(15, 118, 110, 0.14), transparent 55%),
    radial-gradient(900px 380px at 100% 0%, rgba(37, 99, 235, 0.08), transparent 50%),
    linear-gradient(180deg, #eef3f8 0%, #f8fafc 42%, #ffffff 100%);
}

.scan-body {
  padding: 0 !important;
  /* 全局 .erp-page-body 是 overflow:hidden，扫码台内容多（副码行）时必须可滚 */
  overflow: auto !important;
  -webkit-overflow-scrolling: touch;
}

.scan-desk {
  padding: 20px 22px 28px;
  font-family: var(--scan-font);
  animation: scan-in 0.35s ease-out;
}

@keyframes scan-in {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

.machine-boards-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}

.scan-hero {
  display: flex;
  justify-content: space-between;
  gap: 20px;
  align-items: flex-end;
  margin-bottom: 18px;
  flex-wrap: wrap;
}

.scan-kicker {
  margin: 0 0 6px;
  font-size: 12px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--scan-accent);
  font-weight: 600;
}

.scan-title {
  margin: 0;
  font-size: clamp(28px, 3.2vw, 40px);
  line-height: 1.1;
  letter-spacing: -0.02em;
  color: var(--scan-ink);
  font-weight: 700;
}

.scan-sub {
  margin: 8px 0 0;
  max-width: 42rem;
  color: var(--scan-muted);
  font-size: 14px;
  line-height: 1.45;
}

.scan-hero-side {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.scan-stat {
  min-width: 76px;
  padding: 10px 14px;
  background: rgba(255, 255, 255, 0.72);
  border: 1px solid var(--scan-line);
  border-radius: 10px;
  text-align: center;
}

.scan-stat strong {
  display: block;
  font-size: 24px;
  line-height: 1;
  color: var(--scan-ink);
  font-variant-numeric: tabular-nums;
  transition: transform 0.2s ease;
}

.scan-stat span {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  color: var(--scan-muted);
}

.scan-console {
  position: relative;
  padding: 18px 18px 14px;
  border: 1px solid var(--scan-line);
  border-radius: 14px;
  background: rgba(255, 255, 255, 0.88);
  box-shadow: 0 1px 0 rgba(19, 35, 58, 0.04);
  margin-bottom: 14px;
}

.scan-console.is-fail {
  border-color: rgba(185, 28, 28, 0.35);
  background: linear-gradient(180deg, rgba(254, 242, 242, 0.95), rgba(255, 255, 255, 0.92));
}

.scan-console-meta {
  display: grid;
  grid-template-columns: minmax(180px, 1.1fr) minmax(160px, 0.9fr) auto;
  gap: 12px;
  margin-bottom: 12px;
  align-items: end;
}

@media (max-width: 900px) {
  .scan-console-meta {
    grid-template-columns: 1fr;
  }
}

.scan-ord-opt {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: 13px;
}

.scan-ord-opt strong {
  font-weight: 650;
  color: var(--scan-ink);
}

.scan-ord-opt span {
  color: var(--scan-muted);
  font-variant-numeric: tabular-nums;
}

.scan-ord-opt-sub {
  margin-top: 2px;
  font-size: 12px;
  color: var(--scan-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 360px;
}

.scan-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
}

.scan-field :deep(.el-autocomplete),
.scan-field :deep(.el-input) {
  width: 100%;
}

.scan-order-field {
  gap: 8px;
}

.scan-field > span {
  font-size: 12px;
  font-weight: 600;
  color: var(--scan-muted);
  letter-spacing: 0.04em;
}

.scan-code-field {
  margin-top: 2px;
}

.scan-code-input :deep(.el-input__wrapper) {
  min-height: 56px;
  padding: 4px 16px;
  border-radius: 12px;
  box-shadow: 0 0 0 1px var(--scan-line) inset;
  font-size: 20px;
  letter-spacing: 0.02em;
  transition: box-shadow 0.2s ease, background 0.2s ease;
}

.scan-code-input :deep(.el-input__wrapper.is-focus) {
  box-shadow:
    0 0 0 2px rgba(15, 118, 110, 0.35) inset,
    0 0 0 4px rgba(15, 118, 110, 0.1);
  animation: scan-focus 1.6s ease-in-out infinite;
}

@keyframes scan-focus {
  0%,
  100% {
    box-shadow:
      0 0 0 2px rgba(15, 118, 110, 0.35) inset,
      0 0 0 4px rgba(15, 118, 110, 0.08);
  }
  50% {
    box-shadow:
      0 0 0 2px rgba(15, 118, 110, 0.5) inset,
      0 0 0 6px rgba(15, 118, 110, 0.12);
  }
}

.scan-result-toggle {
  display: inline-flex;
  border: 1px solid var(--scan-line);
  border-radius: 10px;
  overflow: hidden;
  background: #fff;
}

.scan-result-btn {
  border: 0;
  background: transparent;
  padding: 10px 16px;
  font-size: 14px;
  font-weight: 600;
  color: var(--scan-muted);
  cursor: pointer;
  font-family: inherit;
  transition: background 0.15s ease, color 0.15s ease;
}

.scan-result-btn.active.is-pass {
  background: var(--scan-accent);
  color: #fff;
}

.scan-result-btn.active.is-fail {
  background: var(--scan-fail);
  color: #fff;
}

.scan-result-btn.active.is-unbind {
  background: var(--scan-warn);
  color: #fff;
}

.scan-result-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.scan-mode-forced-hint {
  margin-left: 8px;
  font-size: 12px;
  color: var(--scan-muted);
  white-space: nowrap;
}

.plugin-prefix-row {
  display: flex;
  gap: 8px;
  align-items: center;
}

.plugin-prefix-row .el-input {
  flex: 1;
}

.plugin-bind-panel {
  margin-top: 12px;
  padding: 12px 14px;
  border: 1px dashed var(--scan-line);
  border-radius: 12px;
  background: rgba(245, 248, 252, 0.9);
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
}

.plugin-bind-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  flex-shrink: 0;
}

.plugin-bind-head .muted {
  color: var(--scan-muted);
  font-size: 13px;
}

.plugin-bind-count {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--scan-muted);
  flex-shrink: 0;
}

.plugin-bind-slots {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: min(46vh, 460px);
  overflow-y: auto;
  overscroll-behavior: contain;
  padding-right: 4px;
  min-height: 0;
}

.plugin-bind-slot {
  display: grid;
  grid-template-columns: 64px 1fr;
  gap: 8px;
  align-items: center;
}

.plugin-bind-slot.is-pair {
  /* 关键字符 | 输入 | 改 | 副码 | 扫入 | 删 */
  grid-template-columns: auto minmax(100px, 0.85fr) auto auto minmax(140px, 1.25fr) auto;
}

.plugin-bind-slot > .slot-lab {
  font-size: 13px;
  font-weight: 600;
  color: var(--scan-muted);
  white-space: nowrap;
}

@media (max-width: 900px) {
  .plugin-bind-slot.is-pair {
    grid-template-columns: auto 1fr auto;
  }
  .plugin-bind-slot.is-pair > .slot-lab:first-child {
    grid-column: 1;
  }
}

.plugin-bind-actions {
  display: flex;
  justify-content: flex-end;
}

.scan-console-tip {
  margin: 10px 0 0;
  font-size: 12px;
  color: var(--scan-muted);
}

.scan-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border-radius: 10px;
  margin-bottom: 12px;
  font-size: 13px;
}

.scan-banner.is-warn {
  background: #fff7ed;
  color: var(--scan-warn);
  border: 1px solid #fed7aa;
}

.scan-banner.is-info {
  background: #f0fdfa;
  color: var(--scan-ink);
  border: 1px solid #99f6e4;
}

.scan-panels {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}

@media (max-width: 1100px) {
  .scan-panels {
    grid-template-columns: 1fr;
  }
}

.scan-panel {
  min-width: 0;
  padding: 12px;
  border: 1px solid var(--scan-line);
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.78);
}

.scan-panel-head {
  display: flex;
  align-items: baseline;
  gap: 10px;
  margin-bottom: 10px;
}

.scan-panel-head h3 {
  margin: 0;
  font-size: 15px;
  color: var(--scan-ink);
  font-weight: 700;
}

.scan-table {
  cursor: pointer;
  --el-table-header-bg-color: var(--scan-panel);
}

.scan-tag {
  font-size: 12px;
  font-weight: 600;
}
.scan-tag.is-pass {
  color: #166534;
}
.scan-tag.is-fail {
  color: var(--scan-fail);
}
.scan-go-repair {
  display: block;
  margin-top: 2px;
  font-size: 11px;
  color: var(--scan-fail);
  opacity: 0.85;
}
.scan-table :deep(.is-fail-row) td {
  background: rgba(185, 28, 28, 0.06);
}
.scan-table :deep(.is-fail-row.is-clickable) {
  cursor: pointer;
}
.scan-table :deep(.is-fail-row.is-clickable:hover) td {
  background: rgba(185, 28, 28, 0.12);
}

.muted {
  color: var(--scan-muted);
  font-size: 12px;
}
</style>
