# 串联验收：流程链节点 + 再建计划软闸

- 结果: **PASS**
- 订单: 456 (mode 见结果)

## 结果
- [OK] 使用订单 456 id=2 mode=fallback_live
- [OK] 节点 material_inbound status=active hint=部分到料
- [OK] 节点 pre_production status=done hint=已越过预生产（已有加工/锁料）
- [OK] 节点 mc_kitting status=active hint=齐套运算后锁料扣账
- [OK] 再建计划软闸 soft_gate=True warnings=3 remain=0.0
- [OK] next_actions=[('confirm_plans', '确认三类计划')]
- [OK] HTTP 流程链+软闸预览 so=456

## 覆盖
1. 流程时间线含入库/预生产/齐套（有支线时）
2. 已领料旁路时预生产/齐套不再误标 active
3. preview_production_from_so 返回 warnings/soft_gate

## 闸门
软闸通过。当前执行中单继续过站→成品入库→出库发货。
