"""业务规则备忘（产品约定，供后续 MRP/采购实现）。

采购范围：
- 生产物料（BOM 展开缺料）
- 工装：钢网、波峰焊治具、测试治具等

每项需求来源（必选其一）：
- customer_supply（客供）：客户提供，走订单物料核实，不生成采购计划、不下推采购单
- purchase（采购）：厂内采购，必须确认预计到货交期（promise_date）；无交期不得视为已落实

销售单「物料来源=客供」时：MRP 不产出采购计划。
「采购计划」仅含外购物料/工装缺口，且行上带交期。
客供与采购分轨，不可混在同一采购单。
"""

from __future__ import annotations

SUPPLY_SOURCE_CUSTOMER = "customer_supply"
SUPPLY_SOURCE_PURCHASE = "purchase"

TOOLING_KINDS = ("stencil", "wave_fixture", "test_fixture")  # 钢网 / 波峰焊治具 / 测试治具

PURCHASE_REQUIRE_PROMISE_DATE = True

# 齐套强制卡关：开=下推加工单前校验 BOM 元件库存；默认关（试点不挡）
KITTING_FORCE_GATE = False
