# 工序6验收：生产计划

- 结果: **PASS**
- 页面: 计划 → 生产计划
- API: POST /api/planning/production-plans/from-pre
- 销售订单: SO202609120001
- 预生产: YSC202609120001
- 生产计划: SCJ202609120001

## 结果
- [OK] 预生产 YSC202609120001 status=confirmed → 下推
- [OK] 生产计划 SCJ202609120001 行数=2 数量合计=200.0
- [OK] 确认生产计划 status=confirmed
- [OK] 预生产已释放 status=released
- [OK] HTTP /api/planning/production-plans 含 SCJ202609120001

## 定义
- 前置：预生产计划 status=confirmed
- 下推生成生产计划（前缀 SCJ），明细继承预生产/销售订单行
- 预生产 → released；生产计划 draft → confirmed（闸门通过）

## 闸门
工序6已通过。确认后进入工序7：生产派工。
