# 工序11验收：财务核算对账（终工序）

- 结果: **PASS**
- 页面: 财务 → 财务核算对账
- API: /api/finance/so-recon*
- 销售订单: SO202609120001
- 对账单: DZ202609120001
- 收款单: SK202609120001

## 结果
- [OK] 订单 SO202609120001 发货应收金额=1570.0 已核销=1570.0
- [OK] 收款核销 SK202609120001
- [OK] 退货勾稽笔数=2
- [OK] 对账关账 DZ202609120001，销售订单 status=closed
- [OK] HTTP /api/finance/so-recon hub_status=closed

## 定义
- 按销售订单勾稽发货单、应收 stub、退货回流、收款核销
- 应收全部核销 → hub_status=ready → 对账关账 → SO=closed

## 闸门
工序11已通过。全流程虚拟验收链结束。
