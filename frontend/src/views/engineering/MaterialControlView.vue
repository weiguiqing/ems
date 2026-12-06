<template>
  <div class="erp-content mc-page">
    <div class="erp-page-card">
      <div class="erp-page-toolbar mc-toolbar">
        <span class="mc-title">替代料 / 用量管制</span>
        <span class="mc-sub">按销售订单隔离：可「换料」或「只改用量」→ 审核生效后只改该订单专属 BOM</span>
        <div class="mc-toolbar-actions">
          <el-button v-if="canEdit" type="primary" @click="openCreate">新建管制单</el-button>
          <el-button title="调整列显隐/顺序/宽度（跟账号保存）" @click="layoutDialogOpen = true">列设置</el-button>
        </div>
      </div>

      <div class="erp-page-body">
        <el-form :inline="true" class="mc-filter" @submit.prevent="loadList">
          <el-form-item label="状态">
            <el-select v-model="status" clearable placeholder="全部" style="width: 120px" @change="loadList">
              <el-option label="草稿" value="draft" />
              <el-option label="已生效" value="active" />
              <el-option label="已取消" value="cancelled" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-input
              v-model="keyword"
              placeholder="销售订单号 / 管制单号 / 机型 / ECN"
              clearable
              style="width: 280px"
              @keyup.enter="loadList"
            />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" @click="loadList">查询</el-button>
          </el-form-item>
        </el-form>

        <el-table v-loading="loading" :data="lineRows" stripe border size="small" height="100%">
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
              <el-tag
                v-if="col.key === 'type'"
                :type="row.is_qty_change ? 'warning' : 'primary'"
                size="small"
                effect="plain"
              >
                {{ row.is_qty_change ? '变更用量' : '替代料' }}
              </el-tag>
              <template v-else-if="col.key === 'alt_or_qty'">
                <span v-if="row.is_qty_change">
                  原 {{ row.old_qty ?? '—' }} → 新 {{ row.new_qty ?? '—' }}
                </span>
                <span v-else>{{ row.add_code || '—' }}{{ row.add_name ? ` · ${row.add_name}` : '' }}</span>
              </template>
              <el-tag v-else-if="col.key === 'status'" :type="statusTag(row.status)" size="small">
                {{ statusLabel(row.status) }}
              </el-tag>
              <span v-else>{{ col.prop ? row[col.prop as keyof MaterialControlLineRow] : '' }}</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canOps" label="操作" width="320" fixed="right">
            <template #default="{ row }">
              <el-button size="small" type="primary" plain @click="openDetailById(row.control_id)">
                {{ canEdit && row.status === 'draft' ? '详情/修改' : '详情' }}
              </el-button>
              <el-button
                v-if="canAudit && row.status === 'draft'"
                size="small"
                type="primary"
                :loading="actingId === row.control_id"
                @click="onConfirmById(row.control_id)"
              >
                审核生效
              </el-button>
              <el-button
                v-if="canEdit && (row.status === 'active' || row.status === 'draft')"
                size="small"
                type="danger"
                plain
                :loading="actingId === row.control_id"
                @click="onCancelById(row.control_id)"
              >
                撤销
              </el-button>
              <el-button
                v-if="canEdit && row.status === 'cancelled'"
                size="small"
                type="warning"
                plain
                :loading="actingId === row.control_id"
                @click="onRestoreById(row.control_id)"
              >
                恢复草稿
              </el-button>
              <el-button
                v-if="canDelete && row.status === 'cancelled'"
                size="small"
                type="danger"
                :loading="actingId === row.control_id"
                @click="onDeleteById(row.control_id)"
              >
                删除
              </el-button>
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

    <el-drawer
      v-model="detailOpen"
      :title="detailEditable ? '替代料管制 · 详情/修改' : '替代料管制单详情'"
      size="920px"
      destroy-on-close
      @closed="onDetailClosed"
    >
      <template v-if="detail">
        <el-descriptions :column="2" border size="small" class="mc-detail-meta">
          <el-descriptions-item label="管制单号">{{ detail.control_no }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="statusTag(detail.status)" size="small">{{ statusLabel(detail.status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="录入帐号">{{ detail.created_by || '—' }}</el-descriptions-item>
          <el-descriptions-item label="录入时间">{{ formatDt(detail.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="确认帐号">{{ detail.confirmed_by || '—' }}</el-descriptions-item>
          <el-descriptions-item label="确认时间">{{ formatDt(detail.confirmed_at) }}</el-descriptions-item>
          <el-descriptions-item v-if="detail.status === 'cancelled'" label="取消帐号" :span="2">
            {{ detail.cancelled_by || '—' }}
          </el-descriptions-item>
        </el-descriptions>

        <!-- 草稿：详情内直接改 → 保存草稿 → 审核生效 -->
        <template v-if="detailEditable">
          <el-alert
            type="info"
            :closable="false"
            show-icon
            class="mc-detail-tip"
            title="草稿可修改。先「保存草稿」，核对无误后再「审核生效」（写入该销售订单专属 BOM）。"
          />
          <el-form label-width="100px" class="mc-create-form mc-detail-form">
            <el-form-item label="选订单" required>
              <el-select
                v-model="form.so_no"
                filterable
                remote
                clearable
                :remote-method="searchOrders"
                :loading="soLoading"
                placeholder="输入销售订单号 / 客户搜索"
                style="width: 100%"
                @change="onSelectOrder"
              >
                <el-option
                  v-for="o in soOptions"
                  :key="o.so_no"
                  :label="`${o.so_no} · ${o.customer_name || '—'}`"
                  :value="o.so_no"
                />
              </el-select>
              <div v-if="soHint" class="mc-so-hint">{{ soHint }}</div>
            </el-form-item>
            <el-form-item label="机型" required>
              <div class="mc-model-pick">
                <el-select
                  v-model="selectedModelCodes"
                  multiple
                  filterable
                  clearable
                  :disabled="!form.so_no"
                  :loading="soLoading"
                  placeholder="请指定机型（可多选，默认不选）"
                  style="width: 100%"
                >
                  <el-option
                    v-for="p in productOptions"
                    :key="p.code"
                    :label="p.name ? `${p.code} · ${p.name}` : p.code"
                    :value="p.code"
                  />
                </el-select>
                <div class="mc-model-actions">
                  <el-button
                    link
                    type="primary"
                    size="small"
                    :disabled="!productOptions.length"
                    @click="selectAllModels"
                  >
                    全选本单机型
                  </el-button>
                  <el-button
                    link
                    size="small"
                    :disabled="!selectedModelCodes.length"
                    @click="selectedModelCodes = []"
                  >
                    清空
                  </el-button>
                  <span class="mc-file-hint">
                    已选 {{ selectedModelCodes.length }} / {{ productOptions.length }}
                  </span>
                </div>
              </div>
            </el-form-item>
            <el-form-item label="类型" required>
              <el-radio-group v-model="form.mode" @change="onModeChange">
                <el-radio-button value="substitute">替代料</el-radio-button>
                <el-radio-button value="qty">变更用量</el-radio-button>
              </el-radio-group>
            </el-form-item>
            <el-form-item :label="form.mode === 'qty' ? '用量明细' : '替代明细'" required>
              <div class="mc-line-toolbar">
                <el-button size="small" :disabled="!form.so_no" @click="onDownloadLinesTpl">
                  下载明细模板
                </el-button>
                <el-button
                  size="small"
                  type="primary"
                  plain
                  :disabled="!form.so_no"
                  :loading="linesImporting"
                  @click="detailLinesFileInput?.click()"
                >
                  导入表格
                </el-button>
                <span class="mc-file-hint">
                  {{
                    form.mode === 'qty'
                      ? '先选订单；填主物料编码后自动带出规格与原用量，再填新用量'
                      : '先选订单与机型；填编码后自动带出规格，再填用量'
                  }}
                </span>
                <input
                  ref="detailLinesFileInput"
                  type="file"
                  accept=".xlsx,.xlsm"
                  style="display: none"
                  @change="onImportLines"
                />
              </div>
              <div v-if="form.mode === 'qty'" class="mc-sub-table mc-qty-table">
                <div class="mc-sub-head mc-qty-head">
                  <span>主物料编码</span>
                  <span>规格</span>
                  <span>原用量</span>
                  <span>新用量</span>
                  <span></span>
                </div>
                <div v-for="(line, i) in form.lines" :key="i" class="mc-sub-row mc-qty-row">
                  <el-input
                    v-model="line.main_code"
                    placeholder="编码"
                    :disabled="!form.so_no"
                    @change="() => onQtyMainCodeChange(i)"
                    @blur="() => onQtyMainCodeChange(i)"
                  />
                  <el-input v-model="line.main_name" placeholder="规格" disabled />
                  <el-input-number
                    v-model="line.main_qty"
                    :min="0"
                    controls-position="right"
                    disabled
                  />
                  <el-input-number
                    v-model="line.sub_qty"
                    :min="0"
                    controls-position="right"
                    :disabled="!form.so_no"
                  />
                  <el-button
                    :disabled="form.lines.length <= 1 || !form.so_no"
                    @click="form.lines.splice(i, 1)"
                  >
                    删
                  </el-button>
                </div>
                <el-button
                  size="small"
                  type="primary"
                  plain
                  :disabled="!form.so_no"
                  @click="form.lines.push(emptyLine())"
                >
                  加一行
                </el-button>
              </div>
              <div v-else class="mc-sub-table">
                <div class="mc-sub-head">
                  <span>主物料编码</span>
                  <span>主物料规格描述</span>
                  <span>用量</span>
                  <span>替代物料编码</span>
                  <span>替代物料规格描述</span>
                  <span>用量</span>
                  <span></span>
                </div>
                <div v-for="(line, i) in form.lines" :key="i" class="mc-sub-row">
                  <el-input
                    v-model="line.main_code"
                    placeholder="编码"
                    :disabled="!form.so_no"
                    @input="() => scheduleSubCodeLookup(i, 'main')"
                    @change="(v: string) => onSubCodeChange(i, 'main', v)"
                    @blur="() => onSubCodeChange(i, 'main')"
                    @keyup.enter="() => onSubCodeChange(i, 'main')"
                  />
                  <el-input v-model="line.main_name" placeholder="规格描述" readonly />
                  <el-input-number
                    v-model="line.main_qty"
                    :min="0"
                    controls-position="right"
                    :disabled="!form.so_no"
                  />
                  <el-input
                    v-model="line.sub_code"
                    placeholder="编码"
                    :disabled="!form.so_no"
                    @input="() => scheduleSubCodeLookup(i, 'sub')"
                    @change="(v: string) => onSubCodeChange(i, 'sub', v)"
                    @blur="() => onSubCodeChange(i, 'sub')"
                    @keyup.enter="() => onSubCodeChange(i, 'sub')"
                  />
                  <el-input v-model="line.sub_name" placeholder="规格描述" readonly />
                  <el-input-number
                    v-model="line.sub_qty"
                    :min="0"
                    controls-position="right"
                    :disabled="!form.so_no"
                  />
                  <el-button
                    :disabled="form.lines.length <= 1 || !form.so_no"
                    @click="form.lines.splice(i, 1)"
                  >
                    删
                  </el-button>
                </div>
                <el-button
                  size="small"
                  type="primary"
                  plain
                  :disabled="!form.so_no"
                  @click="form.lines.push(emptyLine())"
                >
                  加一行
                </el-button>
              </div>
            </el-form-item>
          </el-form>
          <div class="mc-detail-actions">
            <el-button @click="detailOpen = false">关闭</el-button>
            <el-button type="primary" plain :loading="saving" @click="onSaveDraft">保存草稿</el-button>
            <el-button v-if="canAudit"
              type="primary"
              :loading="actingId === detail.id"
              @click="onConfirmFromDetail"
            >
              审核生效
            </el-button>
          </div>
        </template>

        <!-- 已生效 / 已取消：只读 -->
        <template v-else>
          <el-descriptions :column="1" border size="small" style="margin-top: 12px">
            <el-descriptions-item label="销售订单号">{{ detail.so_no || '—' }}</el-descriptions-item>
            <el-descriptions-item label="主件">{{ detail.model_code }}</el-descriptions-item>
            <el-descriptions-item label="类型">{{ detail.control_type }}</el-descriptions-item>
            <el-descriptions-item label="原因">{{ detail.reason || '—' }}</el-descriptions-item>
            <el-descriptions-item label="ECN">{{ detail.ecn_no || '—' }}</el-descriptions-item>
            <el-descriptions-item label="原件">
              <a v-if="detail.attachment_path" :href="attachmentHref(detail.id)" target="_blank" rel="noopener">
                {{ detail.attachment_name || '查看附件' }}
              </a>
              <span v-else>—</span>
            </el-descriptions-item>
          </el-descriptions>
          <div v-for="(g, gi) in detailGroups(detail)" :key="gi" class="mc-group-view">
            <h4>主件 {{ g.model_code }} {{ g.model_name ? `· ${g.model_name}` : '' }}</h4>
            <el-table :data="g.orders" size="small" border style="margin-bottom: 8px">
              <el-table-column prop="purchase_no" label="销售订单号" />
              <el-table-column prop="order_qty" label="订单数量" width="100" />
              <el-table-column prop="control_qty" label="合计管制" width="100" />
            </el-table>
            <div class="mc-sub-label">
              {{ isQtyControl(detail) ? '用量变更明细' : '替代料明细' }}（共 {{ g.changes?.length || 0 }} 行）
            </div>
            <el-table :data="g.changes" size="small" border class="mc-change-table">
              <el-table-column v-if="groupHasBatchQty(g)" prop="control_qty" label="本批管制" width="88" />
              <el-table-column prop="remove_code" label="主物料编码" min-width="120" />
              <el-table-column
                prop="remove_name"
                :label="isQtyControl(detail) ? '规格' : '主物料规格'"
                min-width="140"
                show-overflow-tooltip
              />
              <el-table-column v-if="isQtyControl(detail)" label="原用量" width="90">
                <template #default="{ row }">{{ row.remove_qty || '—' }}</template>
              </el-table-column>
              <el-table-column v-if="isQtyControl(detail)" label="新用量" width="90">
                <template #default="{ row }">{{ row.add_qty || '—' }}</template>
              </el-table-column>
              <el-table-column v-if="!isQtyControl(detail)" label="主物料用量" width="90">
                <template #default="{ row }">{{ row.remove_qty || '—' }}</template>
              </el-table-column>
              <el-table-column v-if="!isQtyControl(detail)" prop="add_code" label="替代物料编码" min-width="120" />
              <el-table-column
                v-if="!isQtyControl(detail)"
                prop="add_name"
                label="替代物料规格"
                min-width="140"
                show-overflow-tooltip
              />
              <el-table-column v-if="!isQtyControl(detail)" label="替代用量" width="90">
                <template #default="{ row }">{{ row.add_qty || '—' }}</template>
              </el-table-column>
            </el-table>
          </div>
          <div v-if="canEdit && detail.status === 'cancelled'" class="mc-detail-actions">
            <el-button @click="detailOpen = false">关闭</el-button>
            <el-button
              type="warning"
              :loading="actingId === detail.id"
              @click="onRestore(detail)"
            >
              恢复草稿
            </el-button>
          </div>
        </template>
      </template>
    </el-drawer>

    <el-dialog
      v-model="formOpen"
      :title="form.mode === 'qty' ? '新建用量管制单' : '新建替代料管制单'"
      width="1200px"
      destroy-on-close
      class="mc-create-dialog"
    >
      <el-form label-width="100px" class="mc-create-form">
        <el-form-item label="管制单号">
          <el-input :model-value="form.control_no || '生成中…'" disabled />
        </el-form-item>
        <el-form-item label="选订单" required>
          <el-select
            v-model="form.so_no"
            filterable
            remote
            clearable
            :remote-method="searchOrders"
            :loading="soLoading"
            placeholder="输入销售订单号 / 客户搜索"
            style="width: 100%"
            @change="onSelectOrder"
          >
            <el-option
              v-for="o in soOptions"
              :key="o.so_no"
              :label="`${o.so_no} · ${o.customer_name || '—'}`"
              :value="o.so_no"
            />
          </el-select>
          <div v-if="soHint" class="mc-so-hint">{{ soHint }}</div>
        </el-form-item>
        <el-form-item label="机型" required>
          <div class="mc-model-pick">
            <el-select
              v-model="selectedModelCodes"
              multiple
              filterable
              clearable
              :disabled="!form.so_no"
              :loading="soLoading"
              placeholder="请指定机型（可多选，默认不选）"
              style="width: 100%"
            >
              <el-option
                v-for="p in productOptions"
                :key="p.code"
                :label="p.name ? `${p.code} · ${p.name}` : p.code"
                :value="p.code"
              />
            </el-select>
            <div class="mc-model-actions">
              <el-button
                link
                type="primary"
                size="small"
                :disabled="!productOptions.length"
                @click="selectAllModels"
              >
                全选本单机型
              </el-button>
              <el-button
                link
                size="small"
                :disabled="!selectedModelCodes.length"
                @click="selectedModelCodes = []"
              >
                清空
              </el-button>
              <span class="mc-file-hint">
                已选 {{ selectedModelCodes.length }} / {{ productOptions.length }}
              </span>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="类型" required>
          <el-radio-group v-model="form.mode" @change="onModeChange">
            <el-radio-button value="substitute">替代料</el-radio-button>
            <el-radio-button value="qty">变更用量</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="form.mode === 'qty' ? '用量明细' : '替代明细'" required>
          <div class="mc-line-toolbar">
            <el-button size="small" :disabled="!form.so_no" @click="onDownloadLinesTpl">
              下载明细模板
            </el-button>
            <el-button
              size="small"
              type="primary"
              plain
              :disabled="!form.so_no"
              :loading="linesImporting"
              @click="linesFileInput?.click()"
            >
              导入表格
            </el-button>
            <span class="mc-file-hint">
              {{
                form.mode === 'qty'
                  ? '先选订单；填主物料编码后自动带出规格与原用量，再填新用量'
                  : '先选订单与机型；填编码后自动带出规格，再填用量'
              }}
            </span>
            <input
              ref="linesFileInput"
              type="file"
              accept=".xlsx,.xlsm"
              style="display: none"
              @change="onImportLines"
            />
          </div>
          <div v-if="form.mode === 'qty'" class="mc-sub-table mc-qty-table">
            <div class="mc-sub-head mc-qty-head">
              <span>主物料编码</span>
              <span>规格</span>
              <span>原用量</span>
              <span>新用量</span>
              <span></span>
            </div>
            <div v-for="(line, i) in form.lines" :key="i" class="mc-sub-row mc-qty-row">
              <el-input
                v-model="line.main_code"
                placeholder="编码"
                :disabled="!form.so_no"
                @change="() => onQtyMainCodeChange(i)"
                @blur="() => onQtyMainCodeChange(i)"
              />
              <el-input v-model="line.main_name" placeholder="规格" disabled />
              <el-input-number
                v-model="line.main_qty"
                :min="0"
                controls-position="right"
                disabled
              />
              <el-input-number
                v-model="line.sub_qty"
                :min="0"
                controls-position="right"
                :disabled="!form.so_no"
              />
              <el-button :disabled="form.lines.length <= 1 || !form.so_no" @click="form.lines.splice(i, 1)">
                删
              </el-button>
            </div>
            <el-button
              size="small"
              type="primary"
              plain
              :disabled="!form.so_no"
              @click="form.lines.push(emptyLine())"
            >
              加一行
            </el-button>
          </div>
          <div v-else class="mc-sub-table">
            <div class="mc-sub-head">
              <span>主物料编码</span>
              <span>主物料规格描述</span>
              <span>用量</span>
              <span>替代物料编码</span>
              <span>替代物料规格描述</span>
              <span>用量</span>
              <span></span>
            </div>
            <div v-for="(line, i) in form.lines" :key="i" class="mc-sub-row">
              <el-input
                v-model="line.main_code"
                placeholder="编码"
                :disabled="!form.so_no"
                @input="() => scheduleSubCodeLookup(i, 'main')"
                @change="(v: string) => onSubCodeChange(i, 'main', v)"
                @blur="() => onSubCodeChange(i, 'main')"
                @keyup.enter="() => onSubCodeChange(i, 'main')"
              />
              <el-input v-model="line.main_name" placeholder="规格描述" readonly />
              <el-input-number
                v-model="line.main_qty"
                :min="0"
                controls-position="right"
                :disabled="!form.so_no"
              />
              <el-input
                v-model="line.sub_code"
                placeholder="编码"
                :disabled="!form.so_no"
                @input="() => scheduleSubCodeLookup(i, 'sub')"
                @change="(v: string) => onSubCodeChange(i, 'sub', v)"
                @blur="() => onSubCodeChange(i, 'sub')"
                @keyup.enter="() => onSubCodeChange(i, 'sub')"
              />
              <el-input v-model="line.sub_name" placeholder="规格描述" readonly />
              <el-input-number
                v-model="line.sub_qty"
                :min="0"
                controls-position="right"
                :disabled="!form.so_no"
              />
              <el-button :disabled="form.lines.length <= 1 || !form.so_no" @click="form.lines.splice(i, 1)">
                删
              </el-button>
            </div>
            <el-button
              size="small"
              type="primary"
              plain
              :disabled="!form.so_no"
              @click="form.lines.push(emptyLine())"
            >
              加一行
            </el-button>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="formOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="onSave(false)">保存草稿</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { usePagePerms } from '@/composables/usePagePerms'
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useTableLayout } from '@/composables/useTableLayout'
import TableLayoutDialog from '@/components/table/TableLayoutDialog.vue'
import {
  cancelMaterialControl,
  deleteMaterialControl,
  confirmMaterialControl,
  createMaterialControl,
  downloadLinesTemplate,
  fetchMaterialControls,
  fetchNextControlNo,
  lookupMaterialControlComponentQty,
  lookupMaterialControlMaterial,
  materialControlAttachmentUrl,
  parseMaterialControlLines,
  resolveMaterialControlSo,
  restoreMaterialControlDraft,
  updateMaterialControl,
} from '@/api/materialControls'
import { fetchSalesOrder, fetchSalesOrders, type SalesOrder } from '@/api/sales'
import { useAuthStore } from '@/stores/auth'
import type { MaterialControl, MaterialControlLineRow } from '@/types/materialControl'

const { canAdd, canEdit, canDelete, canAudit, canUnaudit, canExport, canOps } = usePagePerms('eng-material-control')



type ColDef = {
  key: string
  label: string
  prop?: string
  width: number
  align?: 'left' | 'center' | 'right'
  tooltip?: boolean
}

const COL_DEFS: ColDef[] = [
  { key: 'so_no', label: '销售订单号', prop: 'so_no', width: 130, tooltip: true },
  { key: 'model_code', label: '主件编码', prop: 'model_code', width: 130, tooltip: true },
  { key: 'model_name', label: '主件描述', prop: 'model_name', width: 140, tooltip: true },
  { key: 'remove_code', label: '主物料编码', prop: 'remove_code', width: 130, tooltip: true },
  { key: 'remove_name', label: '主物料规格', prop: 'remove_name', width: 120, tooltip: true },
  { key: 'type', label: '类型', width: 96 },
  { key: 'alt_or_qty', label: '替代 / 用量', width: 180, tooltip: true },
  { key: 'status', label: '状态', width: 88 },
  { key: 'control_no', label: '管制单号', prop: 'control_no', width: 130, tooltip: true },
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
  tableKey: 'engineering.material-control',
  defaultOrder: [...DEFAULT_ORDER],
  defaultWidths: { ...DEFAULT_WIDTHS },
})
const layoutDialogOpen = ref(false)
const visibleCols = computed(() =>
  layoutOrder.value.map((k) => colMeta[k]).filter((c): c is ColDef => !!c && isColVisible(c.key)),
)

const auth = useAuthStore()

const loading = ref(false)
const saving = ref(false)
const actingId = ref<number | null>(null)
const rows = ref<MaterialControl[]>([])
const status = ref('')
const keyword = ref('')

const lineRows = computed<MaterialControlLineRow[]>(() => {
  const out: MaterialControlLineRow[] = []
  for (const row of rows.value) {
    if (row.line_rows?.length) {
      for (const lr of row.line_rows) {
        const addCode = (lr.add_code || '').trim()
        const isQty =
          !!(lr as MaterialControlLineRow).is_qty_change ||
          (!addCode && !!(lr.remove_code || '').trim())
        const nq =
          Number((lr as MaterialControlLineRow).new_qty) ||
          Number((lr as { add_qty?: number }).add_qty) ||
          0
        const oq =
          Number((lr as MaterialControlLineRow).old_qty) ||
          Number((lr as { remove_qty?: number }).remove_qty) ||
          0
        out.push({ ...lr, is_qty_change: isQty, old_qty: oq, new_qty: nq })
      }
      continue
    }
    for (const g of detailGroups(row)) {
      for (const c of g.changes || []) {
        if (!(c.remove_code || '').trim() && !(c.add_code || '').trim()) continue
        const addCode = (c.add_code || '').trim()
        const isQty = !addCode && !!(c.remove_code || '').trim()
        out.push({
          control_id: row.id,
          control_no: row.control_no,
          so_no: row.so_no || '',
          status: row.status,
          model_code: g.model_code || row.model_code || '',
          model_name: g.model_name || '',
          remove_code: c.remove_code || '',
          remove_name: c.remove_name || '',
          add_code: addCode,
          add_name: c.add_name || '',
          is_qty_change: isQty || (row.control_type || '').includes('用量'),
          old_qty: Number(c.remove_qty) || 0,
          new_qty: Number(c.add_qty) || 0,
          control_qty: Number(c.control_qty) || 0,
          change_id: c.id,
          group_id: g.id ?? null,
        })
      }
    }
  }
  return out
})

function controlById(id: number) {
  return rows.value.find((r) => r.id === id) || null
}

function openDetailById(id: number) {
  const row = controlById(id)
  if (row) openDetail(row)
}

async function onConfirmById(id: number) {
  const row = controlById(id)
  if (row) await onConfirm(row)
}

async function onCancelById(id: number) {
  const row = controlById(id)
  if (row) await onCancel(row)
}

async function onDeleteById(id: number) {
  const row = controlById(id)
  if (row) await onDelete(row)
}

async function onRestoreById(id: number) {
  const row = controlById(id)
  if (row) await onRestore(row)
}
const detailOpen = ref(false)
const detail = ref<MaterialControl | null>(null)
/** 草稿且有权限：详情内可改 */
const detailEditable = computed(
  () => !!(canEdit.value && detail.value && detail.value.status === 'draft'),
)

const formOpen = ref(false)
const editingId = ref<number | null>(null)
/** 保存来源：详情抽屉内保存后不关闭抽屉 */
const saveFromDetail = ref(false)
const soLoading = ref(false)
const soHint = ref('')
const soOptions = ref<SalesOrder[]>([])
const productOptions = ref<Array<{ code: string; name: string; qty: number }>>([])
/** 新建/编辑时勾选的机型；默认空，不自动全选 */
const selectedModelCodes = ref<string[]>([])
const linesImporting = ref(false)
const linesFileInput = ref<HTMLInputElement | null>(null)
const detailLinesFileInput = ref<HTMLInputElement | null>(null)

type SubLine = {
  main_code: string
  main_name: string
  main_qty: number
  sub_code: string
  sub_name: string
  sub_qty: number
}

function emptyLine(): SubLine {
  return {
    main_code: '',
    main_name: '',
    main_qty: 0,
    sub_code: '',
    sub_name: '',
    sub_qty: 1,
  }
}

const form = reactive({
  control_no: '',
  so_no: '',
  product_code: '',
  product_name: '',
  /** substitute=换料；qty=只改用量（主料+新用量） */
  mode: 'substitute' as 'substitute' | 'qty',
  lines: [emptyLine()] as SubLine[],
})

function onModeChange() {
  form.lines = [emptyLine()]
}

const qtyLookupKey = new Map<number, string>()

async function onQtyMainCodeChange(index: number) {
  if (form.mode !== 'qty') return
  const line = form.lines[index]
  if (!line) return
  const code = (line.main_code || '').trim()
  const soNo = form.so_no.trim()
  if (!code || !soNo) return
  const key = `${soNo}::${code}`
  if (qtyLookupKey.get(index) === key && Number(line.main_qty) > 0) return
  try {
    const res = await lookupMaterialControlComponentQty(soNo, code)
    line.main_code = res.material_code || code
    line.main_name = (res.material_name || '').trim()
    line.main_qty = Number(res.qty) || 0
    qtyLookupKey.set(index, key)
  } catch (e) {
    line.main_name = ''
    line.main_qty = 0
    qtyLookupKey.delete(index)
    ElMessage.warning(e instanceof Error ? e.message : '未在订单 BOM 中找到该料号')
  }
}

async function fillOldQtyForLines() {
  if (form.mode !== 'qty' || !form.so_no.trim()) return
  for (let i = 0; i < form.lines.length; i++) {
    if ((form.lines[i].main_code || '').trim()) {
      await onQtyMainCodeChange(i)
    }
  }
}

const subLookupKey = new Map<string, string>()
const subLookupTimer = new Map<string, number>()

async function onSubCodeChange(index: number, side: 'main' | 'sub', raw?: string) {
  if (form.mode !== 'substitute') return
  const line = form.lines[index]
  if (!line) return
  const typed = raw !== undefined ? String(raw) : side === 'main' ? line.main_code : line.sub_code
  const code = (typed || '').trim()
  if (side === 'main') line.main_code = code
  else line.sub_code = code
  const soNo = form.so_no.trim()
  const mapKey = `${side}:${index}`
  if (!code) {
    if (side === 'main') line.main_name = ''
    else line.sub_name = ''
    subLookupKey.delete(mapKey)
    return
  }
  const cacheKey = `${soNo}::${code}`
  if (subLookupKey.get(mapKey) === cacheKey) {
    const cur = side === 'main' ? line.main_name : line.sub_name
    if ((cur || '').trim()) return
  }
  try {
    // 规格以货品档案为准；有订单时附带 so_no 顺便取 BOM 用量
    const res = await lookupMaterialControlMaterial(code, soNo || undefined)
    const name = (res.material_name || '').trim()
    if (!name) {
      throw new Error(`未找到料号 ${code} 的规格描述`)
    }
    if (side === 'main') {
      line.main_code = (res.material_code || code).trim() || code
      line.main_name = name
      if (!(Number(line.main_qty) > 0) && Number(res.qty) > 0) {
        line.main_qty = Number(res.qty) || 0
      }
    } else {
      line.sub_code = (res.material_code || code).trim() || code
      line.sub_name = name
    }
    subLookupKey.set(mapKey, cacheKey)
  } catch (e) {
    if (side === 'main') line.main_name = ''
    else line.sub_name = ''
    subLookupKey.delete(mapKey)
    ElMessage.warning(e instanceof Error ? e.message : '未找到该料号规格')
  }
}

function scheduleSubCodeLookup(index: number, side: 'main' | 'sub') {
  const mapKey = `${side}:${index}`
  const prev = subLookupTimer.get(mapKey)
  if (prev) window.clearTimeout(prev)
  const t = window.setTimeout(() => {
    subLookupTimer.delete(mapKey)
    void onSubCodeChange(index, side)
  }, 400)
  subLookupTimer.set(mapKey, t)
}

async function fillSubNamesForLines() {
  if (form.mode !== 'substitute') return
  for (let i = 0; i < form.lines.length; i++) {
    if ((form.lines[i].main_code || '').trim()) await onSubCodeChange(i, 'main')
    if ((form.lines[i].sub_code || '').trim()) await onSubCodeChange(i, 'sub')
  }
}

function isQtyControl(row: MaterialControl | null | undefined) {
  if (!row) return false
  if ((row.control_type || '').includes('用量')) return true
  for (const g of detailGroups(row)) {
    for (const c of g.changes || []) {
      if ((c.remove_code || '').trim() && !(c.add_code || '').trim()) return true
    }
  }
  return false
}

function statusLabel(s: string) {
  if (s === 'draft') return '草稿'
  if (s === 'active') return '已生效'
  if (s === 'cancelled') return '已取消'
  return s
}

function statusTag(s: string) {
  if (s === 'active') return 'success'
  if (s === 'cancelled') return 'info'
  return 'warning'
}

function detailGroups(row: MaterialControl) {
  if (row.groups?.length) return row.groups
  return [
    {
      model_code: row.model_code || '—',
      model_name: '',
      orders: row.orders || [],
      changes: row.changes || [],
    },
  ]
}

/** ECR 整单变更时常不填行级本批管制（全 0）；有分批数量时才显示该列 */
function groupHasBatchQty(g: { changes?: Array<{ control_qty?: number | null }> }) {
  return (g.changes || []).some((c) => Number(c.control_qty || 0) > 0)
}

function changeSummary(row: MaterialControl) {
  const groups = detailGroups(row)
  const pairs = new Set<string>()
  for (const g of groups) {
    for (const c of g.changes || []) {
      pairs.add(`${c.remove_code || '—'}→${c.add_code || '—'}`)
    }
  }
  return [...pairs].join('；') || '—'
}

function addSummary(row: MaterialControl) {
  const groups = detailGroups(row)
  const codes = new Set<string>()
  for (const g of groups) {
    for (const c of g.changes || []) {
      const code = (c.add_code || '').trim()
      if (code) codes.add(code)
    }
  }
  return [...codes].join('、') || '—'
}

function formatDt(v?: string | null) {
  if (!v) return '—'
  const d = new Date(v)
  if (Number.isNaN(d.getTime())) return String(v).replace('T', ' ').slice(0, 19)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

function attachmentHref(id: number) {
  const token = localStorage.getItem('ems_auth_token') ?? ''
  const base = materialControlAttachmentUrl(id)
  return token ? `${base}?access_token=${encodeURIComponent(token)}` : base
}

function selectAllModels() {
  selectedModelCodes.value = productOptions.value.map((p) => p.code)
}

function ensureProductOption(code: string, name = '', qty = 0) {
  const c = (code || '').trim()
  if (!c) return
  if (productOptions.value.some((p) => p.code === c)) return
  productOptions.value.push({ code: c, name: name || '', qty })
}

function resetForm() {
  form.control_no = ''
  form.so_no = ''
  form.product_code = ''
  form.product_name = ''
  form.mode = 'substitute'
  form.lines = [emptyLine()]
  soOptions.value = []
  productOptions.value = []
  selectedModelCodes.value = []
  soHint.value = ''
}

async function previewControlNo() {
  try {
    const res = await fetchNextControlNo()
    form.control_no = res.control_no || ''
  } catch {
    form.control_no = ''
  }
}

async function searchOrders(q: string) {
  const kw = (q || '').trim()
  soLoading.value = true
  try {
    const res = await fetchSalesOrders({ q: kw || undefined, page: 1, page_size: 30 })
    soOptions.value = res.items || []
  } catch {
    soOptions.value = []
  } finally {
    soLoading.value = false
  }
}

async function onSelectOrder(soNo: string, opts?: { preserveModels?: string[] }) {
  form.so_no = (soNo || '').trim()
  form.product_code = ''
  form.product_name = ''
  productOptions.value = []
  const preserve = (opts?.preserveModels || [])
    .map((x) => String(x || '').trim())
    .filter(Boolean)
  selectedModelCodes.value = []
  soHint.value = ''
  if (!form.so_no) return
  soLoading.value = true
  try {
    const hit = soOptions.value.find((o) => o.so_no === form.so_no)
    let detailSo: SalesOrder | null = hit || null
    if (!detailSo?.lines?.length && hit?.id) {
      detailSo = await fetchSalesOrder(hit.id)
    } else if (!detailSo) {
      const resolved = await resolveMaterialControlSo(form.so_no)
      form.so_no = resolved.so_no
      soHint.value = [
        resolved.customer_name ? `客户 ${resolved.customer_name}` : '',
        resolved.status ? `状态 ${resolved.status}` : '',
      ]
        .filter(Boolean)
        .join(' · ')
      productOptions.value = (resolved.groups || []).map((g) => ({
        code: g.model_code,
        name: g.model_name || '',
        qty: Number(g.qty) || 0,
      }))
    } else if (detailSo) {
      if (!soOptions.value.some((o) => o.so_no === detailSo!.so_no)) {
        soOptions.value = [detailSo, ...soOptions.value]
      }
      soHint.value = [
        detailSo.customer_name ? `客户 ${detailSo.customer_name}` : '',
        detailSo.status_name || detailSo.status || '',
      ]
        .filter(Boolean)
        .join(' · ')
      const seen = new Set<string>()
      productOptions.value = []
      for (const ln of detailSo.lines || []) {
        const code = (ln.material_code || '').trim()
        if (!code || seen.has(code)) continue
        seen.add(code)
        productOptions.value.push({
          code,
          name: (ln.material_name || ln.spec || '').trim(),
          qty: Number(ln.qty) || 0,
        })
      }
    }
    // 编辑草稿：保留原机型；新建：默认不选，避免整单机型全扩
    if (preserve.length) {
      for (const code of preserve) ensureProductOption(code)
      selectedModelCodes.value = [...new Set(preserve)]
    } else {
      selectedModelCodes.value = []
    }
    if (selectedModelCodes.value.length === 1) {
      const hitP = productOptions.value.find((p) => p.code === selectedModelCodes.value[0])
      form.product_code = selectedModelCodes.value[0]
      form.product_name = hitP?.name || ''
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载订单失败')
  } finally {
    soLoading.value = false
  }
}

async function onDownloadLinesTpl() {
  try {
    await downloadLinesTemplate(form.mode === 'qty' ? 'qty' : 'substitute')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '下载失败')
  }
}

async function onImportLines(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!form.so_no.trim()) {
    ElMessage.warning('请先选择销售订单')
    return
  }
  linesImporting.value = true
  try {
    const res = await parseMaterialControlLines(file)
    const mapped = (res.lines || []).map((l) => ({
      main_code: l.main_code || '',
      main_name: l.main_name || '',
      main_qty: Number(l.main_qty) || 0,
      sub_code: l.sub_code || '',
      sub_name: l.sub_name || '',
      sub_qty: Number(l.sub_qty) || 0,
    }))
    if (!mapped.length) {
      ElMessage.warning('表格没有有效行')
      return
    }
    form.lines = mapped
    if (form.mode === 'qty') {
      await fillOldQtyForLines()
    } else {
      await fillSubNamesForLines()
    }
    ElMessage.success(`已导入 ${mapped.length} 行，可继续手工修改`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '导入失败')
  } finally {
    linesImporting.value = false
  }
}

function openCreate() {
  editingId.value = null
  saveFromDetail.value = false
  resetForm()
  formOpen.value = true
  void previewControlNo()
  void searchOrders('')
}

function fillFormFromRow(row: MaterialControl) {
  editingId.value = row.id
  form.control_no = row.control_no
  form.so_no = row.so_no || (row.orders || [])[0]?.purchase_no || ''
  const groups = detailGroups(row)
  const g0 = groups[0]
  form.product_code = g0?.model_code || row.model_code || ''
  form.product_name = g0?.model_name || ''
  productOptions.value = []
  const modelCodes: string[] = []
  for (const g of groups) {
    const code = (g.model_code || '').trim()
    if (!code) continue
    ensureProductOption(code, g.model_name || '', 0)
    modelCodes.push(code)
  }
  if (!modelCodes.length && form.product_code) {
    ensureProductOption(form.product_code, form.product_name, 0)
    modelCodes.push(form.product_code)
  }
  selectedModelCodes.value = [...new Set(modelCodes)]
  const lines: SubLine[] = []
  let qtyHits = 0
  let subHits = 0
  const seenLine = new Set<string>()
  for (const g of groups) {
    for (const c of g.changes || []) {
      const addCode = (c.add_code || '').trim()
      const removeCode = (c.remove_code || '').trim()
      const lineKey = `${removeCode}|${addCode}|${c.remove_qty}|${c.add_qty}`
      if (seenLine.has(lineKey)) continue
      seenLine.add(lineKey)
      if (removeCode && !addCode) qtyHits += 1
      else if (addCode) subHits += 1
      lines.push({
        main_code: c.remove_code || '',
        main_name: c.remove_name || '',
        main_qty: Number(c.remove_qty) || 0,
        sub_code: c.add_code || '',
        sub_name: c.add_name || '',
        sub_qty: Number(c.add_qty) || Number(c.remove_qty) || 0,
      })
    }
  }
  form.mode =
    (row.control_type || '').includes('用量') || (qtyHits > 0 && subHits === 0) ? 'qty' : 'substitute'
  form.lines = lines.length ? lines : [emptyLine()]
  soHint.value = form.so_no ? `销售订单 ${form.so_no}` : ''
  if (form.so_no) {
    soOptions.value = [
      { id: row.so_id || 0, so_no: form.so_no, customer_name: '', order_kind: 'sales', status: '' },
    ]
  }
}

async function openDetail(row: MaterialControl) {
  detail.value = row
  detailOpen.value = true
  saveFromDetail.value = false
  if (canEdit.value && row.status === 'draft') {
    fillFormFromRow(row)
    saveFromDetail.value = true
    const preserveModels = [...selectedModelCodes.value]
    await searchOrders(form.so_no || '')
    if (form.so_no) await onSelectOrder(form.so_no, { preserveModels })
  } else {
    editingId.value = null
  }
}

function onDetailClosed() {
  if (!formOpen.value) {
    editingId.value = null
    saveFromDetail.value = false
  }
  detail.value = null
}

async function onSaveDraft() {
  saveFromDetail.value = true
  await onSave(true)
}

async function onConfirmFromDetail() {
  if (!detail.value) return
  // 审核前先保存当前修改，避免漏存
  saveFromDetail.value = true
  const ok = await onSave(true)
  if (ok === false) return
  const row = controlById(detail.value.id) || detail.value
  await onConfirm(row)
  const latest = controlById(row.id)
  if (latest) {
    detail.value = latest
    if (latest.status !== 'draft') {
      editingId.value = null
      saveFromDetail.value = false
    }
  }
}

function buildPayload() {
  const soNo = form.so_no.trim()
  const isQty = form.mode === 'qty'
  const changes = form.lines
    .filter((l) => (isQty ? l.main_code.trim() : l.main_code.trim() || l.sub_code.trim()))
    .map((l) =>
      isQty
        ? {
            control_qty: 0,
            remove_code: l.main_code.trim(),
            remove_name: l.main_name.trim(),
            remove_qty: Number(l.main_qty) || 0,
            remove_refdes: null,
            add_code: '',
            add_name: '',
            add_qty: Number(l.sub_qty) || 0,
            add_refdes: null,
            remark: null,
          }
        : {
            control_qty: 0,
            remove_code: l.main_code.trim(),
            remove_name: l.main_name.trim(),
            remove_qty: Number(l.main_qty) || 0,
            remove_refdes: null,
            add_code: l.sub_code.trim(),
            add_name: l.sub_name.trim(),
            add_qty: Number(l.sub_qty) || 0,
            add_refdes: null,
            remark: null,
          },
    )
  // 只为勾选机型生成分组（可多选；未勾选则空，由 onSave 拦截）
  const picked = new Set(selectedModelCodes.value.map((x) => String(x || '').trim()).filter(Boolean))
  const products = productOptions.value.filter((p) => picked.has(p.code))
  for (const code of picked) {
    if (!products.some((p) => p.code === code)) {
      products.push({ code, name: '', qty: 0 })
    }
  }
  return {
    so_no: soNo,
    control_no: form.control_no.trim() || undefined,
    control_type: isQty ? '变更用量' : '替代料管制',
    groups: products
      .map((p) => ({
        model_code: p.code || soNo,
        model_name: p.name || '',
        orders: [{ purchase_no: soNo, order_qty: Number(p.qty) || 0, control_qty: 0 }],
        changes,
      }))
      .filter((g) => g.changes.length),
  }
}

/** @returns false 校验/保存失败；true 成功 */
async function onSave(keepDetailOpen = false): Promise<boolean> {
  if (!form.so_no.trim()) {
    ElMessage.warning('请选择销售订单')
    return false
  }
  if (!selectedModelCodes.value.length) {
    ElMessage.warning('请指定机型（可多选；需要整单时点「全选本单机型」）')
    return false
  }
  const payload = buildPayload()
  if (!payload.so_no) {
    ElMessage.warning('请选择销售订单')
    return false
  }
  if (!payload.groups.length) {
    ElMessage.warning(form.mode === 'qty' ? '请至少填写一行主物料与新用量' : '请至少填写一行主物料与替代物料')
    return false
  }
  for (const g of payload.groups) {
    for (const c of g.changes) {
      if (form.mode === 'qty') {
        if (!c.remove_code || !(Number(c.add_qty) > 0)) {
          ElMessage.warning('变更用量：每行请填写主物料编码和新用量')
          return false
        }
      } else if (!c.remove_code || !c.add_code) {
        ElMessage.warning('每行请同时填写主物料编码和替代物料编码')
        return false
      }
    }
  }
  saving.value = true
  try {
    const id = editingId.value
    if (id) {
      await updateMaterialControl(id, payload)
    } else {
      await createMaterialControl(payload)
    }
    ElMessage.success('已保存草稿')
    if (!keepDetailOpen && !saveFromDetail.value) {
      formOpen.value = false
    }
    await loadList()
    if (keepDetailOpen || saveFromDetail.value) {
      const sid = id || detail.value?.id
      if (sid) {
        const latest = controlById(sid)
        if (latest) {
          detail.value = latest
          if (latest.status === 'draft') fillFormFromRow(latest)
          detailOpen.value = true
        }
      }
    }
    return true
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '保存失败')
    return false
  } finally {
    saving.value = false
  }
}

async function onConfirm(row: MaterialControl) {
  const groups = detailGroups(row)
  const batches: Array<{ qty: number; text: string }> = []
  for (const g of groups) {
    for (const c of g.changes || []) {
      const bq = Number(c.control_qty) || 0
      if (bq > 0) {
        batches.push({
          qty: bq,
          text: `${bq}套 ${c.remove_refdes || '—'}：${c.remove_code}→${c.add_code}`,
        })
      }
    }
  }
  const oq = Math.max(0, ...groups.flatMap((g) => (g.orders || []).map((o) => Number(o.order_qty) || 0)), 0)
  const isPartial =
    batches.length > 1 || (oq > 0 && batches.length >= 1 && batches.some((b) => b.qty < oq * 0.98))
  const tip = isPartial
    ? `本单疑似分批管制${oq ? `（工单总量 ${oq}）` : ''}：\n${batches
        .slice(0, 6)
        .map((b) => b.text)
        .join('\n')}${batches.length > 6 ? '\n…' : ''}\n\n确认后仅备案标记，不会把各组换料套到整份订单 BOM。`
    : `审核生效「${row.control_no}」？将只修改销售订单 ${row.so_no || '—'} 的专属 BOM，不影响其它销售订单。`

  try {
    await ElMessageBox.confirm(tip, '审核生效', { type: 'warning' })
  } catch {
    return
  }
  actingId.value = row.id
  try {
    const res = await confirmMaterialControl(row.id)
    const applied = res.confirm_applied?.length ? res.confirm_applied.join('、') : ''
    const skipDone = res.confirm_skipped_inactive?.length
      ? `已跳过非在制 ${res.confirm_skipped_inactive.length} 单`
      : ''
    const skipBom = res.confirm_skipped_no_bom?.length
      ? `在制无 BOM 未改料 ${res.confirm_skipped_no_bom.join('、')}`
      : ''
    const extra = [skipDone, skipBom].filter(Boolean).join('；')
    let kitMsg = ''
    if (res.kit_rerun) {
      const shortN = Number(res.kit_shortage_count) || 0
      const lab = res.mc_kit_status_label || (shortN > 0 ? '部分齐' : '齐套')
      kitMsg = `；已联动重算齐套：${lab}，缺料 ${shortN} 项`
    } else if (res.kit_skip_reason) {
      kitMsg = `；齐套未重算：${res.kit_skip_reason}`
    }
    ElMessage.success(
      (extra ? `已审核生效：${applied || '—'}${extra ? `（${extra}）` : ''}` : '已审核生效并写入订单专属 BOM') +
        kitMsg,
    )
    await loadList()
    if (detailOpen.value) {
      const latest = controlById(row.id)
      if (latest) detail.value = latest
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '审核失败')
  } finally {
    actingId.value = null
  }
}

async function askActionPassword(title: string): Promise<string | null> {
  try {
    const { value } = await ElMessageBox.prompt('请输入操作密码后继续', title, {
      inputType: 'password',
      inputPlaceholder: '操作密码',
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      inputValidator: (v) => (!!v && !!String(v).trim() ? true : '请输入密码'),
    })
    return String(value || '').trim()
  } catch {
    return null
  }
}

async function onCancel(row: MaterialControl) {
  try {
    await ElMessageBox.confirm(
      `撤销「${row.control_no}」将回滚其 BOM 变更（若已生效）。是否继续？`,
      '撤销管制',
      { type: 'warning' },
    )
  } catch {
    return
  }
  const password = await askActionPassword('撤销管制 · 验证密码')
  if (!password) return
  actingId.value = row.id
  try {
    await cancelMaterialControl(row.id, password)
    ElMessage.success('已撤销；若订单无其他生效管制，订单列表将不再显示管制')
    await loadList()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '撤销失败')
  } finally {
    actingId.value = null
  }
}

async function onRestore(row: MaterialControl) {
  try {
    await ElMessageBox.confirm(
      `将「${row.control_no}」恢复为草稿？恢复后可修改明细，再审核生效。`,
      '恢复草稿',
      { type: 'warning', confirmButtonText: '恢复', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  actingId.value = row.id
  try {
    await restoreMaterialControlDraft(row.id)
    ElMessage.success('已恢复为草稿，可修改后审核生效')
    await loadList()
    const latest = controlById(row.id)
    if (latest) {
      openDetail(latest)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '恢复失败')
  } finally {
    actingId.value = null
  }
}

async function onDelete(row: MaterialControl) {
  try {
    await ElMessageBox.confirm(`删除「${row.control_no}」后不可恢复，是否继续？`, '删除管制单', {
      type: 'warning',
    })
  } catch {
    return
  }
  const password = await askActionPassword('删除管制 · 验证密码')
  if (!password) return
  actingId.value = row.id
  try {
    await deleteMaterialControl(row.id, password)
    ElMessage.success('已删除')
    detailOpen.value = false
    await loadList()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  } finally {
    actingId.value = null
  }
}

async function loadList() {
  loading.value = true
  try {
    rows.value = await fetchMaterialControls({
      status: status.value || undefined,
      keyword: keyword.value || undefined,
    })
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(loadList)
</script>

<style scoped>
.mc-page {
  height: 100%;
  max-height: var(--ems-content-h);
  overflow: hidden;
}
.mc-toolbar {
  flex-wrap: wrap;
}
.mc-title {
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
  margin-right: 4px;
}
.mc-sub {
  flex: 1;
  min-width: 180px;
  color: var(--erp-text-muted);
  font-size: 12px;
}
.mc-toolbar-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
  margin-left: auto;
}
.mc-filter {
  margin-bottom: 0;
}
.mc-dyn-row {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 6px;
}
.mc-change-block {
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 8px;
}
.mc-warn-list {
  margin: 6px 0 0;
  padding-left: 18px;
}
.mc-file-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.mc-file-hint {
  font-size: 12px;
  color: var(--erp-text-muted);
}
.mc-groups {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.mc-group-card {
  border: 1px solid var(--el-border-color);
  border-radius: 8px;
  padding: 10px;
  background: var(--el-fill-color-blank);
}
.mc-group-head {
  display: flex;
  gap: 8px;
  margin-bottom: 8px;
}
.mc-sub-label {
  font-size: 12px;
  color: var(--erp-text-muted);
  margin: 8px 0 4px;
}
.mc-qty-hint {
  font-size: 12px;
  color: var(--erp-text-muted);
  white-space: nowrap;
}
.mc-so-hint {
  margin-top: 6px;
  font-size: 12px;
  color: var(--erp-text-muted);
}
.mc-model-pick {
  width: 100%;
}
.mc-model-pick :deep(.el-select__selection) {
  flex-wrap: wrap;
}
.mc-model-pick :deep(.el-select__selected-item) {
  max-width: 100%;
}
.mc-model-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
}
.mc-line-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}
.mc-sub-table {
  width: 100%;
}
.mc-sub-head,
.mc-sub-row {
  display: grid;
  grid-template-columns: 1.1fr 1.4fr 90px 1.1fr 1.4fr 90px 48px;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}
.mc-sub-head {
  font-size: 12px;
  color: var(--erp-text-muted);
  font-weight: 600;
}
.mc-sub-row :deep(.el-input-number) {
  width: 90px;
}
.mc-create-form :deep(.el-form-item) {
  margin-bottom: 18px;
}
.mc-qty-head,
.mc-qty-row {
  grid-template-columns: 1.1fr 1.4fr 110px 110px 48px !important;
}
.mc-qty-row :deep(.el-input-number) {
  width: 110px;
}
.mc-detail-meta {
  margin-bottom: 12px;
}
.mc-detail-tip {
  margin-bottom: 12px;
}
.mc-detail-form {
  margin-top: 4px;
}
.mc-detail-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--el-border-color);
  position: sticky;
  bottom: 0;
  background: var(--el-bg-color);
  z-index: 1;
}
.mc-group-view {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--el-border-color);
}
.mc-group-view h4 {
  margin: 0 0 8px;
  font-size: 14px;
}
.mc-change-table :deep(.cell) {
  white-space: normal;
  line-height: 1.4;
}
.mc-refdes {
  display: block;
  white-space: normal;
  word-break: break-word;
  line-height: 1.45;
}
</style>
