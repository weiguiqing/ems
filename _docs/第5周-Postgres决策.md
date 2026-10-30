# 第 5 周 — Postgres 迁移决策记录

> 日期：2026-09-15（草案）→ **2026-10-10 已切库**  
> 参与：研发实施

## 现状（切库后）

| 项 | 结论 |
|----|------|
| 权威环境 | 本机 **8888 + PostgreSQL**（`ems_prod`，`backend\.env.postgres`） |
| 启动 | `start_local_windows.ps1 -Force`（默认 Postgres）；回滚 `-Sqlite` |
| SQLite 备份 | `backend\backups\ems_sqlite_pre_pg_*.db` |

## 决策变更

**已迁 Postgres。** 触发条件已满足：AOI 持续入库 + 生产进度并发读导致 SQLite `QueuePool` 耗尽、明细请求超时。

### 回滚路径

1. 停服务：`.\start_local_windows.ps1 -Force` 前先停进程；  
2. `.\start_local_windows.ps1 -Force -Sqlite`（用备份当时的 `ems.db`，注意停机后新数据只在 PG）；  
3. 需要整库回退时从 `backups\ems_sqlite_pre_pg_*.db` 恢复为 `ems.db`。

### 已完成清单

- [x] 备份 SQLite + 行数对账（mismatches 0）  
- [x] 安装 PostgreSQL 16，建库 `ems_prod` / 用户 `ems`  
- [x] `copy_sqlite_to_pg.py` + `migrate_postgres`  
- [x] `start_local_windows.ps1` 默认加载 `.env.postgres`  
