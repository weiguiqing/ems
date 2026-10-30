# PCBA SOP — 扫码后端 API（MVP-1）

> Base：`/api/scan`  
> Auth：Header `Authorization: Bearer <token>`（沿用现网 `require_system_auth`）  
> 约定：所有写操作成功后写入 `scan_event`；错误统一 `{ "detail": "..." }`  
> 码类型：`lot` 物料批次码 · `wo` 工单码 · `sn` 板码 · `box` 箱码（二期）

---

## 0. 通用

### 0.1 解析条码
`GET /api/scan/resolve?code={barcode}`

**用途**：扫任意码，判断类型并返回关联摘要（PDA 首页扫一下）。

**响应 200**
```json
{
  "barcode": "LOT20260930001",
  "barcode_type": "lot",
  "lot": {
    "id": 1,
    "lot_no": "L20260930001",
    "material_code": "R0402-10K",
    "qty_remain": 5000,
    "supplier_name": "XX电子",
    "inbound_at": "2026-09-30T10:00:00"
  },
  "wo": null,
  "sn": null
}
```
`barcode_type` ∈ `lot | wo | sn | unknown`

### 0.2 追溯查询
`GET /api/scan/trace?code={barcode}`

**用途**：全链路：入库时间、供应商、工单、工序、检验（有则返回）。

**响应 200**
```json
{
  "barcode": "SN-WO001-00012",
  "barcode_type": "sn",
  "timeline": [
    { "at": "...", "biz_type": "sn_create", "title": "生成SN", "wo_no": "WO001", "operator": "u1" },
    { "at": "...", "biz_type": "station_pass", "title": "W01 SMT上板 PASS", "station_code": "W01" },
    { "at": "...", "biz_type": "pick", "title": "备料拣料", "lot_no": "L..." }
  ],
  "lot": null,
  "wo": { "id": 9, "wo_no": "WO001", "product_model": "ABC-V1" },
  "sn": { "id": 12, "sn": "SN-WO001-00012", "status": "wip", "current_station": "W01" }
}
```

---

## 1. 仓库 — 批次码生成与入库

### 1.1 到货生成物料批次码
`POST /api/scan/warehouse/lots/create`

**角色**：warehouse / purchasing / admin  

**Body**
```json
{
  "arrival_id": 100,
  "material_code": "R0402-10K",
  "qty": 10000,
  "supplier_id": 3,
  "po_id": 50,
  "mfg_date": "2026-09-01",
  "expire_date": null
}
```

**响应 200**
```json
{
  "lot_id": 1,
  "lot_no": "L20260930001",
  "lot_barcode": "LOT:L20260930001",
  "qty_remain": 10000,
  "print_label": { "title": "R0402-10K", "barcode": "LOT:L20260930001" }
}
```

> 注释：`lot_barcode` 建议前缀 `LOT:`，打印标签用；`arrival_id` 可空（手工建批）。

### 1.2 IQC 后扫码入库过账
`POST /api/scan/warehouse/inbound`

**角色**：warehouse / iqc  

**Body**
```json
{
  "wh_code": "RAW",
  "lines": [
    { "lot_barcode": "LOT:L20260930001", "qty": 10000 }
  ],
  "remark": ""
}
```

**逻辑注释**
1. resolve `lot_barcode` → `material_lot`  
2. 校验批次未关闭、数量 ≤ qty_remain 可入（首入则 qty_init）  
3. 写 `wh_inbound` + `stock_balance` + `stock_txn(inbound)` + `scan_event`  
4. 更新 `lot.inbound_at`

**错误**：码无效 / 批次已关闭 / 数量超限 → 400

---

## 2. 仓库 — 工单备料拣料（防错料）

### 2.1 打开工单备料单（可按工单码）
`GET /api/scan/warehouse/picks/by-wo?wo_barcode={code}`  
或 `GET /api/scan/warehouse/picks/by-wo?wo_id={id}`

**响应**：工单信息 + 应拣物料行（来自 BOM/齐套）+ 每行 `expected_material_code`

### 2.2 拣料扫码确认一行
`POST /api/scan/warehouse/picks/scan-line`

**Body**
```json
{
  "pick_id": 20,
  "line_id": 201,
  "lot_barcode": "LOT:L20260930001",
  "qty": 500
}
```

**防错逻辑注释**
1. 解析批次 → `material_code`  
2. 与行上 `expected_material_code` 比对，不一致 → **400「错料：应为 xxx，实扫 yyy」**，`match_ok=0`  
3. 扣 `lot.qty_remain` / 写 `stock_txn(pick)`，`wo_id` 必填  
4. `scan_event(biz_type=pick)`

### 2.3 完成备料单
`POST /api/scan/warehouse/picks/{pick_id}/complete`  
全部行 `picked_qty >= need_qty` 才允许。

---

## 3. 仓库 — 产线领料 / 退料

### 3.1 领料扫码
`POST /api/scan/warehouse/issue`

```json
{
  "wo_barcode": "WO:WO20260930001",
  "lot_barcode": "LOT:L20260930001",
  "qty": 500
}
```

校验：工单存在且未结案；批次料属于该工单备料清单（可选严控）；写 `wh_issue` + txn + event。

### 3.2 退料扫码
`POST /api/scan/warehouse/return`

```json
{
  "wo_barcode": "WO:WO20260930001",
  "lot_barcode": "LOT:L20260930001",
  "qty": 10,
  "reason": "多领退回"
}
```

回加库存，写 `wh_return` + txn + event。

---

## 4. 生产 — 工单码与工序报工

### 4.1 生成/获取工单二维码
`POST /api/scan/production/work-orders/{wo_id}/barcode`  
若已有 `wo_barcode` 则直接返回。

**响应**
```json
{ "wo_id": 9, "wo_no": "WO20260930001", "wo_barcode": "WO:WO20260930001" }
```

### 4.2 工序开工
`POST /api/scan/production/station/start`

```json
{
  "wo_barcode": "WO:WO20260930001",
  "station_code": "W01",
  "device_id": "PDA-01"
}
```

写 `wo_station_report(action=start)` + `scan_event`。

### 4.3 工序完工报工
`POST /api/scan/production/station/finish`

```json
{
  "wo_barcode": "WO:WO20260930001",
  "station_code": "W01",
  "qty_good": 100,
  "qty_defect": 2,
  "device_id": "PDA-01"
}
```

更新工单进度；不良可后续挂 SN（二期强制）。

---

## 5. 生产 — PCBA SN 一物一码

### 5.1 批量生成 SN（按工单）
`POST /api/scan/production/sns/generate`

```json
{
  "wo_id": 9,
  "count": 100,
  "prefix": ""
}
```

**规则注释**：`SN:{wo_no}-{seq:05d}`；同时写 `sn_barcode`；数量不超过 `plan_qty - 已生成`。

**响应**
```json
{
  "wo_id": 9,
  "created": 100,
  "items": [
    { "sn": "SN:WO20260930001-00001", "sn_barcode": "SN:WO20260930001-00001" }
  ]
}
```

### 5.2 SN 过站扫码（防跳站）
`POST /api/scan/production/sns/pass`

```json
{
  "sn_barcode": "SN:WO20260930001-00001",
  "station_code": "W01",
  "result": "pass",
  "qty_defect": 0
}
```

**防跳站注释**
1. 读工单 `route_json` 有序站列表  
2. 当前 SN 已完成站集合 → 下一允许站  
3. 若 `station_code` 不是下一站且非返修站 → **400「跳站：当前应过 W0x」**  
4. 写 `sn_process_log`，更新 `pcba_sn.current_station/status`  
5. `scan_event(biz_type=station_pass)`

### 5.3 扫 SN 查看工艺/BOM 摘要
`GET /api/scan/production/sns/bom?sn_barcode={code}`

返回：工单、型号、路线站、BOM 关键料（料号/用量）——只读，供现场核对。

---

## 6. 扫码事件（只读列表，运维/追溯）

`GET /api/scan/events?wo_id=&barcode=&biz_type=&limit=50`

---

## 7. 角色权限矩阵（MVP-1）

| API | sales | eng | pmc | purchasing | warehouse | iqc | production | oqc | admin |
|-----|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| resolve / trace | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| lots/create | | | | ✓ | ✓ | | | | ✓ |
| inbound | | | | | ✓ | ✓ | | | ✓ |
| picks/* | | | ✓ | | ✓ | | | | ✓ |
| issue / return | | | | | ✓ | | ✓ | | ✓ |
| station/* | | | | | | | ✓ | | ✓ |
| sns/* | | | ✓ | | | | ✓ | | ✓ |

---

## 8. 错误码约定

| HTTP | 场景 |
|------|------|
| 400 | 错料、跳站、数量非法、状态不允许 |
| 401 | 未登录 |
| 403 | 角色无权限 |
| 404 | 条码/工单/SN 不存在 |

业务错误 `detail` 必须中文、可直接展示在 PDA 大红字提示。

---

## 9. 与现网衔接（实现时）

| 新 API | 可复用 |
|--------|--------|
| station start/finish | `process_scan_records` / 现场过站服务 |
| sn pass | `board_gate` + MRS `route_json` |
| inbound / lot | `warehouse_materials` + `purchase_arrival_barcodes` 迁移为 `material_lot` |
| pick 防错 | 新建；对照 `prod_material_docs` |

---

## 10. 实现顺序（后端开发分步）

1. **建表迁移**：`material_lot`, `pcba_sn`, `sn_process_log`, `scan_event`, `work_order.wo_barcode`（或映射 `production_orders`）  
2. **scan_service**：resolve / append_event / assert_lot_match / assert_station_seq  
3. **router `/api/scan`**：先实现 resolve + trace + lots/create + inbound  
4. **picks 防错** → **issue/return**  
5. **wo barcode + station start/finish**  
6. **sns generate + pass + bom**  

每步提交带注释；本文件即接口契约，前端 PDA 页按此联调。

---

下一步（确认本 API 后）：做前端扫码页（摄像头/USB 扫枪 + PDA 布局），并按九段流程裁剪侧栏。
