export interface SrmOrder {
  id: number
  line_key: string
  purchase_no: string
  workorder_no?: string | null
  data_source?: string | null
  purchase_seq?: string | null
  purchase_phase_seq?: string | null
  product_goods_no?: string | null
  product_goods_name?: string | null
  product_spec?: string | null
  batch_pur_qty: number
  output_qty: number
  delivery_qty: number
  receive_qty: number
  un_receive_qty: number
  purchase_date?: string | null
  expect_arrival_date?: string | null
  srm_status_name?: string | null
  /** 内部统一状态：open | partial | closed | cancelled */
  internal_status?: string
  /** 内部统一状态中文：进行中 / 部分交付 / 已结案 / 已取消 */
  internal_status_label?: string
  is_completed: boolean
  customer_id?: string | null
  customer_name?: string | null
  /** 客户代码，如 A139 */
  customer_code?: string | null
  remark?: string | null
  collected_sets_qty: number
  customer_kit_status?: string | null
  customer_kit_status_label?: string | null
  pick_smt?: string
  pick_smt_label?: string
  pick_smt_doc_id?: number
  pick_dip?: string
  pick_dip_label?: string
  pick_dip_doc_id?: number
  pick_assy?: string
  pick_assy_label?: string
  pick_assy_doc_id?: number
  customer_kitted_at?: string | null
  pending_ship_qty: number
  shipped_local_qty: number
  /** 待审出库数量 */
  awaiting_ship_qty?: number
  /** 今日已发 */
  shipped_today_qty?: number
  /** 未入库 = 未收 − 入库（入库=待发+已发） */
  stock_balance_qty?: number
  /** board=PCBA包装→包装列；finished=整机包装→整机包装列 */
  order_category?: string
  /** SMT-AOI 已测试板数（按采购单汇总，随 AOI 同步更新） */
  aoi_test_qty?: number
  /** SMT-AOI T面已测板数 */
  aoi_t_qty?: number
  /** SMT-AOI B面已测板数 */
  aoi_b_qty?: number
  /** 插件AOI 已测板数 */
  pre_oven_aoi_qty?: number
  /** 炉后AOI 已测板数 */
  post_oven_aoi_qty?: number
  /** 插件工序扫码数 */
  plugin_qty?: number
  /** 后焊工序扫码数（手工；不含机台炉后） */
  post_solder_qty?: number
  /** ICT 已测试板数（按采购单汇总，随 ICT 同步更新） */
  ict_test_qty?: number
  /** ATE 已测试板数（按采购单汇总） */
  ate_test_qty?: number
  /** 涂覆上板扫码数 */
  coating_load_qty?: number
  /** 涂覆QC检验扫码数 */
  coating_qty?: number
  /** QA 工序扫码数 */
  qa_qty?: number
  /** 包装（涂覆后）工序扫码数 */
  packing_qty?: number
  prep_qty?: number
  /** 成型人工确认：pending | done */
  prep_status?: string
  prep_confirmed_by?: string
  prep_confirmed_at?: string | null
  burn_qty?: number
  assy_qty?: number
  assy_fct_qty?: number
  /** 组装老化扫码数 */
  assy_aging_qty?: number
  stuck_label?: string
  stuck_path?: string
  stuck_station?: string
  /** 本系统销售订单 id（有则点单号可开主链） */
  so_id?: number | null
  /** MC 齐套状态（订单进度齐套列） */
  mc_kit_status?: string
  mc_kit_status_label?: string
  material_lock_status?: string
  material_lock_status_label?: string
  material_lock_no?: string
  mo_id?: number | null
  mo_no?: string
  /** 下达时间（加工单创建时间） */
  pmc_released_at?: string | null
  /** PMC 订单清尾告警（剩余≤24h / 已超期） */
  clearance_alert?: boolean
  clearance_alert_level?: string
  clearance_remain_hours?: number | null
  clearance_due_at?: string | null
  clearance_remain_qty?: number
  clearance_edge_label?: string
  clearance_overdue_label?: string
  clearance_path?: string
  clearance_item_id?: number | null
  /** 进度口径已领（含线边已够），全链路「已领」列用此值 */
  mo_issued_sets?: number
  /** 加工单账面发料套数（仅发料单折算） */
  mo_issued_sets_book?: number
  mo_fg_qty?: number
  mo_qty?: number
  is_controlled?: boolean
  control_nos?: string[]
  control_draft_nos?: string[]
  has_control?: boolean
  /** 下单日期在近 3 个自然日内 */
  is_new_order?: boolean
  /** processing=加工订单；expense=费用订单（钢网/治具等） */
  biz_kind?: string
  biz_kind_label?: string
  /** 机型工艺流程图（仅展示，不参与扫码卡控） */
  model_flow_configured?: boolean
  model_flow_steps?: string[]
  model_flow_col_keys?: string[]
  /** 如：上料 → SPI → SMT → 成型 */
  model_flow_display?: string
  /** 是否已进入计划池/正式排产（按订单行） */
  in_plan?: boolean
  /** pending=待转计划；done=已转计划 */
  plan_status?: string
  plan_status_label?: string
}

export interface OrderFilters {
  customer_id?: string
  keyword?: string
  completed?: string
  srm_status?: string
  receive_filter?: string
  date_from?: string
  date_to?: string
  /** purchase=下单日期，expect=交期 */
  date_field?: 'purchase' | 'expect' | string
  controlled?: string
  /** 仅近 3 天新订单 */
  new_only?: boolean | string
  /** all | processing | expense；列表默认 processing */
  biz_kind?: string
  /** all | has | missing：工单号筛选 */
  workorder_filter?: string
  /** all | has_ate | no_ate | has_ict | no_ict | has_aoi | no_aoi：测试数据筛选 */
  device_data?: string
  /** 销售订单 id：服务端投影并筛本单 */
  so_id?: number | string
  /** 精确销售/采购单号（板码认单，与 model_code 联用） */
  purchase_no?: string
  /** 精确料号/机型（板码认单） */
  model_code?: string
  /** 精确订单数量（板码认单：打印区间批量，同单同料多行区分） */
  batch_pur_qty?: number | string
  /** 精确进度行键（板码认单优先） */
  line_key?: string
  /** false=跳过 AOI/ICT/工序/工装汇总（静默刷新减负）；入库数量仍返回 */
  include_device_stats?: boolean | string
}

export interface ManualOrderInput {
  customer_name: string
  purchase_no: string
  purchase_seq?: string
  product_goods_no?: string
  product_goods_name?: string
  product_spec?: string
  batch_pur_qty: number
  purchase_date?: string
  expect_arrival_date?: string
  remark?: string
}

export interface StatusOption {
  name: string
  count: number
}

export interface CustomerOption {
  id: string
  name: string
  /** 客户代码，如 A061；来自 ems:A061 或主数据 */
  code?: string
  enabled?: boolean
}

export interface ScanRecord {
  id: number
  barcode: string
}

export interface ScanResult {
  pending_ship_qty: number
  shipped_local_qty: number
  order_qty: number
  message?: string
  line_key?: string | null
  purchase_no?: string | null
  product_goods_no?: string | null
  box_id?: number | null
  box_no?: string | null
  box_qty?: number | null
  box_qty_target?: number | null
  box_sealed?: boolean | null
}

export interface ShipmentResult {
  id: number
  shipment_no: string
  line_key?: string
  purchase_no?: string
  qty: number
  ship_date?: string
  box_count?: number
}
