export interface MaterialControlOrder {
  id?: number
  group_id?: number | null
  purchase_no: string
  line_key?: string | null
  /** 工单总量（如 10000） */
  order_qty: number
  /** 合计管制套数（各换料行本批数量之和） */
  control_qty: number
}

export interface MaterialControlChange {
  id?: number
  group_id?: number | null
  /** 本批从订单中抽出的管制套数（如三行各 500） */
  control_qty: number
  /** 被替代料编码 */
  remove_code: string
  /** 被替代料描述 */
  remove_name?: string
  remove_qty: number
  remove_refdes?: string | null
  /** 替代料编码 */
  add_code: string
  /** 替代料描述 */
  add_name?: string
  add_qty: number
  add_refdes?: string | null
  remark?: string | null
}

export interface MaterialControlGroup {
  id?: number | null
  /** 主件编码 */
  model_code: string
  /** 主件描述 */
  model_name?: string
  sort_order?: number
  orders: MaterialControlOrder[]
  changes: MaterialControlChange[]
}

/** 列表平铺行（图示六列） */
export interface MaterialControlLineRow {
  control_id: number
  control_no: string
  so_no: string
  status: string
  model_code: string
  model_name: string
  remove_code: string
  remove_name: string
  add_code: string
  add_name: string
  /** 变更用量：无替代编码，仅改新用量 */
  is_qty_change?: boolean
  old_qty?: number | null
  new_qty?: number
  control_qty?: number
  change_id?: number
  group_id?: number | null
}

export interface MaterialControl {
  id: number
  control_no: string
  /** 销售订单号（一单只服务一个销售订单） */
  so_no?: string
  so_id?: number | null
  model_code: string
  control_type: string
  reason?: string | null
  ecn_no?: string | null
  attachment_path?: string | null
  attachment_name?: string | null
  status: 'draft' | 'active' | 'cancelled' | string
  created_by?: string | null
  confirmed_by?: string | null
  confirmed_at?: string | null
  cancelled_by?: string | null
  cancelled_at?: string | null
  created_at?: string | null
  updated_at?: string | null
  groups?: MaterialControlGroup[]
  orders: MaterialControlOrder[]
  changes: MaterialControlChange[]
  line_rows?: MaterialControlLineRow[]
  confirm_applied?: string[]
  confirm_skipped_inactive?: string[]
  confirm_skipped_no_bom?: string[]
  /** 审核生效后联动齐套 */
  kit_rerun?: boolean
  kit_skip_reason?: string
  kit_shortage_count?: number | null
  kit_ready_count?: number | null
  kit_line_count?: number | null
  kit_order_count?: number | null
  mc_kit_status?: string
  mc_kit_status_label?: string
}

export interface MaterialControlGroupInput {
  model_code: string
  model_name?: string
  orders: Array<{ purchase_no: string; order_qty?: number; control_qty: number }>
  changes: Array<{
    control_qty?: number
    remove_code?: string
    remove_name?: string
    remove_qty?: number
    remove_refdes?: string | null
    add_code?: string
    add_name?: string
    add_qty?: number
    add_refdes?: string | null
    remark?: string | null
  }>
}

export interface MaterialControlCreateInput {
  /** 空则后端自动生成 */
  control_no?: string
  /** 销售订单号，必填 */
  so_no: string
  control_type?: string
  reason?: string | null
  ecn_no?: string | null
  groups: MaterialControlGroupInput[]
}

export interface MaterialControlSoResolve {
  so_id: number
  so_no: string
  external_po_no?: string
  customer_name?: string
  status?: string
  order_category?: string
  groups: Array<{
    model_code: string
    model_name?: string
    qty?: number
    bom_model_id?: number | null
    bom_no?: string
    orders: Array<{ purchase_no: string; order_qty: number; control_qty: number }>
    changes: MaterialControlGroupInput['changes']
  }>
}

export interface MaterialControlParseResult {
  source?: string
  warnings: string[]
  raw_text_preview?: string
  fields: {
    control_no?: string
    model_code?: string
    control_type?: string
    reason?: string | null
    ecn_no?: string | null
    groups?: MaterialControlGroupInput[]
    orders?: Array<{ purchase_no: string; order_qty?: number; control_qty: number }>
    changes?: MaterialControlGroupInput['changes']
  }
}

export interface MaterialControlImportResult {
  created_count: number
  error_count: number
  created: MaterialControl[]
  errors: string[]
}

export interface YonglianEcnMatchedOrder {
  purchase_no: string
  qty: number
  customer_id?: string
  customer_name?: string
  product_goods_no?: string
  product_goods_name?: string
  selected?: boolean
  from_sheet?: boolean
}

export interface YonglianEcnParseResult {
  source?: string
  filename?: string
  model_code: string
  model_name?: string
  ecn_date?: string
  suggested_control_no: string
  control_type?: string
  reason?: string
  changes: MaterialControlGroupInput['changes']
  matched_orders: YonglianEcnMatchedOrder[]
  explicit_purchase_nos?: string[]
  warnings: string[]
  message?: string
}

export interface YonglianEcnImportResult {
  ok: boolean
  message: string
  control: MaterialControl
  preview_warnings?: string[]
}
