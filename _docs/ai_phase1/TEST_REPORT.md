# AI 第一期测试报告

环境：本机 SQLite `ems.db` + API `:8888`  
范围：仅方案约定的 2 页 / 3 功能 / 2 字段

---

## T1 — 两字段 `ai_stuck_code` / `ai_kit_ratio`（含 missing）

| 项 | 结果 |
|---|---|
| 日期 | 2026-09-22 |
| 方法 | `python scripts/test_ai_phase1.py`（只读） |
| 样本 | 活跃加工单 20 条批量评估 |
| **结论** | **通过** |

### 检查项

| 检查 | 通过 | 明细 |
|---|---|---|
| summary 含三字段 | 是 | `ai_stuck_code` / `ai_kit_ratio` / `ai_kit_missing_count` |
| 卡点码枚举 | 是 | 样本出现 `wait_pick`×18、`wait_fg`×1，无非法码 |
| 齐套字段 | 是 | 20/20 均有 `ai_kit_ratio` |
| 批量耗时 | 是 | **108.3ms** / 20 单（阈值 &lt; 8s） |

### 抽样

| mo_id | stuck | kit_ratio | missing |
|---|---|---|---|
| 36319 | wait_fg | 1.0 | 0 |
| 36318 | （空） | 0.0 | 1 |
| 34824 | wait_pick | 0.0 | 119 |

原始 JSON：`_docs/ai_phase1/test_raw_phase1.json`

---

## T2 — 批量智能摘要接口

| 项 | 结果 |
|---|---|
| 接口 | `POST /api/intelligence/production-orders/batch` |
| 结论 | **通过** |

### T2b HTTP 复测（服务重启后）

| 项 | 结果 |
|---|---|
| 鉴权 | `X-Auth-Token`（JL001） |
| batch 耗时 | **92ms**（5 单） |
| 字段 | `ai_stuck_code` / `ai_kit_ratio` / `ai_kit_missing_count` 均存在 |
| 原始 | `_docs/ai_phase1/test_http_phase1.json` |

---

## T3 — 首页待办聚合接口

| 项 | 结果 |
|---|---|
| 接口 | `GET /api/intelligence/todos?limit=40` |
| 结论 | **通过** |
| 单元耗时 | 231.2ms（limit=40） |
| HTTP 耗时 | **319ms**（limit=5，counts.critical=5） |
| 返回 | 条目含 path/code/level，可跳转原销售单/加工单 |

---

## T4 — 加工单列表三列 + 静默刷新

| 项 | 结果 |
|---|---|
| 页面 | `/production/orders` |
| 改动 | 列「风险 / 卡点 / 齐套」+ 原「智能催办」；`usePageReload` quiet |
| 结论 | 代码已落地；打包部署后局域网 Ctrl+F5 验收 |

---

## T5 — 首页待办页

| 项 | 结果 |
|---|---|
| 页面 | `/home` |
| 改动 | 继续用现有待办列表；`usePageReload` 静默重拉 |
| 结论 | 代码已落地；与 T3 接口联通 |

---

## T6 — 核心写库未改（冒烟）

| 项 | 预期 |
|---|---|
| 领料确认 / 扫码 / 入库 | 未改 production 过账逻辑；AI 仅读库写 summary |

部署后用 `GET /api/health` + 登录即可确认服务存活。

---

## 验收对照（方案第四步清单）

- [x] 待办接口返回催办并可带 path  
- [x] 批量接口返回卡点码与齐套率  
- [x] 加工单页增加风险/卡点/齐套列（源码 + 已打包）  
- [x] 前端已部署到 `backend/static/vue`（8888）；局域网请 Ctrl+F5  
- [x] AI 只读计算，未改领料/扫码/入库写库逻辑  

**局域网地址：** http://192.168.110.236:8888  
**报告目录：** `EMS/_docs/ai_phase1/`

---

## T7 — 工序停滞规则（优化点3续）

| 项 | 结果 |
|---|---|
| 日期 | 2026-09-22 |
| 改动 | 列表批量一次 `load_device_count_maps`，对已发料未入齐加工单算工序卡点 |
| 方法 | 只读脚本，活跃已发料 MO |
| **结论** | **通过** |

| 检查 | 通过 | 明细 |
|---|---|---|
| 出现 `mo_station` | 是 | 2/2 已发料样本 →「卡在SMT-AOI」 |
| `ai_stuck_code=no_scan` | 是 | 与工序卡点一致 |
| 跳转 path | 是 | `/production/stations?station=smt&q=…` |
| 耗时 | 是 | **248.9ms** / 2 单（含设备计数预取） |

### T7b HTTP

| 项 | 结果 |
|---|---|
| batch | 3 单已发料样本，**108ms** |
| mo_station | 1（卡在 SMT-AOI） |
| ai_stuck_code | `no_scan` |
| path | `/production/stations?station=smt&q=…` |
| 原始 | `test_http_station.json` |

原始单元：`test_raw_station.json`

---

## T8 — 增强：库存缺料齐套

| 项 | 结果 |
|---|---|
| 改动 | 齐套 = (已领+库存) / BOM 应领；缺项告警 `mo_stock_short` |
| 样本 30 单 | **277.7ms**；缺料告警 9；kit&lt;1 共 9 |
| 样例 | `缺料风险：缺 118 项`（kit≈0.0006） |
| **结论** | **通过** |
| 原始 | `test_raw_enhance.json` |

---

## T9 — 增强：返工风险

| 项 | 结果 |
|---|---|
| 规则 | 连续 ≥3 次工序不良，或 QA 不良累计 ≥2 → `mo_rework_risk` |
| 现网数据 | 无历史 fail 记录（0 行） |
| 回滚注入测 | 对真实 MO 写入 3 条 fail 后出现「返工风险：连续 3 次工序不良」，**事务回滚不落库** |
| **结论** | **通过** |
| 原始 | `test_raw_rework.json` |

---

## T10 — 增强：指标周报

| 项 | 结果 |
|---|---|
| 脚本 | `backend/scripts/ai_kpi_weekly.py` |
| 产出 | `_docs/ai_phase1/kpi_weekly_YYYYMMDD.md` + `.json` |
| 本周快照 | 齐套可见 **100%**；缺料告警 43/200；工序卡点 1；返工 0（无不良数据） |
| **结论** | **通过**（周对比需连续跑 4 周） |  
