"""端到端流程走查：数据/链路问题汇总（只读）。"""
from __future__ import annotations

import json
import time
from collections import Counter

from sqlalchemy import func

from database import SessionLocal
from flow_chain_service import get_flow_chain
from models import (
    ErpSalesOrder,
    ErpSalesOrderLine,
    PreProductionPlan,
    ProductionOrder,
    ProductionPlan,
    PurchaseOrder,
    SalesIssue,
    SrmOrder,
    WarehouseMaterial,
)
from planning_service import run_mc_kitting

issues: list[dict] = []


def note(sev: str, area: str, title: str, detail: str) -> None:
    issues.append({"sev": sev, "area": area, "title": title, "detail": detail})


def main() -> None:
    db = SessionLocal()

    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == "XS20191000003").first()
    print("probe_so", getattr(so, "so_no", None), getattr(so, "status", None))

    if so:
        t0 = time.perf_counter()
        chain = get_flow_chain(db, so.id, mutate=False)
        ms = round((time.perf_counter() - t0) * 1000)
        print("chain_ms", ms, "next", chain.get("next_step_label"), "actions", len(chain.get("actions") or []))
        if ms > 3000:
            note("P1", "订单流程", "流程链读取偏慢", f"{so.so_no} 只读 chain {ms}ms")
        for s in chain.get("steps") or []:
            print(
                " step",
                s.get("key"),
                s.get("status"),
                s.get("title"),
                "|",
                (s.get("hint") or "")[:120],
            )
            st = s.get("status") or ""
            if st in ("blocked", "todo", "pending", "open") and s.get("key") in (
                "eng_process",
                "mrp",
                "kitting",
                "confirm_plans",
            ):
                note(
                    "P2",
                    "订单流程",
                    f"{s.get('title')} 未完成 ({st})",
                    f"{so.so_no}: {s.get('hint') or ''}",
                )

        kit = run_mc_kitting(db, so_ids=[so.id])
        items = kit.get("items") or []
        need = 0
        zero = 0
        for it in items:
            for c in it.get("components") or []:
                if float(c.get("required_qty") or 0) <= 0:
                    continue
                need += 1
                if float(c.get("available_qty") or 0) <= 0:
                    zero += 1
        print("kit_zero", zero, "/", need)
        if need and zero == need:
            note(
                "P1",
                "物料齐套",
                "齐套可用库存全为 0",
                f"{so.so_no} BOM 元件在仓储无对应结存（料号/货主口径不一致）",
            )

    open_st = ("confirmed", "planning", "executing", "partial_shipped")
    so_open = db.query(ErpSalesOrder).filter(ErpSalesOrder.status.in_(open_st)).count()
    srm_n = db.query(SrmOrder).filter(SrmOrder.is_completed.is_(False)).count()
    mo_n = db.query(ProductionOrder).filter(ProductionOrder.status != "void").count()
    mo_linked = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.status != "void", ProductionOrder.source_so_id.isnot(None))
        .count()
    )
    ww = (
        db.query(SrmOrder)
        .filter(
            SrmOrder.is_completed.is_(False),
            SrmOrder.workorder_no.isnot(None),
            SrmOrder.workorder_no != "",
        )
        .count()
    )
    print("so_open", so_open, "srm_incomplete", srm_n, "mo", mo_n, "linked", mo_linked, "wo_on_board", ww)

    if mo_n < 200:
        note(
            "P1",
            "生产执行",
            "加工单远少于在制销售单",
            f"MO={mo_n}, 在制SO={so_open}；库管王加工单未全量进入本系统",
        )
    if srm_n and ww / max(srm_n, 1) < 0.05:
        note(
            "P1",
            "生产进度",
            "绝大多数进度行无加工单号",
            f"有工单号 {ww}/{srm_n}，领料/扫码进度难以对齐真实生产",
        )

    a001 = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == "A001", WarehouseMaterial.qty != 0)
        .count()
    )
    if a001 < 10:
        note("P1", "仓储", "客户 A001 仓几乎无库存", f"有库存料号仅 {a001}，通业订单齐套必然缺料")

    pre = db.query(PreProductionPlan).count()
    pp = db.query(ProductionPlan).count()
    po = db.query(PurchaseOrder).count()
    iss = db.query(SalesIssue).count()
    print("pre", pre, "prod_plan", pp, "PO", po, "issue", iss)
    if pre == 0:
        note("P2", "计划", "预生产计划为空", "主链未从销售单批量生成预生产")
    if pp < 5:
        note("P2", "计划", "生产计划稀少", f"仅 {pp} 张")
    if po == 0:
        note("P2", "采购", "本系统采购单为空", "无采购执行单据，客供/采购入库链未跑起来")
    if iss == 0:
        note("P2", "出货", "本系统销售出库单为空", "无出库过账单据，出货仍依赖库管王或未走本系统")

    total_ln = (
        db.query(func.count(ErpSalesOrderLine.id))
        .select_from(ErpSalesOrderLine)
        .join(ErpSalesOrder, ErpSalesOrderLine.so_id == ErpSalesOrder.id)
        .filter(ErpSalesOrder.status.in_(("confirmed", "planning", "executing")))
        .scalar()
    )
    bound = (
        db.query(func.count(ErpSalesOrderLine.id))
        .select_from(ErpSalesOrderLine)
        .join(ErpSalesOrder, ErpSalesOrderLine.so_id == ErpSalesOrder.id)
        .filter(
            ErpSalesOrder.status.in_(("confirmed", "planning", "executing")),
            ErpSalesOrderLine.bom_model_id.isnot(None),
        )
        .scalar()
    )
    print("bom_bound", bound, "/", total_ln)
    if total_ln and bound / total_ln < 0.5:
        note(
            "P1",
            "工程BOM",
            "在制订单行 BOM 绑定率偏低",
            f"{bound}/{total_ln}={round(100 * bound / total_ln, 1)}%，MRP/齐套大量无法展开",
        )

    kinds = dict(db.query(ErpSalesOrder.order_kind, func.count()).group_by(ErpSalesOrder.order_kind).all())
    print("kinds", kinds)
    if (kinds.get("kgw_import") or 0) > (kinds.get("sales") or 0) * 10:
        note(
            "P2",
            "同步/主数据",
            "业务主体仍是库管王导入单",
            f"order_kind 分布 {kinds}；本系统原生下推链路使用率低",
        )

    # 分类订单覆盖
    cats = dict(
        db.query(ErpSalesOrder.order_category, func.count()).group_by(ErpSalesOrder.order_category).all()
    )
    print("cats", cats)
    for need_cat, label in (("board", "单板"), ("finished", "成品"), ("repair", "返修")):
        if (cats.get(need_cat) or 0) == 0:
            note("P2", "销售", f"{label}订单分类无数据", f"order_category={need_cat} 计数为 0")

    # 流程链下一步：抽 5 张在制单看卡在哪
    stuck = Counter()
    sample = (
        db.query(ErpSalesOrder)
        .filter(ErpSalesOrder.status.in_(("confirmed", "planning", "executing")))
        .order_by(ErpSalesOrder.id.desc())
        .limit(8)
        .all()
    )
    for row in sample:
        try:
            ch = get_flow_chain(db, row.id, mutate=False)
            stuck[ch.get("next_step_label") or ch.get("next_step") or "(无下一步)"] += 1
        except Exception as e:
            stuck[f"ERROR:{e}"] += 1
            note("P1", "订单流程", "流程链计算异常", f"{row.so_no}: {e}")
    print("stuck_sample", dict(stuck))
    for label, n in stuck.most_common(3):
        if n >= 3 and "ERROR" not in str(label):
            note("P2", "订单流程", f"抽样单多数卡在：{label}", f"近 8 张在制单中有 {n} 张下一步={label}")

    # 货主库存与客户码后缀
    bad_owner_hit = 0
    for code, n in (
        db.query(ErpSalesOrder.customer_code, func.count())
        .filter(ErpSalesOrder.status.in_(open_st), ErpSalesOrder.customer_code.like("A%-%"))
        .group_by(ErpSalesOrder.customer_code)
        .order_by(func.count().desc())
        .limit(5)
    ):
        base = (code or "").split("-", 1)[0]
        stock_n = (
            db.query(WarehouseMaterial)
            .filter(WarehouseMaterial.customer_id == code, WarehouseMaterial.qty != 0)
            .count()
        )
        base_n = (
            db.query(WarehouseMaterial)
            .filter(WarehouseMaterial.customer_id == base, WarehouseMaterial.qty != 0)
            .count()
        )
        print("cust_code", code, "stock_exact", stock_n, "stock_base", base_n, "orders", n)
        if stock_n == 0 and base_n > 0:
            bad_owner_hit += 1
    if bad_owner_hit:
        note(
            "P2",
            "仓储/齐套",
            "订单客户码带后缀时库存挂在主码",
            "如 A096-1 订单 vs A096 仓；齐套已做别名但需持续核对",
        )

    print("ISSUES_JSON")
    print(json.dumps(issues, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
