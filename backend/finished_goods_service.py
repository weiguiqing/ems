"""成品库存：按订单行汇总包装入库，供仓库出库。"""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from models import SrmOrder
from packing_service import count_line_pending_map, get_scan_stats, line_box_summary_map


def list_finished_goods(
    db: Session,
    *,
    customer_id: str = "",
    keyword: str = "",
    include_completed: bool = False,
    only_with_inbound: bool = False,
    category: str = "",
    ship_plan_id: int = 0,
    pack_today: bool = False,
    plan_date: str = "",
    limit: int = 2000,
) -> list[dict]:
    """PCBA/成品库存行（查询展示；不含扫码入口）。

    口径（不含旧站迁移历史）：
    - 入库数 = 新系统包装扫码（pending + awaiting + shipped）
    - 客户收货数 = SRM receive_qty
    - 订单结存数 = 订单数量 − 客户收货数 − 入库数
    - 库存数(pending) = 已封箱待发数量（散板、未封箱都不算）
    - only_with_inbound=True：只返回库存数>0（仓模块「有库存」）
    - category=board|finished 按销售单类型过滤
    - pack_today=True：按已确认发货计划展示包装任务（订单/计划/已包装/待完成）
    旧站 wang123 迁入数据只留冷表/条码防重，不计入入库数与结存。
    """
    from packing_service import batch_pack_order_categories
    from sales_service import normalize_so_category

    want = (category or "").strip().lower()
    if want in ("pcba",):
        want = "board"
    if want in ("fg",):
        want = "finished"
    if want and want not in ("board", "finished"):
        want = ""

    if pack_today:
        from ship_plan_service import list_pack_targets

        return list_pack_targets(
            db,
            category=want,
            plan_date=plan_date,
            customer_id=customer_id,
            keyword=keyword,
            ship_plan_id=int(ship_plan_id or 0),
            limit=limit,
        )

    q = db.query(SrmOrder).order_by(
        SrmOrder.customer_name.asc(),
        SrmOrder.purchase_no.desc(),
        SrmOrder.line_key.asc(),
    )
    cid = (customer_id or "").strip()
    if cid:
        from sqlalchemy import or_

        from planning_service import resolve_stock_owner_code

        code = resolve_stock_owner_code(cid) or cid
        # 兼容 ems:A061 / A061 两种落库写法
        q = q.filter(
            or_(
                SrmOrder.customer_id == cid,
                SrmOrder.customer_id == code,
                SrmOrder.customer_id == f"ems:{code}",
            )
        )
    if not include_completed:
        q = q.filter(SrmOrder.is_completed.is_(False))
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            (SrmOrder.purchase_no.ilike(like))
            | (SrmOrder.product_goods_no.ilike(like))
            | (SrmOrder.product_goods_name.ilike(like))
            | (SrmOrder.customer_name.ilike(like))
        )

    plan_remain: dict[str, float] = {}
    plan_meta: dict = {}
    pid = int(ship_plan_id or 0)
    if pid > 0:
        from ship_plan_service import get_confirmed_plan_filter

        filt = get_confirmed_plan_filter(db, pid)
        plan_remain = dict(filt.get("line_remain") or {})
        plan_meta = dict(filt.get("plan") or {})
        if not want and (plan_meta.get("category") or "") in ("board", "finished"):
            want = str(plan_meta.get("category") or "")

    # 先取订单再聚合扫码；「仅有入库」时不能先截断订单，否则会漏掉后面客户
    cap = max(1, min(int(limit or 2000), 5000))
    fetch_cap = 8000 if only_with_inbound or want or pid > 0 else cap
    orders = q.limit(fetch_cap).all()
    cat_map = batch_pack_order_categories(db, orders) if want else {}
    line_keys = [o.line_key for o in orders]
    stats_map = get_scan_stats(db, line_keys)
    shipable_map = count_line_pending_map(db, line_keys)
    box_map = line_box_summary_map(db, line_keys)

    rows: list[dict] = []
    for order in orders:
        lk = (order.line_key or "").strip()
        if pid > 0 and lk not in plan_remain:
            continue
        if want:
            cat = normalize_so_category(cat_map.get(lk), default="board")
            if want == "board" and cat not in ("board", "pcba", ""):
                continue
            if want == "finished" and cat not in ("finished", "self_purchase"):
                continue
        stats = stats_map.get(order.line_key, {"pending": 0, "awaiting": 0, "shipped": 0})
        pending_all = int(stats.get("pending") or 0)
        awaiting = int(stats.get("awaiting") or 0)
        shipped = int(stats.get("shipped") or 0)
        inbound = pending_all + awaiting + shipped
        # 待出库：仅已封箱
        pending = int(shipable_map.get(order.line_key) or 0)
        if pid > 0:
            # 按计划剩余与可发取小
            pending = min(pending, int(plan_remain.get(lk) or 0))
        # 仓模块有库存 = 库存数(已封箱待发) > 0；仅「曾包装过」不算在库
        if only_with_inbound and pending <= 0:
            continue
        if pid > 0 and pending <= 0:
            continue
        order_qty = float(order.batch_pur_qty or order.output_qty or 0)
        receive_qty = float(order.receive_qty or 0)
        balance = order_qty - receive_qty - float(inbound)
        box = box_map.get(lk) or {}
        row = {
            "line_key": order.line_key,
            "customer_id": order.customer_id or "",
            "customer_name": order.customer_name or order.customer_id or "",
            "purchase_no": order.purchase_no or "",
            "model_code": order.product_goods_no or "",
            "model_name": order.product_goods_name or "",
            "order_qty": order_qty,
            "receive_qty": receive_qty,
            "inbound_qty": inbound,
            "pending_qty": pending,
            "shipped_qty": shipped,
            "balance_qty": balance,
            "is_completed": bool(order.is_completed),
            "packed_qty": inbound,
            "box_count": int(box.get("box_count") or 0),
            "sealed_box_count": int(box.get("sealed_box_count") or 0),
            "open_box_count": int(box.get("open_box_count") or 0),
            "box_nos": str(box.get("box_nos") or ""),
            "sealed_box_nos": str(box.get("sealed_box_nos") or ""),
        }
        if pid > 0:
            row["ship_plan_id"] = pid
            row["ship_plan_no"] = plan_meta.get("plan_no") or ""
            row["plan_remain_qty"] = float(plan_remain.get(lk) or 0)
        rows.append(row)
        if len(rows) >= cap:
            break
    return rows
