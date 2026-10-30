# 工序4验收：物料入库（汇合）

- 结果: **PASS**
- 页面: 仓储 → 物料入库
- API: GET /api/warehouse/material-inbounds

## 结果
- [OK] 全量汇合 status=汇合完成 purchase=1 supply=1
- [OK] 采购入库数量合计=50.0
- [OK] 订单物料核实数量合计=80.0
- [OK] SO202609120001 客供入库笔数=1
- [OK] 库存快照料号数=2
- [OK] HTTP /api/warehouse/material-inbounds hub_status=ready

## 汇合定义
- 采购合格过账（source=purchase）
- 订单物料核实合格过账（source=customer_supply）
- 两侧都有记录 → hub_status=ready（汇合完成）

## 闸门
工序4已通过。确认后进入工序5：预生产计划。
