# AOI 挂单防错

## 目标

自动码/工单冲突时：**按程序机型在库内找唯一在制单并挂上**；多候选绝不硬挂，避免明细混机型。

## 权威顺序

1. **正式板码有打印登记** → 只挂打印采购单  
2. **有程序机型** → 库内按机型打分找单（见下）  
3. **唯一高分候选** → 自动挂上，`model_code` = 程序料号  
4. **多候选分差不够** → 不挂（空 `purchase_no`）  
5. **0 候选** → 不挂，保留 `prod_no` + 程序名  
6. **面别** → 始终跟程序名  

机台工单号只作**加分/缩小范围**，不得单独决定挂哪张单。

## 打分（`aoi_match_service`）

| 条件 | 分 |
|------|-----|
| `prod_no` / 工单与候选同号或同族 | +100 |
| 在制（未结案且未交齐） | +50 |
| 未完成但非在制 | +25 |
| 已有同机型 AOI 记录 | +20 |
| 近 90 天单据 | +10 |

**唯一性**：第一名领先第二名 ≥ **50** 才自动挂；有工单同族命中时可直接认同族单。  
多行 PO：任一料号与程序机型 `models_compatible` 即算该单合法。

## 代码入口

- 采集挂单：`aoi_order_integrity.resolve_collect_purchase_no` → `aoi_match_service.resolve_purchase_no`
- 消歧：`_pick_best_srm` / `_srm_by_model`
- 历史纠偏：`scripts/aoi_order_integrity.py --fix --yes`（`model_mismatch`）

## 明确不做

- 不用大模型猜单  
- 不把时间戳/自动码当料号  
- 多候选不“随便挂一张”  
- 不覆盖打印权威  

## 巡检

```bash
cd backend
python scripts/aoi_order_integrity.py --days 14
python scripts/aoi_order_integrity.py --days 14 --fix --yes
```
