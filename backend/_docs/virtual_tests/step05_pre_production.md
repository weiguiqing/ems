# 工序5验收：预生产计划

- 结果: **PASS**
- 页面: 计划 → 预生产计划
- API: /api/pre-production/*
- 销售订单: SO202609120001
- 预生产计划: YSC202609120001

## 结果
- [OK] 汇合就绪 ready=True hub=ready
- [OK] 生成预生产计划 YSC202609120001 行数=2 数量合计=200.0
- [OK] 确认状态 status=confirmed
- [OK] HTTP readiness ready=True
- [OK] HTTP 列表含 YSC202609120001

## 定义
- 前置：物料入库汇合 hub_status=ready
- 由销售订单生成预生产计划（前缀 YSC）
- 状态：draft → confirmed（闸门通过）

## 闸门
工序5已通过。确认后进入工序6：生产计划。
