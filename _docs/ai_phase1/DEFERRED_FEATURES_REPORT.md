# 延后三项落地 · 对照测试报告

> 对应方案 §7.3 / §14 延后项：销售齐套列、缺料弹窗、周报推送  
> 日期：2026-09-22  
> 原始：`test_raw_deferred.json`

---

## 结论：**三项均已落地，对照测试通过**

| 项 | 实现 | 测试 |
|----|------|------|
| 销售齐套列 | SO batch `summary.ai_kit_ratio` / `ai_kit_missing_count`；列表固定「齐套」列 | batch 10 单 111.8ms；样例含齐套字段 |
| 缺料弹窗 | `GET /intelligence/production-orders/{id}/shortage`；加工单齐套列可点开 | 接口返回 items；前端 dialog |
| 周报推送 | `GET /intelligence/kpi-weekly?persist=`；首页「本周效果 / 生成周报」 | 返回 metrics+markdown；persist 落盘 md/json |

---

## D1 销售齐套列

- 后端：未关闭加工单齐套取最差比率 + 缺项合计写入销售智能 summary  
- 前端：`SalesOrderView` 操作列旁「齐套」列（`xx%·缺N`）  
- 验收：`so_with_kit≥1`，字段齐全  

## D2 缺料弹窗

- 后端：`mo_shortage_detail` 列出 gap>0 的 BOM 行（应领/已领/库存/缺口）  
- 前端：点加工单「齐套」打开弹窗表格  
- 验收：接口 200；有缺项时 lines>0（样本视数据而定）  

## D3 周报推送

- 后端：`intelligence_kpi.build_kpi_weekly`；API + CLI 共用  
- 前端：首页按钮拉快照；「生成周报」persist=true 落盘并可下载 md  
- 落盘目录：`EMS/_docs/ai_phase1/kpi_weekly_YYYYMMDD.*`  

---

## 发版

- 前端 bundle：`index-hurZEXN_.js`（已 build 至 `backend/static/vue`）  
- 局域网：http://192.168.110.236:8888 ，请 **Ctrl+F5**  

---

## 使用说明

1. **销售单列表**：看「齐套」列，无关联加工单显示「—」  
2. **加工单**：点齐套百分比 → 缺料明细弹窗  
3. **首页**：本周效果 / 生成周报 → 弹窗看数，可下载 Markdown  
