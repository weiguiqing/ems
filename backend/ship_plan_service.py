"""PMC 发货计划：人工按「已下达加工单」的订单建计划，出货回写算达成率。"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from doc_number import next_doc_number
from models import (
    ErpSalesOrder,
    ErpSalesOrderLine,
    ProductionOrder,
    ShipPlan,
    ShipPlanLine,
)


# 已下达及之后（不含草稿/作废）
_MO_ACTIVE = (
    "released",
    "issuing",
    "in_process",
    "qa",
    "fg_done",
    "closed",
)


def _now() -> datetime:
    return datetime.utcnow()


def _line_remaining(line: ShipPlanLine) -> float:
    return max(0.0, float(line.plan_qty or 0) - float(line.shipped_qty or 0))


def _achieve_rate(plan_qty: float, shipped_qty: float) -> float:
    """达成率 %：已发 / 计划 × 100；计划为 0 时返回 0。"""
    p = float(plan_qty or 0)
    if p <= 1e-9:
        return 0.0
    return round(min(999.0, max(0.0, float(shipped_qty or 0) / p * 100.0)), 2)


def _so_line_key(so_id: int, line_id: int) -> str:
    return f"ems_so|{int(so_id)}|{int(line_id)}"


def _norm_cat(raw: str) -> str:
    c = (raw or "").strip().lower()
    if c in ("finished", "fg", "self_purchase", "self"):
        return "finished"
    if c in ("board", "pcba", ""):
        return "board"
    if c == "repair":
        return "board"
    return "board"


def plan_to_dict(plan: ShipPlan, lines: list[ShipPlanLine]) -> dict[str, Any]:
    total_plan = sum(float(x.plan_qty or 0) for x in lines)
    total_shipped = sum(float(x.shipped_qty or 0) for x in lines)
    total_remain = max(0.0, total_plan - total_shipped)
    rate = _achieve_rate(total_plan, total_shipped)
    return {
        "id": plan.id,
        "plan_no": plan.plan_no,
        "status": plan.status,
        "plan_date": plan.plan_date or "",
        "customer_id": plan.customer_id or "",
        "customer_name": plan.customer_name or "",
        "category": plan.category or "",
        "remark": plan.remark or "",
        "created_by": plan.created_by or "",
        "confirmed_by": plan.confirmed_by or "",
        "confirmed_at": plan.confirmed_at.isoformat(sep=" ", timespec="seconds")
        if plan.confirmed_at
        else "",
        "created_at": plan.created_at.isoformat(sep=" ", timespec="seconds")
        if plan.created_at
        else "",
        "updated_at": plan.updated_at.isoformat(sep=" ", timespec="seconds")
        if plan.updated_at
        else "",
        "line_count": len(lines),
        "total_plan_qty": total_plan,
        "total_shipped_qty": total_shipped,
        "total_remain_qty": total_remain,
        "achieve_rate": rate,
        "achieve_rate_text": f"{rate:g}%",
        "lines": [line_to_dict(x) for x in lines],
    }


def line_to_dict(line: ShipPlanLine) -> dict[str, Any]:
    plan_qty = float(line.plan_qty or 0)
    shipped = float(line.shipped_qty or 0)
    remain = _line_remaining(line)
    rate = _achieve_rate(plan_qty, shipped)
    return {
        "id": line.id,
        "plan_id": line.plan_id,
        "sort_order": line.sort_order,
        "line_key": line.line_key or "",
        "purchase_no": line.purchase_no or "",
        "customer_id": line.customer_id or "",
        "customer_name": line.customer_name or "",
        "model_code": line.model_code or "",
        "model_name": line.model_name or "",
        "unit": line.unit or "PCS",
        "category": line.category or "",
        "plan_qty": plan_qty,
        "shipped_qty": shipped,
        "remain_qty": remain,
        "achieve_rate": rate,
        "achieve_rate_text": f"{rate:g}%",
        "pending_snapshot": float(line.pending_snapshot or 0),
        "remark": line.remark or "",
    }


def get_plan(db: Session, plan_id: int) -> tuple[ShipPlan, list[ShipPlanLine]]:
    plan = db.query(ShipPlan).filter(ShipPlan.id == int(plan_id)).first()
    if not plan:
        raise ValueError("发货计划不存在")
    lines = (
        db.query(ShipPlanLine)
        .filter(ShipPlanLine.plan_id == plan.id)
        .order_by(ShipPlanLine.sort_order.asc(), ShipPlanLine.id.asc())
        .all()
    )
    return plan, lines


def list_plans(
    db: Session,
    *,
    status: str = "",
    customer_id: str = "",
    keyword: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    q = db.query(ShipPlan).order_by(ShipPlan.id.desc())
    st = (status or "").strip().lower()
    if st and st != "all":
        q = q.filter(ShipPlan.status == st)
    cid = (customer_id or "").strip()
    if cid:
        q = q.filter(ShipPlan.customer_id == cid)
    kw = (keyword or "").strip()
    if kw:
        like = f"%{kw}%"
        q = q.filter(
            (ShipPlan.plan_no.ilike(like))
            | (ShipPlan.customer_name.ilike(like))
            | (ShipPlan.remark.ilike(like))
        )
    rows = q.limit(max(1, min(int(limit or 200), 500))).all()
    out: list[dict[str, Any]] = []
    for plan in rows:
        lines = (
            db.query(ShipPlanLine)
            .filter(ShipPlanLine.plan_id == plan.id)
            .order_by(ShipPlanLine.sort_order.asc(), ShipPlanLine.id.asc())
            .all()
        )
        out.append(plan_to_dict(plan, lines))
    return out


def list_ready_pool(
    db: Session,
    *,
    customer_id: str = "",
    category: str = "",
    keyword: str = "",
    limit: int = 500,
) -> list[dict[str, Any]]:
    """建计划池：已下达加工单的销售订单行（不按封箱/待出库过滤）。"""
    cap = max(1, min(int(limit or 500), 2000))
    want_cat = _norm_cat(category) if (category or "").strip() else ""

    mos = (
        db.query(ProductionOrder)
        .filter(
            ProductionOrder.status.in_(_MO_ACTIVE),
            ProductionOrder.source_so_id.isnot(None),
            ProductionOrder.source_so_id > 0,
        )
        .order_by(ProductionOrder.id.desc())
        .limit(8000)
        .all()
    )
    if not mos:
        return []

    so_ids = sorted({int(m.source_so_id) for m in mos if int(m.source_so_id or 0) > 0})
    sos = {
        int(s.id): s
        for s in db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(so_ids)).all()
    }
    so_lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id.in_(so_ids))
        .order_by(ErpSalesOrderLine.so_id.asc(), ErpSalesOrderLine.sort_order.asc(), ErpSalesOrderLine.id.asc())
        .all()
    )
    lines_by_so: dict[int, list[ErpSalesOrderLine]] = {}
    for ln in so_lines:
        lines_by_so.setdefault(int(ln.so_id), []).append(ln)

    # so_id -> material_code(norm) -> list[MO]
    from engineering_service import normalize_code

    mo_by_so_code: dict[int, dict[str, list[ProductionOrder]]] = {}
    mo_by_so_all: dict[int, list[ProductionOrder]] = {}
    for m in mos:
        sid = int(m.source_so_id or 0)
        mo_by_so_all.setdefault(sid, []).append(m)
        code = normalize_code(m.material_code or "")
        mo_by_so_code.setdefault(sid, {}).setdefault(code, []).append(m)

    # 进行中计划占用（draft/confirmed 剩余）
    open_lines = (
        db.query(ShipPlanLine)
        .join(ShipPlan, ShipPlan.id == ShipPlanLine.plan_id)
        .filter(ShipPlan.status.in_(("draft", "confirmed")))
        .all()
    )
    reserved: dict[str, float] = {}
    for ln in open_lines:
        key = (ln.line_key or "").strip()
        if not key:
            continue
        reserved[key] = reserved.get(key, 0.0) + _line_remaining(ln)

    cid_filter = (customer_id or "").strip()
    kw = (keyword or "").strip().lower()

    out: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for sid in so_ids:
        so = sos.get(sid)
        if not so:
            continue
        if (so.status or "").strip().lower() in ("void", "cancelled", "canceled"):
            continue
        cat = _norm_cat(so.order_category or "")
        if want_cat and cat != want_cat:
            continue
        cust_code = (so.customer_code or "").strip()
        cust_name = (so.customer_name or "").strip()
        cust_id = f"ems:{cust_code}" if cust_code else (str(so.customer_id or "") if so.customer_id else "")
        if cid_filter:
            cf = cid_filter.lower().replace("ems:", "")
            hit = (
                cust_code.lower() == cf
                or cust_id.lower() == cid_filter.lower()
                or cf in cust_name.lower()
            )
            if not hit:
                continue
        po = (so.external_po_no or so.so_no or "").strip()
        so_no = (so.so_no or "").strip()

        matched_line_ids: set[int] = set()
        for ln in lines_by_so.get(sid, []):
            code = normalize_code(ln.material_code or "")
            related = mo_by_so_code.get(sid, {}).get(code) or []
            if not related:
                continue
            lk = _so_line_key(sid, int(ln.id))
            if lk in seen_keys:
                continue
            order_qty = float(ln.qty or 0)
            mo_qty = sum(float(x.qty or 0) for x in related)
            # 可排：按订单行数量 − 已占用计划；订单数为 0 时退回加工单数量
            base = order_qty if order_qty > 1e-9 else mo_qty
            hold = float(reserved.get(lk) or 0)
            available = max(0.0, base - hold)
            model_code = (ln.material_code or "").strip() or (related[0].material_code or "")
            model_name = (ln.material_name or "").strip() or (related[0].material_name or "")
            if kw:
                blob = " ".join(
                    [
                        cust_name,
                        cust_code,
                        po,
                        so_no,
                        model_code,
                        model_name,
                        ",".join(x.mo_no or "" for x in related),
                    ]
                ).lower()
                if kw not in blob:
                    continue
            seen_keys.add(lk)
            matched_line_ids.add(int(ln.id))
            out.append(
                {
                    "line_key": lk,
                    "so_id": sid,
                    "so_no": so_no,
                    "customer_id": cust_id,
                    "customer_name": cust_name or cust_code,
                    "purchase_no": po or so_no,
                    "model_code": model_code,
                    "model_name": model_name,
                    "order_qty": order_qty,
                    "mo_qty": mo_qty,
                    "mo_count": len(related),
                    "mo_nos": [x.mo_no for x in related if x.mo_no],
                    "category": cat,
                    "reserved_qty": hold,
                    "available_qty": available,
                    # 兼容旧列名：不再表示待出库
                    "pending_qty": 0,
                    "unit": (ln.unit or "PCS"),
                }
            )
            if len(out) >= cap:
                return out

        # 有加工单但未匹配到销售行料号：按加工单兜底一行
        for m in mo_by_so_all.get(sid, []):
            code = normalize_code(m.material_code or "")
            # 若该料号已有销售行匹配则跳过
            already = False
            for ln in lines_by_so.get(sid, []):
                if normalize_code(ln.material_code or "") == code and int(ln.id) in matched_line_ids:
                    already = True
                    break
            if already:
                continue
            # 用 so+mo 合成 key，避免与真实 line 冲突
            lk = f"ems_so|{sid}|mo{int(m.id)}"
            if lk in seen_keys:
                continue
            mo_qty = float(m.qty or 0)
            hold = float(reserved.get(lk) or 0)
            available = max(0.0, mo_qty - hold)
            model_code = (m.material_code or "").strip()
            model_name = (m.material_name or "").strip()
            if kw:
                blob = " ".join(
                    [cust_name, cust_code, po, so_no, model_code, model_name, m.mo_no or ""]
                ).lower()
                if kw not in blob:
                    continue
            seen_keys.add(lk)
            out.append(
                {
                    "line_key": lk,
                    "so_id": sid,
                    "so_no": so_no,
                    "customer_id": cust_id,
                    "customer_name": cust_name or cust_code,
                    "purchase_no": po or so_no,
                    "model_code": model_code,
                    "model_name": model_name,
                    "order_qty": mo_qty,
                    "mo_qty": mo_qty,
                    "mo_count": 1,
                    "mo_nos": [m.mo_no] if m.mo_no else [],
                    "category": cat,
                    "reserved_qty": hold,
                    "available_qty": available,
                    "pending_qty": 0,
                    "unit": m.unit or "PCS",
                }
            )
            if len(out) >= cap:
                return out

    return out


def create_plan(
    db: Session,
    *,
    plan_date: str,
    lines: list[dict[str, Any]],
    customer_id: str = "",
    customer_name: str = "",
    category: str = "",
    remark: str = "",
    created_by: str = "",
) -> dict[str, Any]:
    if not lines:
        raise ValueError("请至少选择一行订单")
    pd = (plan_date or "").strip()[:16]
    if not pd:
        raise ValueError("请填写计划发货日期")

    pool_map = {
        (x.get("line_key") or "").strip(): x
        for x in list_ready_pool(db, customer_id=customer_id, category=category, limit=2000)
    }
    built: list[dict[str, Any]] = []
    cust_ids: set[str] = set()
    cust_names: set[str] = set()
    cats: set[str] = set()
    for i, raw in enumerate(lines):
        lk = str(raw.get("line_key") or "").strip()
        if not lk:
            raise ValueError(f"第 {i + 1} 行缺少 line_key")
        src = pool_map.get(lk)
        if not src:
            raise ValueError(f"订单行 {lk} 不在「已下达加工单」范围内，或已被占用")
        try:
            qty = float(
                raw.get("plan_qty")
                if raw.get("plan_qty") is not None
                else src.get("available_qty") or 0
            )
        except (TypeError, ValueError):
            qty = 0.0
        if qty <= 0:
            raise ValueError(f"{src.get('purchase_no') or lk} 计划数量须大于 0")
        avail = float(src.get("available_qty") or 0)
        if qty > avail + 1e-6:
            raise ValueError(
                f"{src.get('purchase_no') or lk} 计划数 {qty:g} 超过可排 {avail:g}"
            )
        cid = (src.get("customer_id") or "").strip()
        cname = (src.get("customer_name") or "").strip()
        if cid:
            cust_ids.add(cid)
        if cname:
            cust_names.add(cname)
        cat = (src.get("category") or category or "").strip()
        if cat:
            cats.add(cat)
        built.append(
            {
                "line_key": lk,
                "purchase_no": src.get("purchase_no") or "",
                "customer_id": cid,
                "customer_name": cname,
                "model_code": src.get("model_code") or "",
                "model_name": src.get("model_name") or "",
                "unit": src.get("unit") or "PCS",
                "category": cat,
                "plan_qty": qty,
                "pending_snapshot": float(src.get("order_qty") or src.get("mo_qty") or 0),
                "remark": str(raw.get("remark") or "").strip(),
            }
        )

    if len(cust_ids) > 1:
        raise ValueError("一张发货计划只能包含同一客户")
    final_cid = (customer_id or "").strip() or (next(iter(cust_ids)) if cust_ids else "")
    final_cname = (customer_name or "").strip() or (
        next(iter(cust_names)) if cust_names else ""
    )
    if len(cats) == 1:
        final_cat = next(iter(cats))
    elif len(cats) > 1:
        final_cat = "mixed"
    else:
        final_cat = (category or "").strip()

    plan = ShipPlan(
        plan_no=next_doc_number(db, "ship_plan"),
        status="draft",
        plan_date=pd,
        customer_id=final_cid,
        customer_name=final_cname,
        category=final_cat,
        remark=(remark or "").strip(),
        created_by=(created_by or "").strip(),
        created_at=_now(),
        updated_at=_now(),
    )
    db.add(plan)
    db.flush()
    for i, row in enumerate(built):
        db.add(
            ShipPlanLine(
                plan_id=plan.id,
                sort_order=i + 1,
                line_key=row["line_key"],
                purchase_no=row["purchase_no"],
                customer_id=row["customer_id"],
                customer_name=row["customer_name"],
                model_code=row["model_code"],
                model_name=row["model_name"],
                unit=row["unit"],
                category=row["category"],
                plan_qty=row["plan_qty"],
                shipped_qty=0,
                pending_snapshot=row["pending_snapshot"],
                remark=row["remark"],
            )
        )
    db.flush()
    return plan_to_dict(*get_plan(db, plan.id))


def set_plan_status(
    db: Session,
    plan_id: int,
    status: str,
    *,
    operator: str = "",
) -> dict[str, Any]:
    plan, lines = get_plan(db, plan_id)
    want = (status or "").strip().lower()
    cur = (plan.status or "").strip().lower()
    if want == cur:
        return plan_to_dict(plan, lines)
    if want == "confirmed":
        if cur != "draft":
            raise ValueError("仅草稿可审核确认")
        if not lines:
            raise ValueError("计划无明细，无法确认")
        plan.status = "confirmed"
        plan.confirmed_by = (operator or "").strip()
        plan.confirmed_at = _now()
    elif want == "draft":
        if cur != "confirmed":
            raise ValueError("仅已确认可反审回草稿")
        if any(float(x.shipped_qty or 0) > 0 for x in lines):
            raise ValueError("已有出货记录，不能反审")
        plan.status = "draft"
        plan.confirmed_by = ""
        plan.confirmed_at = None
    elif want == "void":
        if cur == "done":
            raise ValueError("已完成计划不能作废")
        if any(float(x.shipped_qty or 0) > 0 for x in lines):
            raise ValueError("已有出货记录，不能作废")
        plan.status = "void"
    elif want == "done":
        plan.status = "done"
    else:
        raise ValueError(f"不支持的状态：{status}")
    plan.updated_at = _now()
    db.flush()
    return plan_to_dict(*get_plan(db, plan.id))


def delete_plan(db: Session, plan_id: int) -> dict[str, Any]:
    plan, lines = get_plan(db, plan_id)
    if (plan.status or "") not in ("draft", "void"):
        raise ValueError("仅草稿/作废可删除")
    if any(float(x.shipped_qty or 0) > 0 for x in lines):
        raise ValueError("已有出货记录，不能删除")
    for ln in lines:
        db.delete(ln)
    db.delete(plan)
    db.flush()
    return {"ok": True, "id": plan_id}


def refresh_plan_done(db: Session, plan_id: int) -> None:
    plan, lines = get_plan(db, plan_id)
    if (plan.status or "") != "confirmed":
        return
    if not lines:
        return
    if all(_line_remaining(x) <= 1e-6 for x in lines):
        plan.status = "done"
        plan.updated_at = _now()
        db.flush()


def apply_shipment_to_plan(
    db: Session,
    *,
    ship_plan_id: Optional[int],
    line_key: str,
    qty: int,
) -> None:
    """出货成功后回写计划行（仅核算完成率）。

    发货以库存为准，可不按计划；回写最多记到计划剩余，超出部分不拦出货、不记入计划。
    """
    pid = int(ship_plan_id or 0)
    if pid <= 0:
        return
    key = (line_key or "").strip()
    if not key or int(qty or 0) <= 0:
        return
    try:
        plan, lines = get_plan(db, pid)
    except ValueError:
        return
    if (plan.status or "") not in ("confirmed", "done"):
        return
    hit = next((x for x in lines if (x.line_key or "") == key), None)
    if not hit:
        return
    remain = _line_remaining(hit)
    if remain <= 1e-6:
        return
    ship_n = min(int(qty), int(remain))
    if ship_n <= 0:
        return
    hit.shipped_qty = float(hit.shipped_qty or 0) + ship_n
    plan.updated_at = _now()
    db.flush()
    refresh_plan_done(db, pid)


def get_confirmed_plan_filter(db: Session, ship_plan_id: int) -> dict[str, Any]:
    """出货仓按计划过滤：返回 line_key→剩余计划数。"""
    plan, lines = get_plan(db, ship_plan_id)
    if (plan.status or "") not in ("confirmed", "done"):
        raise ValueError("仅已确认/已完成的发货计划可下推出货")
    return {
        "plan": plan_to_dict(plan, lines),
        "line_remain": {
            (ln.line_key or ""): _line_remaining(ln)
            for ln in lines
            if (ln.line_key or "").strip()
        },
    }


def find_open_plan_line(db: Session, line_key: str) -> Optional[ShipPlanLine]:
    """若该行在已确认计划中且有剩余，返回计划行（自动挂接出货）。"""
    key = (line_key or "").strip()
    if not key:
        return None
    rows = (
        db.query(ShipPlanLine)
        .join(ShipPlan, ShipPlan.id == ShipPlanLine.plan_id)
        .filter(
            ShipPlan.status == "confirmed",
            ShipPlanLine.line_key == key,
        )
        .order_by(ShipPlan.id.asc(), ShipPlanLine.id.asc())
        .all()
    )
    for ln in rows:
        if _line_remaining(ln) > 0:
            return ln
    return None


def reverse_shipment_from_plan(
    db: Session,
    *,
    ship_plan_id: Optional[int],
    line_key: str,
    qty: int,
) -> None:
    """撤销出货时回退计划已发数。"""
    pid = int(ship_plan_id or 0)
    if pid <= 0 or int(qty or 0) <= 0:
        return
    key = (line_key or "").strip()
    try:
        plan, lines = get_plan(db, pid)
    except ValueError:
        return
    hit = next((x for x in lines if (x.line_key or "") == key), None)
    if not hit:
        return
    hit.shipped_qty = max(0.0, float(hit.shipped_qty or 0) - int(qty))
    if (plan.status or "") == "done" and _line_remaining(hit) > 0:
        plan.status = "confirmed"
    plan.updated_at = _now()
    db.flush()


def list_pack_targets(
    db: Session,
    *,
    category: str = "",
    plan_date: str = "",
    customer_id: str = "",
    keyword: str = "",
    ship_plan_id: int = 0,
    limit: int = 2000,
) -> list[dict[str, Any]]:
    """半成品仓/成品仓：已确认发货计划 → 包装扫码任务看板。

    口径：
    - 订单数：销售订单行数量（无则取建单快照）
    - 计划数：当日/指定计划的出货计划数合计
    - 已包装数：包装扫码入库（待发+待审+已发）
    - 今日计划待完成数：max(0, 计划数 − 已包装数)
    - 订单剩余未包装数：max(0, 订单数 − 已包装数)
    """
    from datetime import date

    from packing_service import count_line_pending_map, get_scan_stats, line_box_summary_map

    want = _norm_cat(category) if (category or "").strip() else ""
    pd_raw = (plan_date or "").strip()
    pd = pd_raw[:16]
    all_open = pd.lower() in ("*", "all", "open")
    if not all_open and not pd:
        pd = date.today().isoformat()
    pid = int(ship_plan_id or 0)
    cap = max(1, min(int(limit or 2000), 5000))

    pq = db.query(ShipPlan).filter(ShipPlan.status.in_(("confirmed", "done")))
    if pid > 0:
        pq = pq.filter(ShipPlan.id == pid)
    elif all_open:
        # 销售出库：全部已确认/进行中计划（不限发货日）
        pass
    else:
        pq = pq.filter(ShipPlan.plan_date == pd)
    if want:
        pq = pq.filter(
            or_(
                ShipPlan.category == want,
                ShipPlan.category == "mixed",
                ShipPlan.category == "",
            )
        )
    cid = (customer_id or "").strip()
    if cid:
        code = cid.replace("ems:", "")
        pq = pq.filter(
            or_(
                ShipPlan.customer_id == cid,
                ShipPlan.customer_id == code,
                ShipPlan.customer_id == f"ems:{code}",
                ShipPlan.customer_name.ilike(f"%{cid}%"),
            )
        )
    plans = pq.order_by(ShipPlan.id.desc()).limit(500).all()
    if not plans:
        return []

    plan_ids = [int(p.id) for p in plans]
    plan_map = {int(p.id): p for p in plans}
    lines = (
        db.query(ShipPlanLine)
        .filter(ShipPlanLine.plan_id.in_(plan_ids))
        .order_by(ShipPlanLine.plan_id.desc(), ShipPlanLine.sort_order.asc(), ShipPlanLine.id.asc())
        .all()
    )

    # line_key → 聚合
    agg: dict[str, dict[str, Any]] = {}
    for ln in lines:
        plan = plan_map.get(int(ln.plan_id))
        if not plan:
            continue
        line_cat = _norm_cat(ln.category or plan.category or "")
        if want and line_cat not in (want, "") and (plan.category or "") not in (want, "mixed", ""):
            if line_cat != want:
                continue
        lk = (ln.line_key or "").strip()
        if not lk:
            continue
        kw = (keyword or "").strip().lower()
        if kw:
            blob = " ".join(
                [
                    ln.purchase_no or "",
                    ln.model_code or "",
                    ln.model_name or "",
                    ln.customer_name or "",
                    plan.plan_no or "",
                ]
            ).lower()
            if kw not in blob:
                continue
        slot = agg.get(lk)
        if not slot:
            slot = {
                "line_key": lk,
                "customer_id": ln.customer_id or plan.customer_id or "",
                "customer_name": ln.customer_name or plan.customer_name or "",
                "purchase_no": ln.purchase_no or "",
                "model_code": ln.model_code or "",
                "model_name": ln.model_name or "",
                "category": line_cat or want or "",
                "plan_qty": 0.0,
                "plan_shipped_qty": 0.0,
                "order_qty_snap": float(ln.pending_snapshot or 0),
                "ship_plan_ids": [],
                "ship_plan_nos": [],
                "plan_date": plan.plan_date or pd,
            }
            agg[lk] = slot
        slot["plan_qty"] += float(ln.plan_qty or 0)
        slot["plan_shipped_qty"] += float(ln.shipped_qty or 0)
        if not slot.get("category") and line_cat:
            slot["category"] = line_cat
        if plan.id not in slot["ship_plan_ids"]:
            slot["ship_plan_ids"].append(int(plan.id))
            slot["ship_plan_nos"].append(plan.plan_no or "")

    if not agg:
        return []

    # 订单数：优先销售行
    so_line_ids: list[tuple[int, int, str]] = []
    for lk in agg:
        if lk.startswith("ems_so|"):
            parts = lk.split("|")
            if len(parts) >= 3 and parts[2].isdigit():
                so_line_ids.append((int(parts[1]), int(parts[2]), lk))
    order_qty_map: dict[str, float] = {}
    if so_line_ids:
        lids = [x[1] for x in so_line_ids]
        for row in db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id.in_(lids)).all():
            for sid, lid, lk in so_line_ids:
                if int(row.id) == lid and int(row.so_id) == sid:
                    order_qty_map[lk] = float(row.qty or 0)

    keys = list(agg.keys())
    stats_map = get_scan_stats(db, keys)
    shipable_map = count_line_pending_map(db, keys)
    box_map = line_box_summary_map(db, keys)

    # 无行类别时，按订单行推断 PCBA / 整机
    need_cat_keys = [
        lk
        for lk, slot in agg.items()
        if _norm_cat(str(slot.get("category") or "")) not in ("board", "finished")
    ]
    inferred_cat: dict[str, str] = {}
    if need_cat_keys:
        try:
            from packing_service import batch_pack_order_categories

            class _Tmp:
                def __init__(self, k: str, pn: str = ""):
                    self.line_key = k
                    self.purchase_no = pn

            inferred_cat = {
                k: _norm_cat(v)
                for k, v in (
                    batch_pack_order_categories(
                        db,
                        [
                            _Tmp(k, str((agg.get(k) or {}).get("purchase_no") or ""))
                            for k in need_cat_keys
                        ],
                    )
                    or {}
                ).items()
            }
        except Exception:
            inferred_cat = {}

    out: list[dict[str, Any]] = []
    for lk, slot in agg.items():
        stats = stats_map.get(lk, {"pending": 0, "awaiting": 0, "shipped": 0})
        packed = (
            int(stats.get("pending") or 0)
            + int(stats.get("awaiting") or 0)
            + int(stats.get("shipped") or 0)
        )
        plan_qty = float(slot["plan_qty"] or 0)
        plan_shipped = float(slot.get("plan_shipped_qty") or 0)
        plan_remain = max(0.0, plan_qty - plan_shipped)
        order_qty = float(order_qty_map.get(lk) or slot.get("order_qty_snap") or 0)
        # 包装待完成：相对计划包装进度（仓侧看板用）
        plan_todo = max(0.0, plan_qty - float(packed))
        order_unpack = max(0.0, order_qty - float(packed))
        pending = int(shipable_map.get(lk) or 0)
        awaiting_qty = int(stats.get("awaiting") or 0)
        # 可发 = 已封箱待发库存（不跟计划剩余挂钩；计划只核算完成率）
        shipable = max(0, pending)
        box = box_map.get(lk) or {}
        cat = _norm_cat(str(slot.get("category") or "")) or inferred_cat.get(lk, "")
        if cat in ("pcba",):
            cat = "board"
        if cat in ("self_purchase", "fg"):
            cat = "finished"
        if cat not in ("board", "finished"):
            cat = "board"
        board_stock = float(pending) if cat == "board" else 0.0
        finished_stock = float(pending) if cat == "finished" else 0.0
        out.append(
            {
                "line_key": lk,
                "customer_id": slot["customer_id"],
                "customer_name": slot["customer_name"],
                "purchase_no": slot["purchase_no"],
                "model_code": slot["model_code"],
                "model_name": slot["model_name"],
                "order_qty": order_qty,
                "receive_qty": 0,
                "inbound_qty": packed,
                "pending_qty": pending,
                "shippable_qty": shipable,
                "awaiting_qty": awaiting_qty,
                "shipped_qty": int(stats.get("shipped") or 0),
                "balance_qty": order_qty - float(packed),
                "is_completed": plan_remain <= 1e-6,
                # 包装对齐字段
                "packed_qty": packed,
                "plan_qty": plan_qty,
                "plan_shipped_qty": plan_shipped,
                "plan_todo_qty": plan_todo,
                "order_unpack_qty": order_unpack,
                "box_count": int(box.get("box_count") or 0),
                "sealed_box_count": int(box.get("sealed_box_count") or 0),
                "open_box_count": int(box.get("open_box_count") or 0),
                "box_nos": str(box.get("box_nos") or ""),
                "sealed_box_nos": str(box.get("sealed_box_nos") or ""),
                "ship_plan_id": slot["ship_plan_ids"][0] if slot["ship_plan_ids"] else None,
                "ship_plan_no": " / ".join(slot["ship_plan_nos"]),
                "plan_date": slot["plan_date"],
                "plan_remain_qty": plan_remain,
                "category": cat,
                # 销售出库单表列：PCBA 半成品仓 / 整机成品仓（仅已封待发）
                "board_stock_qty": board_stock,
                "finished_stock_qty": finished_stock,
            }
        )
        if len(out) >= cap:
            break

    # 计划剩余优先
    out.sort(
        key=lambda r: (
            0 if float(r.get("plan_remain_qty") or 0) > 0 else 1,
            0 if float(r.get("shippable_qty") or 0) > 0 else 1,
            str(r.get("customer_name") or ""),
            str(r.get("purchase_no") or ""),
        )
    )
    return out


def _day_str(value: Any) -> str:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    s = str(value or "").strip()[:10]
    if len(s) >= 10:
        try:
            return date.fromisoformat(s).isoformat()
        except Exception:
            return s
    return s


def list_ship_board(
    db: Session,
    *,
    from_date: str | date | None = None,
    days: int = 7,
    category: str = "",
    keyword: str = "",
    limit: int = 800,
) -> dict[str, Any]:
    """发货日排看板：可发货池 + 按天已排数量（对齐排产计划日列）。"""
    start_s = _day_str(from_date) or date.today().isoformat()
    try:
        start = date.fromisoformat(start_s)
    except Exception:
        start = date.today()
        start_s = start.isoformat()
    span = max(1, min(int(days or 7), 31))
    day_keys = [(start + timedelta(days=i)).isoformat() for i in range(span)]
    cat = "" if (category or "").strip().lower() in ("", "all") else (category or "").strip()

    pool = list_ready_pool(
        db,
        category=cat,
        keyword=keyword,
        limit=max(1, min(int(limit or 800), 2000)),
    )

    plans = (
        db.query(ShipPlan)
        .filter(
            ShipPlan.plan_date >= day_keys[0],
            ShipPlan.plan_date <= day_keys[-1],
            ShipPlan.status.in_(("draft", "confirmed", "done")),
        )
        .all()
    )
    plan_by_id = {int(p.id): p for p in plans}
    plan_ids = list(plan_by_id.keys())
    lines = (
        db.query(ShipPlanLine).filter(ShipPlanLine.plan_id.in_(plan_ids)).all()
        if plan_ids
        else []
    )

    # line_key -> { day: { qty, plan_id, line_id, status, shipped_qty } }
    day_index: dict[str, dict[str, dict[str, Any]]] = {}
    day_keys_set = set(day_keys)
    for ln in lines:
        p = plan_by_id.get(int(ln.plan_id))
        if not p:
            continue
        dk = _day_str(p.plan_date)
        if dk not in day_keys_set:
            continue
        key = (ln.line_key or "").strip()
        if not key:
            continue
        bucket = day_index.setdefault(key, {})
        prev = bucket.get(dk)
        qty = float(ln.plan_qty or 0)
        shipped = float(ln.shipped_qty or 0)
        st = str(p.status or "draft")
        # 多计划同日同 key：数量累加；状态优先 confirmed/done
        if prev:
            qty += float(prev.get("qty") or 0)
            shipped += float(prev.get("shipped_qty") or 0)
            prev_st = str(prev.get("status") or "draft")
            if prev_st in ("confirmed", "done") and st == "draft":
                st = prev_st
            elif st == "draft" and prev_st == "draft":
                st = "draft"
            else:
                st = st if st in ("confirmed", "done") else prev_st
        bucket[dk] = {
            "qty": qty,
            "plan_id": int(p.id),
            "line_id": int(ln.id),
            "status": st,
            "shipped_qty": shipped,
        }

    rows: list[dict[str, Any]] = []
    for r in pool:
        key = str(r.get("line_key") or "").strip()
        day_map = day_index.get(key) or {}
        day_qty: dict[str, float] = {}
        day_meta: dict[str, dict[str, Any]] = {}
        planned_in_range = 0.0
        for dk in day_keys:
            cell = day_map.get(dk)
            q = float((cell or {}).get("qty") or 0)
            day_qty[dk] = q
            planned_in_range += q
            if cell:
                day_meta[dk] = {
                    "plan_id": cell.get("plan_id"),
                    "line_id": cell.get("line_id"),
                    "status": cell.get("status"),
                    "shipped_qty": float(cell.get("shipped_qty") or 0),
                }
        rows.append(
            {
                **r,
                "day_qty": day_qty,
                "day_meta": day_meta,
                "day_qty_sum": planned_in_range,
                "planned_in_range": planned_in_range,
            }
        )

    # 范围内有排量但已不在可排池的行（已排满）也展示
    pool_keys = {str(r.get("line_key") or "").strip() for r in rows}
    for key, day_map in day_index.items():
        if key in pool_keys:
            continue
        sample = None
        for ln in lines:
            if (ln.line_key or "").strip() == key:
                sample = ln
                break
        if not sample:
            continue
        day_qty = {dk: float((day_map.get(dk) or {}).get("qty") or 0) for dk in day_keys}
        day_meta = {
            dk: {
                "plan_id": cell.get("plan_id"),
                "line_id": cell.get("line_id"),
                "status": cell.get("status"),
                "shipped_qty": float(cell.get("shipped_qty") or 0),
            }
            for dk, cell in day_map.items()
            if dk in day_keys_set and cell
        }
        planned = sum(day_qty.values())
        rows.append(
            {
                "line_key": key,
                "so_id": 0,
                "so_no": "",
                "customer_id": sample.customer_id or "",
                "customer_name": sample.customer_name or "",
                "purchase_no": sample.purchase_no or "",
                "model_code": sample.model_code or "",
                "model_name": sample.model_name or "",
                "order_qty": float(sample.pending_snapshot or 0),
                "mo_qty": 0,
                "mo_count": 0,
                "mo_nos": [],
                "category": sample.category or "",
                "reserved_qty": planned,
                "available_qty": 0,
                "pending_qty": 0,
                "unit": sample.unit or "PCS",
                "day_qty": day_qty,
                "day_meta": day_meta,
                "day_qty_sum": planned,
                "planned_in_range": planned,
            }
        )

    rows.sort(
        key=lambda x: (
            str(x.get("customer_name") or ""),
            str(x.get("purchase_no") or ""),
            str(x.get("model_code") or ""),
        )
    )
    return {
        "from_date": day_keys[0],
        "days": span,
        "day_columns": day_keys,
        "rows": rows,
    }


def set_ship_day_qty(
    db: Session,
    *,
    line_key: str,
    plan_date: str | date,
    qty: float,
    remark: str = "",
    created_by: str = "",
) -> dict[str, Any]:
    """按天写入/更新发货日排数量（草稿计划）。qty<=0 删除该日草稿明细。"""
    day = _day_str(plan_date)
    if not day:
        raise ValueError("计划日期无效")
    lk = str(line_key or "").strip()
    if not lk:
        raise ValueError("缺少 line_key")
    want = max(0.0, float(qty or 0))

    pool = list_ready_pool(db, category="", keyword="", limit=2000)
    row = next((r for r in pool if str(r.get("line_key") or "").strip() == lk), None)

    # 当日该 key 已有明细
    existing_lines = (
        db.query(ShipPlanLine)
        .join(ShipPlan, ShipPlan.id == ShipPlanLine.plan_id)
        .filter(
            ShipPlan.plan_date == day,
            ShipPlan.status.in_(("draft", "confirmed", "done")),
            ShipPlanLine.line_key == lk,
        )
        .all()
    )
    draft_lines: list[ShipPlanLine] = []
    locked_qty = 0.0
    sample_locked: ShipPlanLine | None = None
    for ln in existing_lines:
        p = db.query(ShipPlan).filter(ShipPlan.id == ln.plan_id).first()
        st = str(getattr(p, "status", "") or "")
        if st == "draft":
            draft_lines.append(ln)
        else:
            locked_qty += float(ln.plan_qty or 0)
            sample_locked = ln

    if not row and not existing_lines:
        raise ValueError("未找到可发货订单行")

    available = float((row or {}).get("available_qty") or 0) if row else 0.0
    current_draft = sum(float(ln.plan_qty or 0) for ln in draft_lines)
    # available 已扣全部未完成预留，改当日草稿需加回本草稿量
    max_qty = max(0.0, available + current_draft + locked_qty)
    if want > max_qty + 1e-9:
        raise ValueError(f"超出可发数量（最多 {max_qty:g}）")
    if want < locked_qty - 1e-9:
        raise ValueError(f"已确认/已完成数量为 {locked_qty:g}，不可再下调")

    draft_target = max(0.0, want - locked_qty)
    src = row or {
        "customer_id": (sample_locked.customer_id if sample_locked else "")
        or (draft_lines[0].customer_id if draft_lines else ""),
        "customer_name": (sample_locked.customer_name if sample_locked else "")
        or (draft_lines[0].customer_name if draft_lines else ""),
        "purchase_no": (sample_locked.purchase_no if sample_locked else "")
        or (draft_lines[0].purchase_no if draft_lines else ""),
        "model_code": (sample_locked.model_code if sample_locked else "")
        or (draft_lines[0].model_code if draft_lines else ""),
        "model_name": (sample_locked.model_name if sample_locked else "")
        or (draft_lines[0].model_name if draft_lines else ""),
        "unit": (sample_locked.unit if sample_locked else "")
        or (draft_lines[0].unit if draft_lines else "PCS"),
        "category": (sample_locked.category if sample_locked else "")
        or (draft_lines[0].category if draft_lines else ""),
        "order_qty": float(
            (sample_locked.pending_snapshot if sample_locked else 0)
            or (draft_lines[0].pending_snapshot if draft_lines else 0)
            or 0
        ),
    }
    cid = str(src.get("customer_id") or "").strip()
    cname = str(src.get("customer_name") or "").strip() or "未命名客户"

    if draft_target <= 1e-9:
        for ln in draft_lines:
            pid = int(ln.plan_id)
            db.delete(ln)
            db.flush()
            remain = db.query(ShipPlanLine).filter(ShipPlanLine.plan_id == pid).count()
            if remain <= 0:
                p = db.query(ShipPlan).filter(ShipPlan.id == pid).first()
                if p and str(p.status or "") == "draft":
                    db.delete(p)
                    db.flush()
        return {
            "ok": True,
            "plan_date": day,
            "qty": locked_qty,
            "line_key": lk,
            "day_qty": locked_qty,
        }

    plan_q = db.query(ShipPlan).filter(ShipPlan.plan_date == day, ShipPlan.status == "draft")
    if cid:
        plan = plan_q.filter(ShipPlan.customer_id == cid).order_by(ShipPlan.id.desc()).first()
        if not plan:
            plan = (
                db.query(ShipPlan)
                .filter(
                    ShipPlan.plan_date == day,
                    ShipPlan.status == "draft",
                    ShipPlan.customer_name == cname,
                )
                .order_by(ShipPlan.id.desc())
                .first()
            )
    else:
        plan = plan_q.filter(ShipPlan.customer_name == cname).order_by(ShipPlan.id.desc()).first()

    if not plan:
        cat = str(src.get("category") or "").strip()
        plan = ShipPlan(
            plan_no=next_doc_number(db, "ship_plan"),
            status="draft",
            plan_date=day,
            customer_id=cid,
            customer_name=cname,
            category=cat,
            remark=str(remark or "").strip(),
            created_by=(created_by or "").strip(),
            created_at=_now(),
            updated_at=_now(),
        )
        db.add(plan)
        db.flush()

    if draft_lines:
        primary = draft_lines[0]
        primary.plan_qty = draft_target
        primary.model_code = str(src.get("model_code") or primary.model_code or "")
        primary.model_name = str(src.get("model_name") or primary.model_name or "")
        if remark:
            primary.remark = str(remark).strip()
        for extra in draft_lines[1:]:
            db.delete(extra)
        if int(primary.plan_id) != int(plan.id):
            old_pid = int(primary.plan_id)
            primary.plan_id = int(plan.id)
            db.flush()
            remain = db.query(ShipPlanLine).filter(ShipPlanLine.plan_id == old_pid).count()
            if remain <= 0:
                old_p = db.query(ShipPlan).filter(ShipPlan.id == old_pid).first()
                if old_p and str(old_p.status or "") == "draft":
                    db.delete(old_p)
                    db.flush()
    else:
        max_sort = (
            db.query(ShipPlanLine)
            .filter(ShipPlanLine.plan_id == plan.id)
            .count()
        )
        db.add(
            ShipPlanLine(
                plan_id=int(plan.id),
                sort_order=max_sort + 1,
                line_key=lk,
                purchase_no=str(src.get("purchase_no") or ""),
                customer_id=cid,
                customer_name=cname,
                model_code=str(src.get("model_code") or ""),
                model_name=str(src.get("model_name") or ""),
                unit=str(src.get("unit") or "PCS"),
                category=str(src.get("category") or ""),
                plan_qty=draft_target,
                shipped_qty=0,
                pending_snapshot=float(src.get("order_qty") or src.get("mo_qty") or 0),
                remark=str(remark or "").strip(),
            )
        )
        db.flush()

    plan.updated_at = _now()
    db.flush()
    return {
        "ok": True,
        "plan_id": int(plan.id),
        "plan_no": str(plan.plan_no or ""),
        "plan_date": day,
        "qty": locked_qty + draft_target,
        "line_key": lk,
        "day_qty": locked_qty + draft_target,
    }


def confirm_ship_day(
    db: Session,
    *,
    plan_date: str | date,
    operator: str = "",
) -> dict[str, Any]:
    """确认某一天的全部草稿发货计划。"""
    day = _day_str(plan_date)
    if not day:
        raise ValueError("计划日期无效")
    plans = (
        db.query(ShipPlan)
        .filter(ShipPlan.plan_date == day, ShipPlan.status == "draft")
        .order_by(ShipPlan.id.asc())
        .all()
    )
    confirmed = 0
    plan_nos: list[str] = []
    for p in plans:
        lines = db.query(ShipPlanLine).filter(ShipPlanLine.plan_id == p.id).all()
        if not lines:
            continue
        set_plan_status(db, int(p.id), "confirmed", operator=operator)
        confirmed += 1
        if p.plan_no:
            plan_nos.append(str(p.plan_no))
    return {
        "ok": True,
        "plan_date": day,
        "confirmed_count": confirmed,
        "plan_nos": plan_nos,
    }
