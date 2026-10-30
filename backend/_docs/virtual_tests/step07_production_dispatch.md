# 工序7验收：生产派工

- 结果: **PASS**
- 页面: 生产 → 生产派工
- API: /api/production/dispatches/*
- 生产计划: SCJ202609120001
- 派工单: PG202609120001
- 生产单: MO202609120001, MO202609120002

## 结果
- [OK] 生产计划 SCJ202609120001 → 派工单 PG202609120001
- [OK] 线体=SMT-01 班组=甲班 行数=2
- [OK] 确认派工 status=confirmed 生产单数=2
- [OK] 生产单已下达 released: MO202609120001, MO202609120002
- [OK] 生产计划已释放 status=released
- [OK] HTTP /api/production/dispatches 含 PG202609120001

## 定义
- 前置：生产计划 status=confirmed
- 派工指定线体/班组/数量（前缀 PG）
- 确认后生成生产单（released），生产计划 → released

## 闸门
工序7已通过。确认后进入工序8：内部生产/委外执行。
