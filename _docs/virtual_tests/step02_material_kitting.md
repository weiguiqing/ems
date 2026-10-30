# 工序2验收：物料齐套状态

- 时间: 2026-09-12 10:49:53
- 结果: **PASS**
- 销售订单: SO202609120001
- MC齐套: ready_count=2 / line_count=2

## 虚拟数据
- BOM: VT-MAT-001 (3元件), VT-MAT-002 (2元件)
- 库存: VT-CMP-R1/C1/IC1/CONN1/CABLE1 充足
- 订单行已绑定 bom_model_id

## 校验
- [OK] 齐套运算两行均为 ready
- [OK] 扣减 IC1 库存后 VT-MAT-001 变为 partial
- [OK] 恢复库存后重新齐套成功

## 闸门
工序2已通过。确认后进入工序3：订单物料核实 / 采购入库分支。
