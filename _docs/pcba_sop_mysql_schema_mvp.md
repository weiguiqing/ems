# PCBA 加工业务系统 — MySQL 目标库设计（SOP / MVP）

> 原则：以**工单 `work_order`** 为数据主线；销售订单 → 工程 → PMC → 采购 → 仓库扫码 → 车间扫码报工 → 品质 → 出货 → 结案。  
> 无关模块（财务总账、人事考勤、委外全链、售前询价报价、样本/备货等）**本期不建表、侧栏删除**。  
> 引擎：MySQL 8.0+，`utf8mb4` / `InnoDB`。主键统一 `BIGINT` 自增；时间用 `DATETIME(3)`；金额/数量用 `DECIMAL`。

---

## 0. 模块与侧栏顺序（前端必须按此）

| 序 | 模块 | 角色 | 核心表 |
|----|------|------|--------|
| 1 | 业务 | sales | customer, sales_order*, so_file |
| 2 | 工程 | eng | bom_*, dfm_review, tooling, smt_program, first_article |
| 3 | PMC | pmc | order_review, mrp_*, schedule_*, **work_order** |
| 4 | 采购 | purchasing | supplier, purchase_* |
| 5 | 仓库【扫码】 | warehouse / iqc | material_lot, barcode_*, stock_*, inbound/pick/issue |
| 6 | 生产车间【扫码】 | production | wo_station_report, pcba_sn, sn_process_log |
| 7 | 品质 | iqc / oqc / quality | iqc_*, defect_*, repair_*, oqc_* |
| 8 | 出货 | warehouse / sales | ship_plan, pack_box*, ship_outbound |
| 9 | 结案报表 | pmc / admin | wo_close, daily_report, exception_ticket |
| — | 系统 | admin | sys_user, sys_role, sys_permission |

---

## 1. 系统与权限

### 1.1 `sys_user`
| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| id | BIGINT | PK AI | |
| username | VARCHAR(64) | UK NOT NULL | 登录名 |
| password_hash | VARCHAR(255) | NOT NULL | |
| display_name | VARCHAR(64) | | |
| role_code | VARCHAR(32) | NOT NULL, IDX | sales/eng/pmc/purchasing/warehouse/iqc/production/oqc/admin |
| is_active | TINYINT(1) | DEFAULT 1 | |
| created_at / updated_at | DATETIME(3) | | |

### 1.2 `sys_role` / `sys_role_menu`
| 表 | 关键字段 | 说明 |
|----|----------|------|
| sys_role | id, code UK, name | 角色 |
| sys_role_menu | id, role_id FK→sys_role, menu_key | 菜单权限键（与侧栏 key 对齐） |

---

## 2. 业务模块

### 2.1 `customer` 客户档案
| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| id | BIGINT | PK | |
| code | VARCHAR(64) | UK | 客户代码 |
| name | VARCHAR(128) | NOT NULL | |
| contact / phone / address | VARCHAR | | |
| remark | VARCHAR(512) | | |
| created_at / updated_at | DATETIME(3) | | |

### 2.2 `sales_order` 客户订单
| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| id | BIGINT | PK | |
| so_no | VARCHAR(64) | UK | 客户订单号 |
| customer_id | BIGINT | FK→customer.id | |
| customer_name | VARCHAR(128) | | 冗余 |
| order_type | VARCHAR(16) | | sample打样 / batch批量 |
| delivery_date | DATE | | 交期 |
| status | VARCHAR(24) | IDX | draft/confirmed/in_prod/shipped/closed/void |
| material_source | VARCHAR(16) | | 客供/采购/部分采购 |
| remark | VARCHAR(512) | | |
| created_by | VARCHAR(64) | | |
| created_at / updated_at | DATETIME(3) | | |

### 2.3 `sales_order_line` 订单行
| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| id | BIGINT | PK | |
| so_id | BIGINT | FK→sales_order.id, IDX | |
| line_no | INT | | |
| product_model | VARCHAR(128) | NOT NULL, IDX | **产品型号** |
| product_name | VARCHAR(256) | | |
| qty | DECIMAL(18,4) | NOT NULL | **数量** |
| unit | VARCHAR(16) | DEFAULT 'PCS' | |
| delivery_date | DATE | | 行交期，可空=用头 |
| bom_id | BIGINT | FK→bom_header.id NULL | |
| remark | VARCHAR(256) | | |

### 2.4 `sales_order_process` 工艺要求（下单选定）
| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| id | BIGINT | PK | |
| so_id | BIGINT | FK→sales_order.id, UK(so_id) | 整单工艺 |
| normal_steps_json | JSON | NOT NULL | 正常工序勾选 {W01:true,...} |
| special_coating | TINYINT(1) | 三防 |
| special_wash | TINYINT(1) | **洗板** |
| special_burn | TINYINT(1) | 烧录 |
| special_fct | TINYINT(1) | FCT |
| special_aging | TINYINT(1) | 老化（可选） |
| special_bga | TINYINT(1) | BGA（可选） |
| mrs_route_json | JSON | | 归一后的 MRS 路线快照 |
| confirmed | TINYINT(1) | DEFAULT 0 | 审核后锁定 |

### 2.5 `sales_order_file` 客户资料
| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| id | BIGINT | PK | |
| so_id | BIGINT | FK, IDX | |
| file_type | VARCHAR(32) | | gerber / bom / placement(坐标) / other |
| file_name | VARCHAR(256) | | |
| file_path | VARCHAR(512) | | 存储路径 |
| version | VARCHAR(32) | | |
| uploaded_by / uploaded_at | | | |

---

## 3. 工程模块

### 3.1 `bom_header` / `bom_line` BOM 版本
**bom_header**: id, bom_no UK, product_model IDX, version, status(draft/released/obsolete), customer_id, so_id NULL, created_at  
**bom_line**: id, bom_id FK, seq, material_code IDX, material_name, spec, qty DECIMAL, unit, loss_rate DECIMAL(5,4) 默认损耗 0.02~0.05, position, remark  

### 3.2 `dfm_review` DFM 评审
id, so_id FK, review_no UK, result(pass/fail/conditional), issues_json, reviewer, reviewed_at, status  

### 3.3 `tooling` 钢网/治具
id, tooling_no UK, tooling_type(stencil/wave_fixture/test_fixture), product_model, so_id NULL, status, location, remark  

### 3.4 `smt_program` SMT 程序
id, program_no UK, product_model, line_type(SMT), file_path, version, so_id NULL, wo_id NULL FK→work_order, status  

### 3.5 `first_article` 首件确认
id, fa_no UK, wo_id FK→work_order NOT NULL, station_code, result, inspector, inspected_at, remark  

---

## 4. PMC 模块（工单核心）

### 4.1 `order_review` 订单评审
id, review_no UK, so_id FK UK, conclusion, shortage_flag, reviewer, reviewed_at, status  

### 4.2 `mrp_run` / `mrp_shortage_line` MC 运算与缺料
**mrp_run**: id, run_no UK, so_id FK, wo_id NULL, loss_rate DECIMAL(5,4), status, created_by, created_at  
**mrp_shortage_line**: id, run_id FK, material_code, need_qty, stock_qty, lock_qty, shortage_qty, suggest_po_qty, remark  

### 4.3 `schedule_mps` / `schedule_week` / `schedule_day` 排产
**schedule_mps**: id, plan_no, so_id, product_model, plan_qty, start_date, end_date, status  
**schedule_week**: id, mps_id FK, week_no, line_code, qty, status  
**schedule_day**: id, week_id FK, plan_date, line_code, qty, shift, status  

### 4.4 `work_order` **生产制令单（工单）— 全系统主线**
| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| id | BIGINT | PK | |
| wo_no | VARCHAR(64) | UK | 工单号 |
| **wo_barcode** | VARCHAR(128) | UK | **工单二维码内容** |
| so_id | BIGINT | FK→sales_order.id, IDX | |
| so_line_id | BIGINT | FK→sales_order_line.id NULL | |
| product_model | VARCHAR(128) | IDX | |
| plan_qty | DECIMAL(18,4) | | |
| good_qty / defect_qty / scrap_qty | DECIMAL(18,4) | DEFAULT 0 | 结案统计 |
| line_smt / line_dip | VARCHAR(64) | | 线体 |
| status | VARCHAR(24) | IDX | draft/released/kitting/producing/qa/packing/closed/void |
| route_json | JSON | | 本单工序路线（来自订单工艺） |
| bom_id | BIGINT | FK NULL | |
| plan_start / plan_end | DATETIME(3) | | |
| actual_start / actual_end | DATETIME(3) | | |
| closed_at | DATETIME(3) | | |
| created_by / created_at / updated_at | | | |

### 4.5 `work_order_progress` 进度
id, wo_id FK, station_code, station_name, qty_in, qty_out, qty_defect, updated_at  

### 4.6 `exception_ticket` 异常登记（物料延期/来料不良/设备故障/良率异常）
id, ticket_no UK, wo_id NULL FK, so_id NULL, category, title, detail, status(open/doing/closed), owner, created_at, closed_at  

---

## 5. 采购模块

### 5.1 `supplier`
id, code UK, name, contact, phone, status, remark  

### 5.2 `purchase_request` / `purchase_request_line` 采购申请  
### 5.3 `purchase_order` / `purchase_order_line` 采购单  
关键字段：po_no UK, supplier_id FK, so_id NULL, wo_id NULL, status, material_code, qty, due_date  

### 5.4 `purchase_arrival` 到货跟进
id, arrival_no UK, po_id FK, arrive_date, qty, status(pending_iqc/iqc_pass/iqc_fail)  

---

## 6. 仓库模块【扫码】— 批次 / 条码重点

### 6.1 `material` 物料主档
id, material_code UK, name, spec, unit, category, min_stock, remark  

### 6.2 `warehouse` 仓库
id, wh_code UK, wh_name, wh_type(raw/fg/wip), status  

### 6.3 `material_lot` **物料批次（批次码载体）**
| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| id | BIGINT | PK | |
| **lot_no** | VARCHAR(64) | UK | 批次号 |
| **lot_barcode** | VARCHAR(128) | UK | **物料批次条码**（到货生成） |
| material_code | VARCHAR(128) | IDX | |
| supplier_id | BIGINT | FK NULL | |
| po_id / arrival_id | BIGINT | NULL | 来源采购/到货 |
| qty_init | DECIMAL(18,4) | | 初始数量 |
| qty_remain | DECIMAL(18,4) | | 剩余 |
| mfg_date / expire_date | DATE | | |
| inbound_at | DATETIME(3) | | **入库时间** |
| status | VARCHAR(16) | | open/closed/quarantine |
| created_at | DATETIME(3) | | |

### 6.4 `stock_balance` 库存结存
id, UK(wh_id, material_code, lot_id), qty, updated_at  
FK: wh_id→warehouse, lot_id→material_lot  

### 6.5 `stock_txn` 库存流水（追溯）
| 字段 | 类型 | 说明 |
|------|------|------|
| id | BIGINT PK | |
| txn_no | VARCHAR(64) UK | |
| txn_type | VARCHAR(32) | inbound/pick/issue/return/stocktake_adj/ship |
| wh_id | FK | |
| material_code | IDX | |
| lot_id | FK→material_lot | |
| qty | DECIMAL | 入正出负 |
| so_id / wo_id | FK NULL | **对应工单** |
| ref_doc_type / ref_doc_id | | 关联单据 |
| operator | VARCHAR(64) | |
| scanned_barcode | VARCHAR(128) | 本次扫到的码 |
| created_at | DATETIME(3) | |

### 6.6 `wh_inbound` / `wh_inbound_line` IQC 后扫码入库
头：inbound_no, arrival_id, iqc_id, status, posted_at  
行：material_code, lot_id, qty, **scan_barcode**  

### 6.7 `wh_pick` / `wh_pick_line` 工单备料拣料（防错料）
头：pick_no, **wo_id FK NOT NULL**, status  
行：material_code, need_qty, picked_qty, lot_id, **expected_barcode**, **scanned_barcode**, match_ok TINYINT  

### 6.8 `wh_issue` / `wh_issue_line` 产线领料扫码确认  
wo_id FK, lot_id, qty, scanned_barcode, issued_at  

### 6.9 `wh_return` / `wh_return_line` 退料扫码  
wo_id FK, lot_id, qty, reason, scanned_barcode  

### 6.10 `wh_stocktake` / `wh_stocktake_line` 盘点扫码  
line: material_code, lot_id, book_qty, count_qty, scanned_barcode  

---

## 7. 生产车间【扫码报工】

### 7.1 `wo_station_report` 工序开工/完工
| 字段 | 类型 | 说明 |
|------|------|------|
| id | BIGINT PK | |
| wo_id | FK→work_order NOT NULL | |
| station_code | VARCHAR(32) IDX | SMT/DIP/TEST/POST… 或 Wxx |
| action | VARCHAR(16) | start / finish |
| **scan_wo_barcode** | VARCHAR(128) | 扫工单码 |
| operator | VARCHAR(64) | |
| qty_good / qty_defect | DECIMAL | 完工填产量/不良 |
| started_at / finished_at | DATETIME(3) | |
| device_id | VARCHAR(64) | PDA 设备 |

### 7.2 `pcba_sn` **成品一物一码**
| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| id | BIGINT | PK | |
| **sn** | VARCHAR(64) | UK | SN 序列号 |
| **sn_barcode** | VARCHAR(128) | UK | SN 二维码内容 |
| wo_id | BIGINT | FK→work_order, IDX | |
| so_id | BIGINT | FK NULL | |
| product_model | VARCHAR(128) | | |
| status | VARCHAR(24) | | created/wip/pass/fail/repaired/packed/shipped/scrap |
| current_station | VARCHAR(32) | | |
| created_at | DATETIME(3) | | |

### 7.3 `sn_process_log` SN 过站日志（防跳站）
| 字段 | 类型 | 说明 |
|------|------|------|
| id | BIGINT PK | |
| sn_id | FK→pcba_sn | |
| sn | VARCHAR(64) IDX | 冗余 |
| wo_id | FK | |
| station_code | VARCHAR(32) | |
| result | VARCHAR(16) | pass/fail |
| qty_defect | DECIMAL | |
| operator | | |
| scanned_at | DATETIME(3) | |
| seq_no | INT | 路线序号，用于防跳站校验 |

### 7.4 `sn_bom_view_log`（可选 MVP 后）扫码查看工艺 BOM 审计  

---

## 8. 品质模块

### 8.1 `iqc_inspect` / `iqc_inspect_line` 来料检验扫码  
iqc_no, arrival_id, lot_id, **scanned_lot_barcode**, result, inspector, inspected_at  

### 8.2 `defect_record` AOI/ICT/FCT 不良（SN 绑定）
id, defect_no UK, wo_id FK, sn_id FK NULL, sn, station_code, defect_code, defect_name, qty, images_json, created_at  

### 8.3 `repair_order` 不良返修扫码  
repair_no, wo_id, sn_id, from_defect_id, status, scanned_sn, repaired_at  

### 8.4 `oqc_inspect` 出货检验扫码  
oqc_no, ship_plan_id NULL, wo_id, sn_id / scanned_sn, result, inspector, inspected_at  

---

## 9. 出货模块

### 9.1 `ship_plan` 出货计划  
plan_no, so_id, wo_id NULL, plan_qty, plan_date, status  

### 9.2 `pack_box` / `pack_box_sn` SN 扫码装箱  
**pack_box**: box_no UK, **box_barcode** UK, ship_plan_id, wo_id, qty, status  
**pack_box_sn**: id, box_id FK, sn_id FK, sn UK(per box), scanned_at  

### 9.3 `ship_outbound` 出库扫码  
outbound_no, ship_plan_id, scanned_box_barcode, posted_at, status  

---

## 10. 结案与报表

### 10.1 `wo_close` 工单结案  
wo_id UK FK, good_qty, defect_qty, scrap_qty, material_consume_json, closed_by, closed_at  

### 10.2 `material_consume` 物料消耗明细  
id, wo_id FK, material_code, lot_id, qty, source_doc  

### 10.3 `prod_daily_report` 生产日报  
report_date, line_code, wo_id, qty_good, qty_defect, yield_rate, created_at  

### 10.4 `scan_event` **统一扫码事件（全链路追溯索引）**
| 字段 | 类型 | 说明 |
|------|------|------|
| id | BIGINT PK | |
| event_no | VARCHAR(64) UK | |
| barcode | VARCHAR(128) IDX | 扫到的码 |
| barcode_type | VARCHAR(16) | lot / wo / sn / box |
| biz_type | VARCHAR(32) | inbound/pick/issue/station/iqc/oqc/pack/ship… |
| wo_id / so_id / lot_id / sn_id | BIGINT NULL IDX | |
| operator / device_id | VARCHAR | |
| payload_json | JSON | 附加 |
| created_at | DATETIME(3) IDX | |

---

## 11. 外键关系（核心）

```
customer 1──* sales_order 1──* sales_order_line
sales_order 1──1 sales_order_process
sales_order 1──* sales_order_file
sales_order 1──* work_order *──1 bom_header
work_order 1──* wh_pick / wh_issue / wo_station_report / pcba_sn
material_lot 1──* stock_txn / wh_*_line
pcba_sn 1──* sn_process_log / defect_record / pack_box_sn
work_order 1──1 wo_close
```

---

## 12. MVP 分期（先做最小可用）

### MVP-1（本周建议）
1. customer + sales_order(+line/process/file)  
2. work_order + wo_barcode  
3. material_lot + lot_barcode + stock_balance + stock_txn  
4. wh_inbound / wh_pick（扫码防错）  
5. pcba_sn + sn_process_log + wo_station_report  
6. scan_event  
7. sys_user 角色菜单按 SOP 八大模块裁剪  

### MVP-2
IQC/OQC、装箱出库、MRP 缺料、首件、异常单、日报结案  

### 明确删除/不进侧栏（现网可废或隐藏）
财务总账/出纳、人事考勤、委外全模块、售前询价报价、样本/备货单、智能体中心（可后置）、与 SOP 无关的「更多」杂项  

---

## 13. 与现网表映射（改造，非推倒）

| 目标表 | 现网近似 | 改造要点 |
|--------|----------|----------|
| sales_order | erp_sales_orders | 强化 product_model、工艺、附件 |
| work_order | production_orders | 增加 wo_barcode；统一主线 |
| material_lot | purchase_arrival_barcodes / production_barcodes | 统一批次码模型 |
| pcba_sn | production_barcodes / process_scan | 独立 SN 表 + 一物一码 |
| sn_process_log | process_scan_records | 强制 wo_id+sn+防跳站 |
| scan_event | 无 | **新建**追溯总线 |
| wh_pick | prod_material_docs | 扫码核对字段 |

---

下一步（你确认本设计后）：输出 **扫码相关后端 API 清单**（MVP-1），再做前端 PDA/摄像头扫码页，并按上表顺序改造侧栏（只留流程模块）。
