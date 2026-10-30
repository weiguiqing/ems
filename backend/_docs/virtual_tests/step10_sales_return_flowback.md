# 工序10验收：销售不良退货回流

- 结果: **PASS**
- 页面: 售后 → 销售退货 / 不良回流
- API: /api/aftersales/returns/*
- 销售订单: SO202609120001
- 内部不良: XSTH202609120001 → MO202609120003
- 来料不良: XSTH202609120002 → WWSJ202609120002

## 结果
- [OK] 内部不良退货 XSTH202609120001 → 回流返工生产单 MO202609120003
- [OK] 来料不良退货 XSTH202609120002 → 回流 IQC WWSJ202609120002
- [OK] 关联出库 XSCK202609120001 / 销售订单 SO202609120001
- [OK] HTTP /api/aftersales/returns 含 rework + iqc 分支

## 定义
- 从已出库/发货单下推退货 → 确认回库
- 判定 defect_kind=internal → 回流返工生产单（released）
- 判定 defect_kind=incoming → 回流 IQC 送检单

## 闸门
工序10已通过。确认后进入工序11：财务核算对账。
