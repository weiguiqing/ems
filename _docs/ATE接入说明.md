# ATE 测试报告接入说明

> 2026-09-15

## 功能

生产进度增加 **ATE** 列：显示测试数量；点开可见 **PASS / FAIL**；点**序列号**打开完整测试报告（表头+逐步明细）。

## 机台配置（`backend/srm_config.json` → `ate`）

```json
"machines": [{
  "id": "ate-sky",
  "host": "10.1.1.67",
  "computer_name": "SKY-20260830ERT",
  "share": "D$",
  "subpath": "软件\\测试文件\\ATE测试记录",
  "local_path": "",
  "username": "",
  "password": ""
}]
```

- 本机 EMS 若能直接访问盘符，可填 `local_path`（如 `D:\\软件\\测试文件\\ATE测试记录`）或 `local_paths`。
- 跨机：填共享账号密码；`share` 一般为 `D$` 管理共享（需有权限），或改为已共享的文件夹名。
- `auto_sync_enabled: true` 后由调度定时扫盘（默认关，先手工同步）。

## 操作

| 动作 | 方式 |
|------|------|
| 手工同步 | `POST /api/laser/ate/sync`（需 admin/pmc/planner） |
| 上传单份 Excel | `POST /api/laser/ate/upload`（multipart file） |
| 重新挂单 | `POST /api/laser/ate/rematch` |
| 演示入库 | `backend` 下 `python scripts/demo_ate_ingest.py` |

## 挂单规则

1. 报告「工单号」= 进度 `purchase_no` / `workorder_no`  
2. 序列号已在加工单条码表 → 挂到对应销售单/加工单  
3. 仅一笔未结案订单料号=报告「料号」→ 挂该单  

## 报告格式

Excel 表「测试报告」：工单号/治具号/序列号/测试结果/料号/测试程序/开始·结束时间/测试人员/测试耗时；明细列序号·内容·下限·测量·上限·结果。
