# 扫码链验收：仓库/生产扫码（MVP 落库）

- 结果: **PASS**
- 页面: 仓库扫码 / 生产扫码（/scan/*）
- API: /api/scan/*
- 虚拟工单: VT-SCAN-20260930073045
- 物料: VT-SCAN-R0402（错料对照 VT-SCAN-WRONG）
- 批次码: LOT:L20260930073045
- SN 样例: SN:VT-SCAN-20260930073045-00001
- 本单事件数: 12 / SN数: 2 / 过站日志: 2
- HTTP: 已联调

## 结果
- [OK] 虚拟工单 VT-SCAN-20260930073045 绑码 WO:VT-SCAN-20260930073045
- [OK] 建批 L20260930073045 barcode=LOT:L20260930073045 remain=100
- [OK] resolve 工单码 → VT-SCAN-20260930073045
- [OK] 入库过账 IN20260930073045 wh=RAW
- [OK] 开备料单 pick_id=2 行=1 need=5.0
- [OK] 防错料：扫 VT-SCAN-WRONG 被拒，scan_event pick_reject
- [OK] 正确拣料 ×5.0 批次剩余=95.0
- [OK] 备料完成 doc_no=PK202609300730452 status=closed
- [OK] 领料×3 / 退料×1 批次剩余 20→17→18
- [OK] 工位 W01 开工→完工，工单 status=in_process
- [OK] 生成 SN×2 例 SN:VT-SCAN-20260930073045-00001
- [OK] SN 过站 W01→W04，跳站 W10 被拒，sn_process_logs 已写
- [OK] 未预生成 SN 自动登记并过站 SN:VT-AUTO-20260930073045
- [OK] 追溯 timeline=3；关键 scan_events 齐全
- [OK] 本轮 SN 第二片 SN:VT-SCAN-20260930073045-00002 已生成（保留）
- [OK] HTTP /api/scan/resolve + events + trace 校验通过

## 定义
- 建批 LOT: → 入库 RAW → 扫 WO 开备料 → 防错料 → 拣满关单
- 领料/退料扣还 qty_remain；工位开工写 wo status=in_process
- 生成 SN → 按默认路线过站；跳站拒绝；未预生成 SN 可自动登记
- 全程写入 scan_events；过站写入 sn_process_logs

## 闸门
扫码链虚拟验收已通过。确认后可进入：到货/IQC 自动建批，或品质/出货扫码模块。
