# 工序1验收：销售订单

- 时间: 2026-09-12 10:42:42
- 结果: **PASS**
- 测试账号: JL001
- 虚拟客户: VT-CUST-001 / ??????A (id=2)
- 销售订单: SO202609120001 (id=1)
- 外部PO: VT-PO-20260912-001
- 状态: confirmed
- 明细行数: 2

## 明细
- VT-MAT-001 ??????A qty=100.0
- VT-MAT-002 ??????B qty=100.0

## 检查项
[OK] 登录 JL001 role=admin
[OK] 新建客户 id=2 code=VT-CUST-001
[OK] 新建销售订单 id=1 so_no=SO202609120001 status=draft lines=2
[OK] 确认订单 status=confirmed
[OK] 详情校验 customer=??????A lines=2 external_po=VT-PO-20260912-001
[OK] 列表可检索到 SO202609120001
[OK] 订单流程链 steps=6 so_status=confirmed

## 闸门
工序1已通过。确认后进入工序2：物料齐套状态。
