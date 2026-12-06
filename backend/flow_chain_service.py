"""销售订单流程链：按流程图聚合进度 + 一键下推下一步。"""
from __future__ import annotations

from typing import Any, Optional
from urllib.parse import quote

from sqlalchemy.orm import Session

from models import (
    ArReceivableStub,
    DeliveryNote,
    ErpSalesOrder,
    FgReceipt,
    OutsourceOrder,
    OutsourcePlan,
    OutsourcePlanLine,
    PreProductionPlan,
    PresalesInquiry,
    ProdMaterialDoc,
    ProductionOrder,
    ProductionPlan,
    ProductionPlanLine,
    PurchaseOrder,
    PurchasePlan,
    PurchasePlanLine,
    QuoteOrder,
    SalesIssue,
    SoMaterialLock,
)
from outsource_service import create_ww_from_plan
from planning_service import (
    compute_so_kitting,
    generate_mrp,
    latest_mrp_run_for_so,
    set_outsource_plan_status,
    set_production_plan_status,
    set_purchase_plan_status,
)
from production_service import _posted_fg_qty, create_mo_from_plan
from purchase_service import create_po_from_plan
from sales_service import (
    SO_STATUS_LABELS,
    SO_STATUS_RANK,
    advance_so_status_to,
    apply_so_status_name,
    is_so_ship_complete,
    qty_fully_shipped,
    get_sales_order,
    set_sales_order_status,
)
from shipping_service import (
    confirm_delivery,
    create_delivery_from_issue,
    create_issue_from_so,
    post_issue,
)
from so_eng_process_service import (
    confirm_so_eng_process,
    so_eng_process_payload,
    so_line_process_summaries,
    so_needs_eng_process,
)


def _step(
    key: str,
    title: str,
    *,
    status: str,
    docs: list[dict] | None = None,
    hint: str = "",
    detail: dict | None = None,
) -> dict:
    out = {
        "key": key,
        "title": title,
        "status": status,
        "docs": docs or [],
        "hint": hint,
    }
    if detail:
        out["detail"] = detail
    return out


def _so_seed_q(so: ErpSalesOrder) -> str:
    """下游筛选优先外部 PO，与前端 external_po_no||so_no 对齐。"""
    return quote((getattr(so, "external_po_no", None) or so.so_no or "").strip())


def _mo_fg_complete(db: Session, mo: ProductionOrder) -> bool:
    """成品入库完成：状态 fg_done/closed，或已过账入库合计 ≥ 加工数量。"""
    st = (mo.status or "").strip()
    if st in ("fg_done", "closed"):
        return True
    order_qty = float(mo.qty or 0)
    if order_qty <= 1e-6:
        return float(_posted_fg_qty(db, int(mo.id)) or 0) > 1e-6
    return float(_posted_fg_qty(db, int(mo.id)) or 0) + 1e-6 >= order_qty


def _mos_fg_complete(db: Session, mo_rows: list) -> bool:
    if not mo_rows:
        return False
    return all(_mo_fg_complete(db, m) for m in mo_rows if m.status != "void")


def _so_nav(path: str, so: ErpSalesOrder, so_q: str = "") -> str:
    nav = f"{path}?so_id={so.id}"
    q = so_q or _so_seed_q(so)
    if q:
        nav += f"&q={q}"
    return nav


def _so_orders_bind_path(so: ErpSalesOrder) -> str:
    """按订单类别打开对应销售订单列表并高亮。"""
    cat = (getattr(so, "order_category", None) or "board").strip() or "board"
    if cat not in ("board", "finished", "repair", "self_purchase"):
        cat = "board"
    slug = "self-purchase" if cat == "self_purchase" else cat
    return f"/sales/orders/{slug}?highlight={int(so.id)}&so_id={int(so.id)}"


def _actions_inbound_pre_kit(db: Session, so: ErpSalesOrder, so_q: str = "") -> list[dict] | None:
    """对齐 456 旧链路：齐套锁帐 → PMC 排产计划 →（返回 None 后由上层下推加工单）。

    入库汇合不强制挡后续；不再把主链拽去「预生产计划」。
    已有关联加工单时视为已越过本闸。
    """
    from mc_kitting_lock import active_lock_for_so

    has_mo = (
        db.query(ProductionOrder.id)
        .filter(ProductionOrder.source_so_id == int(so.id), ProductionOrder.status != "void")
        .first()
    )
    if has_mo:
        return None

    # 1) 先齐套锁帐（进入排产计划的硬前置，与 456 / assert_so_kit_locked_ready_for_plan 一致）
    if not active_lock_for_so(db, int(so.id)):
        return [
            _action(
                "hint_mc_kitting",
                "去物料齐套锁帐",
                navigate=_so_nav("/planning/mc-kitting", so, so_q),
            )
        ]

    # 2) 进生产指挥台（挂线/日排/下达；后台隐式建审排产计划）
    plans = _plans_for_so(db, int(so.id)).get("production") or []
    if not plans:
        return [
            _action(
                "hint_production_plan",
                "去生产指挥台",
                navigate=_so_nav("/planning/pmc-schedule", so, so_q),
            )
        ]
    draft_plans = [p for p in plans if p.status == "draft"]
    if draft_plans:
        return [
            _action(
                "hint_production_plan",
                "去指挥台确认下达",
                navigate=_so_nav("/planning/pmc-schedule", so, so_q),
            )
        ]
    # 已有确认/下达的排产计划：交由上层 mo_from_so / push_production 下推加工单
    return None


def _actions_purchase_followup(
    db: Session,
    so: ErpSalesOrder,
    po_rows: list,
    so_q: str = "",
) -> list[dict] | None:
    """采购执行跟催：确认 → 到货 → 送检 → 退货/过账；都完成后返回 None（再进入库汇合）。"""
    from models import PurchaseInspect, PurchaseOrderLine, PurchaseReceipt, PurchaseReturn

    if not po_rows:
        return None

    drafts = [p for p in po_rows if p.status == "draft"]
    if drafts:
        p0 = drafts[0]
        nav = f"/purchase/orders?id={p0.id}&so_id={so.id}"
        qq = so_q or quote((p0.po_no or "").strip())
        if qq:
            nav += f"&q={qq}"
        return [_action("hint_purchase_confirm", "去确认采购单", navigate=nav)]

    for po in po_rows:
        if po.status in ("void", "closed"):
            continue
        lines = db.query(PurchaseOrderLine).filter(PurchaseOrderLine.po_id == po.id).all()
        open_qty = sum(max(0.0, float(ln.qty or 0) - float(ln.arrived_qty or 0)) for ln in lines)
        if open_qty > 1e-6:
            nav = f"/purchase/orders?id={po.id}&so_id={so.id}"
            qq = so_q or quote((po.po_no or "").strip())
            if qq:
                nav += f"&q={qq}"
            return [_action("hint_purchase_arrival", "去采购单登记到货", navigate=nav)]

    po_ids = [int(p.id) for p in po_rows]
    pending = (
        db.query(PurchaseInspect)
        .filter(
            PurchaseInspect.po_id.in_(po_ids),
            PurchaseInspect.status != "void",
            PurchaseInspect.result == "pending",
        )
        .order_by(PurchaseInspect.id.desc())
        .first()
    )
    if pending:
        nav = f"/purchase/inspect?id={int(pending.id)}&so_id={so.id}"
        qq = quote((pending.inspect_no or "").strip()) or so_q
        if qq:
            nav += f"&q={qq}"
        return [_action("hint_purchase_inspect", "去采购送检判定", navigate=nav)]

    draft_ret = (
        db.query(PurchaseReturn)
        .filter(PurchaseReturn.po_id.in_(po_ids), PurchaseReturn.status == "draft")
        .order_by(PurchaseReturn.id.desc())
        .first()
    )
    if draft_ret:
        nav = f"/purchase/return?id={int(draft_ret.id)}&so_id={so.id}"
        qq = quote((draft_ret.return_no or "").strip()) or so_q
        if qq:
            nav += f"&q={qq}"
        return [_action("hint_purchase_return", "去确认采购退货", navigate=nav)]

    fail_insp = (
        db.query(PurchaseInspect)
        .filter(
            PurchaseInspect.po_id.in_(po_ids),
            PurchaseInspect.status != "void",
            PurchaseInspect.result.in_(("fail", "partial")),
        )
        .order_by(PurchaseInspect.id.desc())
        .all()
    )
    for insp in fail_insp:
        has_ret = (
            db.query(PurchaseReturn.id)
            .filter(
                PurchaseReturn.inspect_id == int(insp.id),
                PurchaseReturn.status != "void",
            )
            .first()
        )
        if not has_ret:
            nav = f"/purchase/inspect?id={int(insp.id)}&so_id={so.id}"
            qq = quote((insp.inspect_no or "").strip()) or so_q
            if qq:
                nav += f"&q={qq}"
            return [_action("hint_purchase_return", "去建采购退货", navigate=nav)]

    for po in po_rows:
        if po.status in ("void", "closed"):
            continue
        lines = db.query(PurchaseOrderLine).filter(PurchaseOrderLine.po_id == po.id).all()
        arrived = sum(float(ln.arrived_qty or 0) for ln in lines)
        if arrived <= 1e-6:
            continue
        has_insp = (
            db.query(PurchaseInspect.id)
            .filter(PurchaseInspect.po_id == po.id, PurchaseInspect.status != "void")
            .first()
        )
        if not has_insp:
            nav = f"/purchase/orders?id={po.id}&so_id={so.id}"
            qq = so_q or quote((po.po_no or "").strip())
            if qq:
                nav += f"&q={qq}"
            return [_action("hint_purchase_inspect", "去采购单建送检", navigate=nav)]

    draft_rcpt = (
        db.query(PurchaseReceipt)
        .filter(PurchaseReceipt.po_id.in_(po_ids), PurchaseReceipt.status == "draft")
        .order_by(PurchaseReceipt.id.desc())
        .first()
    )
    if draft_rcpt:
        nav = f"/purchase/receipt?id={int(draft_rcpt.id)}&so_id={so.id}"
        qq = quote((draft_rcpt.receipt_no or "").strip()) or so_q
        if qq:
            nav += f"&q={qq}"
        return [_action("hint_purchase_post", "去采购入库过账", navigate=nav)]

    return None


def _actions_outsource_followup(
    db: Session,
    so: ErpSalesOrder,
    ww_rows: list,
    so_q: str = "",
) -> list[dict] | None:
    """委外执行跟催：确认 → 发料 → 送检 → 退货/过账；都完成后返回 None。"""
    from models import OutsourceInspect, OutsourceReceipt, OutsourceReturn

    if not ww_rows:
        return None

    drafts = [w for w in ww_rows if w.status == "draft"]
    if drafts:
        w0 = drafts[0]
        nav = f"/outsource/orders?id={w0.id}&so_id={so.id}"
        qq = so_q or quote((w0.ww_no or "").strip())
        if qq:
            nav += f"&q={qq}"
        return [_action("hint_outsource_confirm", "去确认委外单", navigate=nav)]

    for ww in ww_rows:
        if ww.status in ("void", "closed"):
            continue
        if ww.status == "confirmed":
            nav = f"/outsource/orders?id={ww.id}&so_id={so.id}"
            qq = so_q or quote((ww.ww_no or "").strip())
            if qq:
                nav += f"&q={qq}"
            return [_action("hint_outsource_ship", "去委外单发料", navigate=nav)]

    ww_ids = [int(w.id) for w in ww_rows]
    pending = (
        db.query(OutsourceInspect)
        .filter(
            OutsourceInspect.ww_id.in_(ww_ids),
            OutsourceInspect.status != "void",
            OutsourceInspect.result == "pending",
        )
        .order_by(OutsourceInspect.id.desc())
        .first()
    )
    if pending:
        nav = f"/outsource/inspect?id={int(pending.id)}&so_id={so.id}"
        qq = quote((pending.inspect_no or "").strip()) or so_q
        if qq:
            nav += f"&q={qq}"
        return [_action("hint_outsource_inspect", "去委外送检判定", navigate=nav)]

    draft_ret = (
        db.query(OutsourceReturn)
        .filter(OutsourceReturn.ww_id.in_(ww_ids), OutsourceReturn.status == "draft")
        .order_by(OutsourceReturn.id.desc())
        .first()
    )
    if draft_ret:
        nav = f"/outsource/return?id={int(draft_ret.id)}&so_id={so.id}"
        qq = quote((draft_ret.return_no or "").strip()) or so_q
        if qq:
            nav += f"&q={qq}"
        return [_action("hint_outsource_return", "去确认委外退货", navigate=nav)]

    fail_insp = (
        db.query(OutsourceInspect)
        .filter(
            OutsourceInspect.ww_id.in_(ww_ids),
            OutsourceInspect.status != "void",
            OutsourceInspect.result.in_(("fail", "partial")),
        )
        .order_by(OutsourceInspect.id.desc())
        .all()
    )
    for insp in fail_insp:
        has_ret = (
            db.query(OutsourceReturn.id)
            .filter(
                OutsourceReturn.inspect_id == int(insp.id),
                OutsourceReturn.status != "void",
            )
            .first()
        )
        if not has_ret:
            nav = f"/outsource/inspect?id={int(insp.id)}&so_id={so.id}"
            qq = quote((insp.inspect_no or "").strip()) or so_q
            if qq:
                nav += f"&q={qq}"
            return [_action("hint_outsource_return", "去建委外退货", navigate=nav)]

    for ww in ww_rows:
        if ww.status not in ("shipped", "partial"):
            continue
        has_insp = (
            db.query(OutsourceInspect.id)
            .filter(OutsourceInspect.ww_id == ww.id, OutsourceInspect.status != "void")
            .first()
        )
        if not has_insp:
            nav = f"/outsource/orders?id={ww.id}&so_id={so.id}"
            qq = so_q or quote((ww.ww_no or "").strip())
            if qq:
                nav += f"&q={qq}"
            return [_action("hint_outsource_inspect", "去委外单建送检", navigate=nav)]

    draft_rcpt = (
        db.query(OutsourceReceipt)
        .filter(OutsourceReceipt.ww_id.in_(ww_ids), OutsourceReceipt.status == "draft")
        .order_by(OutsourceReceipt.id.desc())
        .first()
    )
    if draft_rcpt:
        nav = f"/outsource/receipt?id={int(draft_rcpt.id)}&so_id={so.id}"
        qq = quote((draft_rcpt.receipt_no or "").strip()) or so_q
        if qq:
            nav += f"&q={qq}"
        return [_action("hint_outsource_post", "去委外入库过账", navigate=nav)]

    return None


def _finance_recon_nav(so: ErpSalesOrder, so_q: str = "") -> str:
    parts = [f"so_id={so.id}"]
    sn = (getattr(so, "so_no", None) or "").strip()
    if sn:
        parts.append(f"so_no={quote(sn)}")
    q = so_q or _so_seed_q(so)
    if q:
        parts.append(f"q={q}")
    return "/finance/so-recon?" + "&".join(parts)


def _iso_dt(val) -> str:
    if not val:
        return ""
    try:
        return val.isoformat()
    except Exception:
        return str(val)


def _so_submit_actor(so: ErpSalesOrder) -> tuple[str, str]:
    """录单节点：优先商务提交财务痕迹，其次工程确认，再回退创建人。"""
    by = (getattr(so, "finance_submitted_by", None) or "").strip()
    at = _iso_dt(getattr(so, "finance_submitted_at", None))
    if by or at:
        return by, at
    by = (getattr(so, "so_confirmed_by", None) or "").strip()
    at = _iso_dt(getattr(so, "so_confirmed_at", None))
    if by or at:
        return by, at
    by = (getattr(so, "created_by", None) or "").strip()
    at = _iso_dt(getattr(so, "created_at", None))
    st = (so.status or "").strip()
    # 已离开草稿但无提交痕迹：至少展示创建人/创建时间，避免横杠
    if st and st not in ("draft", "void") and (by or at):
        return by, at
    return by, at


def _so_confirm_detail(so: ErpSalesOrder) -> dict[str, Any]:
    by, at = _so_submit_actor(so)
    return {
        "confirmed_by": by,
        "confirmed_at": at,
        "created_by": (getattr(so, "created_by", None) or "").strip(),
        "remark": (getattr(so, "remark", None) or "").strip(),
        "finance_submitted_by": (getattr(so, "finance_submitted_by", None) or "").strip(),
        "finance_submitted_at": _iso_dt(getattr(so, "finance_submitted_at", None)),
    }


def _so_confirm_hint(so: ErpSalesOrder, *, bom_bound: bool, any_bom: bool) -> str:
    parts = [f"BOM={'齐全' if bom_bound else ('部分' if any_bom else '未绑')}"]
    by, at = _so_submit_actor(so)
    st = (so.status or "").strip()
    if st == "draft":
        parts.append("录单后提交财务审核")
    elif st == "pending_finance":
        parts.append("待财务审核")
    elif st == "pending_eng":
        parts.append("财务已过，待工程核对")
    elif by or at:
        who = by or "（未记名）"
        when = at.replace("T", " ")[:19] if at else ""
        parts.append(f"提交人 {who}" + (f" · {when}" if when else ""))
    return "；".join(parts)


def _action(code: str, label: str, **extra: Any) -> dict:
    out = {"code": code, "label": label}
    out.update(extra)
    return out


def _plans_for_so(db: Session, so_id: int) -> dict[str, list[Any]]:
    pur_ids = {
        r[0]
        for r in db.query(PurchasePlanLine.plan_id).filter(PurchasePlanLine.source_so_id == so_id).distinct().all()
    }
    prod_ids = {
        r[0]
        for r in db.query(ProductionPlanLine.plan_id)
        .filter(ProductionPlanLine.source_so_id == so_id)
        .distinct()
        .all()
    }
    outs_ids = {
        r[0]
        for r in db.query(OutsourcePlanLine.plan_id).filter(OutsourcePlanLine.source_so_id == so_id).distinct().all()
    }
    return {
        "purchase": list(
            db.query(PurchasePlan)
            .filter(PurchasePlan.id.in_(list(pur_ids)), PurchasePlan.status != "void")
            .all()
        )
        if pur_ids
        else [],
        "production": list(
            db.query(ProductionPlan)
            .filter(ProductionPlan.id.in_(list(prod_ids)), ProductionPlan.status != "void")
            .all()
        )
        if prod_ids
        else [],
        "outsource": list(
            db.query(OutsourcePlan)
            .filter(OutsourcePlan.id.in_(list(outs_ids)), OutsourcePlan.status != "void")
            .all()
        )
        if outs_ids
        else [],
    }


def _ar_for_deliveries(db: Session, deliveries: list[DeliveryNote]) -> list:
    if not deliveries:
        return []
    deli_ids = [d.id for d in deliveries]
    rows = (
        db.query(ArReceivableStub)
        .filter(
            ArReceivableStub.source_type.in_(("delivery_note", "delivery")),
            ArReceivableStub.source_id.in_(deli_ids),
            ArReceivableStub.status != "void",
        )
        .all()
    )
    if rows:
        return rows
    nos = [d.delivery_no for d in deliveries if d.delivery_no]
    if nos:
        return (
            db.query(ArReceivableStub)
            .filter(ArReceivableStub.source_no.in_(nos), ArReceivableStub.status != "void")
            .all()
        )
    return []


def _docs_plan(kind: str, rows: list) -> list[dict]:
    return [{"kind": f"{kind}_plan", "id": p.id, "no": p.plan_no, "status": p.status} for p in rows]


def _status_plan_rows(rows: list) -> str:
    if not rows:
        return "pending"
    if any((p.status or "") == "draft" for p in rows):
        return "active"
    if all((p.status or "") in ("confirmed", "released", "closed", "done") for p in rows):
        return "done"
    return "active"


def _status_exec_docs(*, need: bool, docs: list, plans_ready: bool, upstream_done: bool) -> str:
    if not need:
        return "skipped"
    if docs:
        return "done"
    if plans_ready or upstream_done:
        return "active"
    return "pending"


def _build_fine_steps(
    db: Session,
    *,
    so: ErpSalesOrder,
    so_status: str,
    so_docs: list[dict],
    bom_bound: bool,
    any_bom: bool,
    ps_status: str,
    presales_docs: list[dict],
    plans: dict[str, list],
    has_any_plan: bool,
    mrp_status: str,
    po_rows: list,
    mo_rows: list,
    ww_rows: list,
    pick_docs: list[dict],
    fg_docs: list[dict],
    issues: list,
    deliveries: list,
    ship_docs: list[dict],
    ship_status: str,
    ar_docs: list[dict],
    ar_status: str,
    qty: float,
    shipped: float,
) -> list[dict]:
    """主链细节点（按本单裁剪支线）。"""
    steps: list[dict] = []
    if ps_status != "skipped" or presales_docs:
        steps.append(_step("presales", "售前", status=ps_status, docs=presales_docs, hint="无来源可跳过"))

    steps.append(
        _step(
            "sales_order",
            "商务录单提交",
            status=so_status,
            docs=so_docs,
            hint=_so_confirm_hint(so, bom_bound=bom_bound, any_bom=any_bom),
            detail=_so_confirm_detail(so),
        )
    )

    # 财务审核订单：录单提交后、工程核对前
    fin_by = (getattr(so, "finance_approved_by", None) or "").strip()
    fin_at = _iso_dt(getattr(so, "finance_approved_at", None))
    if so.status == "pending_finance":
        fin_st, fin_hint = "active", "财务审核本单金额/条款后通过"
    elif so.status in ("pending_eng", "confirmed", "planning", "executing", "partial_shipped", "done", "closed") or fin_by:
        fin_st = "done"
        fin_hint = "财务已审核"
        if fin_by:
            fin_hint += f" · {fin_by}"
        if fin_at:
            fin_hint += f" · {fin_at.replace('T', ' ')[:19]}"
    elif so.status == "void":
        fin_st, fin_hint = "skipped", "已作废"
    else:
        fin_st, fin_hint = "pending", "先由销售提交财务审核"
    steps.append(_step("finance_approve", "财务审核订单", status=fin_st, hint=fin_hint))

    # 工程核对 BOM：须人工查看明细并确认坐标/Gerber，已绑 BOM 编号不算完成
    needs_eng_bom = so.require_bom or (getattr(so, "order_category", None) or "") in ("board", "finished")
    eng_bom_ok = bool(getattr(so, "eng_bom_checked", False))
    past_eng_bom = so.status in ("confirmed", "planning", "executing", "partial_shipped", "done", "closed")
    if needs_eng_bom:
        if so.status in ("draft", "pending_finance"):
            bind_st, bind_hint = "pending", "先过财务审核，再由工程核对 BOM明细/坐标/Gerber"
        elif so.status == "void":
            bind_st, bind_hint = "skipped", "已作废"
        elif eng_bom_ok or past_eng_bom:
            bind_st = "done"
            by = (getattr(so, "eng_bom_checked_by", None) or "").strip()
            at = _iso_dt(getattr(so, "eng_bom_checked_at", None))
            bind_hint = "工程已核对 BOM明细、坐标与 Gerber"
            if by:
                bind_hint += f" · {by}"
            if at:
                bind_hint += f" · {at.replace('T', ' ')[:19]}"
        elif so.status == "pending_eng":
            bind_st, bind_hint = "active", "请工程查看 BOM明细，并确认坐标与 Gerber 齐全正确"
            if not bom_bound:
                bind_hint += "（行上尚未选定 BOM）"
        else:
            bind_st = "active" if so.status not in ("closed",) else "pending"
            bind_hint = "请工程核对 BOM明细、坐标与 Gerber"
        steps.append(
            _step(
                "bind_bom",
                "工程核对BOM",
                status=bind_st,
                hint=bind_hint,
            )
        )

    # 工程核对工序/资料：财务通过后、跑 MRP 前（财务门前即使残留 confirmed 标记也不算完成）
    eng_confirmed = bool(getattr(so, "eng_process_confirmed", False))
    before_eng_gate = so.status in ("draft", "pending_finance", "void")
    has_downstream = bool(mo_rows) or bool(plans["purchase"] or plans["production"] or plans["outsource"]) or mrp_status in (
        "done",
        "skipped",
    )
    past_eng_gate = so.status in ("executing", "partial_shipped", "done", "closed") or float(shipped or 0) > 0
    if so.status in ("draft", "pending_finance"):
        eng_st, eng_hint = "pending", "先过财务审核"
    elif so.status == "void":
        eng_st, eng_hint = "skipped", "已作废"
    elif eng_confirmed and not before_eng_gate:
        by = (getattr(so, "eng_process_confirmed_by", None) or "").strip()
        at = _iso_dt(getattr(so, "eng_process_confirmed_at", None))
        eng_st = "done"
        eng_hint = "已核对工序与资料，可随时更改"
        if by:
            eng_hint += f" · {by}"
        if at:
            eng_hint += f" · {at.replace('T', ' ')[:19]}"
    elif has_downstream or past_eng_gate:
        eng_st, eng_hint = "skipped", "已越过本步，仍可更改生产工艺（与全链路工序产出一致）"
    elif so.status == "pending_eng":
        eng_st, eng_hint = "active", "请工程核对生产工艺（与全链路工序产出一致）"
    else:
        eng_st, eng_hint = "active", "请工程核对生产工艺（与全链路工序产出一致）"
    eng_payload = so_eng_process_payload(so)
    steps.append(
        _step(
            "eng_process",
            "工程核对生产工艺",
            status=eng_st,
            hint=eng_hint,
            detail={
                "confirmed_by": eng_payload.get("confirmed_by") or "",
                "confirmed_at": eng_payload.get("confirmed_at") or "",
                "route_display": eng_payload.get("route_display") or "",
                "selected_labels": eng_payload.get("selected_labels") or [],
            },
        )
    )

    # 主链不走 MRP（对齐 456）：工程完成后 → 齐套锁帐 → PMC 排产计划 → 加工单 → 领料过站…
    eng_done_for_chain = bool(getattr(so, "eng_process_confirmed", False)) or so.status in (
        "confirmed",
        "planning",
        "executing",
        "partial_shipped",
        "done",
        "closed",
    )
    pre_rows = (
        db.query(PreProductionPlan)
        .filter(PreProductionPlan.so_id == so.id, PreProductionPlan.status != "void")
        .order_by(PreProductionPlan.id.desc())
        .all()
    )
    lock_row = (
        db.query(SoMaterialLock)
        .filter(SoMaterialLock.so_id == so.id, SoMaterialLock.status == "posted")
        .order_by(SoMaterialLock.id.desc())
        .first()
    )
    # 对齐 456：主链不再展示「物料入库汇合」闸口（到料在仓库入库/齐套运算里体现，不单独占流程步）
    show_inbound_chain = eng_done_for_chain or bool(mo_rows) or bool(pre_rows) or bool(lock_row)
    if show_inbound_chain:
        any_issued_early = any(float(getattr(m, "issued_sets", 0) or 0) > 0 for m in mo_rows)
        # 对齐 456：主链展示「齐套 → PMC 排产计划 → 加工单」；预生产仅作旁路痕迹，不占主闸
        kit_docs = (
            [{"kind": "mc_kitting", "id": lock_row.id, "no": lock_row.lock_no, "status": lock_row.status}]
            if lock_row
            else []
        )
        if lock_row:
            kit_st, kit_hint = "done", f"已锁帐 {lock_row.lock_no}"
        elif any_issued_early:
            kit_st, kit_hint = "done", "已领料（旁路：建议仍补齐套锁帐）"
        elif eng_done_for_chain or mo_rows:
            kit_st, kit_hint = "active", "齐套运算后锁帐占库（再进生产指挥台）"
        else:
            kit_st, kit_hint = "pending", "工程完成后 → 物料齐套锁帐"
        steps.append(
            _step("mc_kitting", "物料齐套（锁帐）", status=kit_st, docs=kit_docs, hint=kit_hint)
        )

        prod_plans = list(plans.get("production") or [])
        plan_docs = [
            {"kind": "production_plan", "id": r.id, "no": r.plan_no, "status": r.status} for r in prod_plans
        ]
        # 无加工单且仍有采购跟催时，指挥台让路给缺料采购，避免时间线与按钮打架
        purchase_blocking = False
        if not mo_rows and po_rows:
            try:
                purchase_blocking = bool(_actions_purchase_followup(db, so, po_rows, _so_seed_q(so)))
            except Exception:
                purchase_blocking = False
        if purchase_blocking:
            plan_st, plan_hint = "pending", "先完成缺料采购到货/送检/入库，再进指挥台"
        elif prod_plans and all(r.status in ("confirmed", "released") for r in prod_plans):
            plan_st, plan_hint = "done", f"计划 {len(prod_plans)} 张（可在指挥台下达）"
        elif prod_plans:
            plan_st, plan_hint = "active", "到生产指挥台挂线后下达（自动审计划）"
        elif mo_rows:
            plan_st, plan_hint = "done", "已越过（已有加工单）"
        elif lock_row:
            plan_st, plan_hint = "active", "齐套已锁帐，可到生产指挥台挂线下达"
        else:
            plan_st, plan_hint = "pending", "齐套锁帐后 → 生产指挥台"
        steps.append(
            _step("production_plan", "生产指挥台", status=plan_st, docs=plan_docs, hint=plan_hint)
        )

        # 排产计划确认/下达后下推加工单（不经 MRP；与 456 一致）
        mo_docs = [{"kind": "production_order", "id": r.id, "no": r.mo_no, "status": r.status} for r in mo_rows]
        if mo_rows:
            mo_st, mo_hint = "done", f"已有加工单 {len(mo_rows)} 张"
        elif prod_plans and any(r.status in ("confirmed", "released") for r in prod_plans):
            mo_st, mo_hint = "active", "计划已就绪，可在指挥台或此处下达加工单"
        elif lock_row or any_issued_early:
            mo_st, mo_hint = "pending", "先到生产指挥台挂线下达"
        else:
            mo_st, mo_hint = "pending", "齐套 → 生产指挥台 → 下达加工单"
        steps.append(_step("production_order", "下推加工单", status=mo_st, docs=mo_docs, hint=mo_hint))

    # 生产执行：有加工单就显示领料/过站/成品入库
    if mo_rows:
        from board_progress import _mo_pick_satisfied, progress_for_mo

        open_mos = [m for m in mo_rows if m.status not in ("fg_done", "closed", "void")]
        pick_ok_flags = []
        for m in open_mos:
            try:
                ok, _ = _mo_pick_satisfied(db, m)
            except Exception:
                ok = float(getattr(m, "issued_sets", 0) or 0) > 1e-6
            pick_ok_flags.append(bool(ok))
        need_pick = bool(open_mos) and any(not x for x in pick_ok_flags)
        any_pick_ok = any(pick_ok_flags) if pick_ok_flags else False
        any_issued = any(float(getattr(m, "issued_sets", 0) or 0) > 0 for m in mo_rows) or any_pick_ok
        fg_done = _mos_fg_complete(db, [m for m in mo_rows if m.status != "void"])
        if not mo_rows:
            pick_st = "pending"
        elif need_pick:
            pick_st = "active"
        elif any_issued or fg_done:
            pick_st = "done"
        else:
            pick_st = "pending"
        steps.append(_step("material_issue", "生产领料", status=pick_st, docs=pick_docs))

        gaps = []
        for mo in mo_rows:
            if mo.status in ("void", "fg_done", "closed"):
                continue
            try:
                mat_ok, _ = _mo_pick_satisfied(db, mo)
            except Exception:
                mat_ok = float(mo.issued_sets or 0) > 1e-6
            if not mat_ok:
                continue
            info = progress_for_mo(db, mo)
            lab = (info.get("stuck_label") or "").strip()
            if lab and lab not in ("可入库",) and "入库" not in lab:
                gaps.append(f"{mo.mo_no}卡在{lab}")
        if not mo_rows:
            station_st, station_hint = "pending", "下推加工单并领料后过站"
        elif need_pick and not any_issued:
            station_st, station_hint = "pending", "先生产领料，再工序过站"
        elif gaps:
            station_st, station_hint = "active", "；".join(gaps[:3])
        elif fg_done:
            station_st, station_hint = "done", "工序已完成"
        elif any_issued:
            station_st, station_hint = "done", "最后一道已合格，可以成品入库"
        else:
            station_st, station_hint = "pending", "先生产领料，再工序过站"
        steps.append(
            _step(
                "process_station",
                "工序过站",
                status=station_st,
                hint=station_hint,
            )
        )

        if not mo_rows:
            fg_st = "pending"
        elif fg_done:
            fg_st = "done"
        elif any_issued and not gaps:
            fg_st = "active"
        elif any_issued:
            fg_st = "pending"
        else:
            fg_st = "pending"
        steps.append(_step("fg_receipt", "成品入库", status=fg_st, docs=fg_docs))

    # 出库 / 发货拆开
    issue_docs = [d for d in ship_docs if d.get("kind") == "sales_issue"]
    deli_docs = [d for d in ship_docs if d.get("kind") == "delivery"]
    if issues:
        if any(i.status == "draft" for i in issues):
            issue_st = "active"
        elif any(i.status == "posted" for i in issues):
            issue_st = "done"
        else:
            issue_st = "active"
    elif ship_status in ("active", "done") or mo_rows or has_any_plan:
        # 可进入出库阶段：成品入满（过账合计）才开放
        can_issue = False
        if mo_rows and _mos_fg_complete(db, [m for m in mo_rows if m.status != "void"]):
            can_issue = True
        if has_any_plan and not plans["production"] and not mo_rows:
            can_issue = True
        issue_st = "active" if can_issue else "pending"
    else:
        issue_st = "pending"
    steps.append(
        _step(
            "sales_issue",
            "销售出库",
            status=issue_st if issue_st != "pending" or ship_status != "done" else ship_status,
            docs=issue_docs,
            hint=f"出货 {shipped:g}/{qty:g}",
        )
    )

    if deliveries:
        deli_st = "done" if any(d.status == "confirmed" for d in deliveries) else "active"
    elif any(i.status == "posted" for i in issues):
        deli_st = "active"
    else:
        deli_st = "pending"
    steps.append(_step("delivery", "发货确认", status=deli_st, docs=deli_docs))

    steps.append(_step("finance_ar", "应收对账", status=ar_status, docs=ar_docs))
    return steps


def get_flow_chain(db: Session, so_id: int, *, mutate: bool = False) -> dict:
    so, lines = get_sales_order(db, so_id)
    # mutate=True（下推后）才补明细/绑BOM/推进状态；打开流程只读，避免写库抢锁和打库管王
    if mutate:
        if not lines and (so.order_kind == "kgw_import" or so.kgw_id):
            try:
                from kuguanwang_sales_sync import fill_so_details_from_kgw

                fill_so_details_from_kgw(db, so)
                db.flush()
                so, lines = get_sales_order(db, so_id)
            except Exception:
                pass
        try:
            from sales_service import auto_bind_so_line_boms

            if auto_bind_so_line_boms(db, so_id):
                so, lines = get_sales_order(db, so_id)
        except Exception:
            pass
    qty = sum(float(ln.qty or 0) for ln in lines)
    shipped = sum(float(ln.shipped_qty or 0) for ln in lines)
    bom_bound = all(bool(ln.bom_model_id) for ln in lines) if lines else False
    any_bom = any(bool(ln.bom_model_id) for ln in lines)

    presales_docs: list[dict] = []
    if so.inquiry_id:
        inq = db.query(PresalesInquiry).filter(PresalesInquiry.id == so.inquiry_id).first()
        if inq:
            presales_docs.append(
                {
                    "kind": "inquiry",
                    "id": inq.id,
                    "no": getattr(inq, "inquiry_no", None) or str(inq.id),
                    "status": inq.status,
                }
            )
    if so.quote_id:
        qrow = db.query(QuoteOrder).filter(QuoteOrder.id == so.quote_id).first()
        if qrow:
            quote_no = getattr(qrow, "quote_no", None) or str(qrow.id)
            presales_docs.append({"kind": "quote", "id": qrow.id, "no": quote_no, "status": qrow.status})
    ps_status = "done" if (so.inquiry_id or so.quote_id) else "skipped"

    so_docs = [{"kind": "sales_order", "id": so.id, "no": so.so_no, "status": so.status}]
    if so.status == "draft":
        so_status = "active"
    elif so.status in ("pending_finance", "pending_eng"):
        so_status = "done"
    elif so.status == "confirmed" and so.require_bom and not bom_bound:
        so_status = "active"
    elif so.status in ("confirmed", "planning", "executing", "partial_shipped", "done", "closed"):
        so_status = "done"
    else:
        so_status = "active"

    plans = _plans_for_so(db, so.id)
    has_any_plan = bool(plans["purchase"] or plans["production"] or plans["outsource"])
    plan_docs: list[dict] = []
    for kind, rows in plans.items():
        for p in rows:
            plan_docs.append({"kind": f"{kind}_plan", "id": p.id, "no": p.plan_no, "status": p.status})
    if not has_any_plan:
        mrp_status = "active" if so.status in ("confirmed", "planning", "executing") else "pending"
        if so.status != "draft" and latest_mrp_run_for_so(db, so.id):
            mrp_status = "done"
    else:
        draftish = [p for rows in plans.values() for p in rows if p.status == "draft"]
        mrp_status = "active" if draftish else "done"

    ship_complete = is_so_ship_complete(so, qty=qty, shipped=shipped)

    po_rows: list[PurchaseOrder] = []
    if plans["purchase"]:
        pids = [p.id for p in plans["purchase"]]
        po_rows = (
            db.query(PurchaseOrder)
            .filter(PurchaseOrder.source_plan_id.in_(pids), PurchaseOrder.status != "void")
            .all()
        )
    mo_rows = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.source_so_id == so.id, ProductionOrder.status != "void")
        .all()
    )
    ww_rows: list[OutsourceOrder] = []
    if plans["outsource"]:
        opids = [p.id for p in plans["outsource"]]
        ww_rows = (
            db.query(OutsourceOrder)
            .filter(OutsourceOrder.source_plan_id.in_(opids), OutsourceOrder.status != "void")
            .all()
        )
    exec_docs = (
        [{"kind": "purchase_order", "id": r.id, "no": r.po_no, "status": r.status} for r in po_rows]
        + [{"kind": "production_order", "id": r.id, "no": r.mo_no, "status": r.status} for r in mo_rows]
        + [{"kind": "outsource_order", "id": r.id, "no": r.ww_no, "status": r.status} for r in ww_rows]
    )
    need_exec = bool(plans["purchase"] or plans["production"] or plans["outsource"])
    plans_ready = has_any_plan and all(
        p.status in ("confirmed", "released") for rows in plans.values() for p in rows
    )
    # 已有关联加工单（含库管王同步）：执行步视为已完成/进行中
    if mo_rows or po_rows or ww_rows:
        exec_status = "done"
        if not need_exec and mo_rows:
            exec_hint = "已有加工单（同步或下推）"
        else:
            exec_hint = ""
    elif not need_exec:
        exec_status = "skipped" if mrp_status == "done" else "pending"
        exec_hint = ""
    elif not exec_docs:
        exec_status = "active" if plans_ready or mrp_status == "done" else "pending"
        exec_hint = ""
    else:
        exec_status = "done"
        exec_hint = ""

    issues = db.query(SalesIssue).filter(SalesIssue.so_id == so.id, SalesIssue.status != "void").all()
    deliveries = db.query(DeliveryNote).filter(DeliveryNote.so_id == so.id, DeliveryNote.status != "void").all()
    ship_docs = (
        [{"kind": "sales_issue", "id": r.id, "no": r.issue_no, "status": r.status} for r in issues]
        + [{"kind": "delivery", "id": r.id, "no": r.delivery_no, "status": r.status} for r in deliveries]
    )
    if float(shipped) + 1e-6 >= float(qty) > 0 and any(d.status == "confirmed" for d in deliveries):
        ship_status = "done"
    elif ship_complete:
        # 行已出齐或库管王已出库：无本系统出库/发货单也视为出货完成
        ship_status = "done"
    elif not issues:
        production_open = bool(plans["production"] or mo_rows)
        fg_ready = _mos_fg_complete(db, [m for m in mo_rows if m.status != "void"]) if mo_rows else False
        if production_open and not fg_ready:
            ship_status = "pending"
        elif so.status in ("planning", "executing", "partial_shipped") or mo_rows or fg_ready:
            ship_status = "active"
        else:
            ship_status = "pending"
    elif any(i.status == "draft" for i in issues):
        ship_status = "active"
    elif any(i.status == "posted" for i in issues) and not deliveries:
        ship_status = "active"
    elif deliveries and not any(d.status == "confirmed" for d in deliveries):
        ship_status = "active"
    elif float(shipped) + 1e-6 < float(qty):
        ship_status = "active"
    else:
        ship_status = "done"

    ar_rows = _ar_for_deliveries(db, deliveries)
    ar_docs = [
        {
            "kind": "ar",
            "id": r.id,
            "no": getattr(r, "stub_no", None) or getattr(r, "ar_no", None) or str(r.id),
            "status": getattr(r, "status", "open") or "open",
        }
        for r in ar_rows
    ]
    if ship_complete and so.status in ("done", "closed"):
        ar_status = "done" if ar_docs else "skipped"
    else:
        ar_status = "done" if ar_docs else ("active" if any(d.status == "confirmed" for d in deliveries) or ship_complete else "pending")

    # 无本地计划但已有同步加工单：MRP 步标为可跳过（数据已从库管王下来）
    if not has_any_plan and mo_rows and so.status != "draft":
        mrp_status = "skipped"
    # 已出齐 / 库管王已出库：不再催跑 MRP
    if ship_complete and not has_any_plan:
        mrp_status = "skipped"

    mo_ids = [m.id for m in mo_rows]
    pick_docs: list[dict] = []
    fg_docs: list[dict] = []
    if mo_ids:
        for r in (
            db.query(ProdMaterialDoc)
            .filter(ProdMaterialDoc.mo_id.in_(mo_ids), ProdMaterialDoc.kind == "issue")
            .order_by(ProdMaterialDoc.id.desc())
            .limit(20)
            .all()
        ):
            pick_docs.append(
                {"kind": "prod_material", "id": r.id, "no": r.doc_no, "status": r.status}
            )
        for r in (
            db.query(FgReceipt)
            .filter(FgReceipt.mo_id.in_(mo_ids))
            .order_by(FgReceipt.id.desc())
            .limit(20)
            .all()
        ):
            fg_docs.append(
                {
                    "kind": "fg_receipt",
                    "id": r.id,
                    "no": getattr(r, "receipt_no", None) or str(r.id),
                    "status": r.status,
                }
            )

    steps = _build_fine_steps(
        db,
        so=so,
        so_status=so_status,
        so_docs=so_docs,
        bom_bound=bom_bound,
        any_bom=any_bom,
        ps_status=ps_status,
        presales_docs=presales_docs,
        plans=plans,
        has_any_plan=has_any_plan,
        mrp_status=mrp_status,
        po_rows=po_rows,
        mo_rows=mo_rows,
        ww_rows=ww_rows,
        pick_docs=pick_docs,
        fg_docs=fg_docs,
        issues=issues,
        deliveries=deliveries,
        ship_docs=ship_docs,
        ship_status=ship_status,
        ar_docs=ar_docs,
        ar_status=ar_status,
        qty=qty,
        shipped=shipped,
    )

    if ship_complete:
        for st in steps:
            if st["key"] == "mrp" and st.get("status") == "skipped":
                st["hint"] = "库管王已出货，本步可跳过" if not mo_rows else (st.get("hint") or "已有加工单，本步可跳过")
            elif st["key"] == "sales_issue":
                st["status"] = "done"
                st["hint"] = f"出货 {shipped:g}/{qty:g}（库管王已出货）" if not issues else f"出货 {shipped:g}/{qty:g}"
            elif st["key"] == "delivery":
                st["status"] = "done"
                if not deliveries:
                    st["hint"] = "库管王已出货（无本系统发货单）"
            elif st["key"] == "finance_ar" and so.status not in ("done", "closed"):
                if st.get("status") in ("pending", "active"):
                    st["status"] = "active"
                    st["hint"] = st.get("hint") or "行已出齐，可对账关账"

    # 推导展示状态；仅 mutate 时落库推进
    display_status = _derive_so_status_from_flow(
        so,
        has_plan=has_any_plan,
        mo_rows=mo_rows,
        issues=issues,
        deliveries=deliveries,
        qty=qty,
        shipped=shipped,
    )
    if mutate:
        try:
            advance_so_status_to(db, so_id, display_status, user="")
            so, _ = get_sales_order(db, so_id)
            display_status = so.status
        except ValueError:
            apply_so_status_name(so)
            db.flush()

    view_status = (
        display_status
        if SO_STATUS_RANK.get(display_status, 0) >= SO_STATUS_RANK.get(so.status, 0)
        else so.status
    )
    # 财务/工程门未过时，展示状态不得高于库内真实状态
    if (so.status or "").strip() in ("draft", "pending_finance", "pending_eng"):
        view_status = so.status
    so_docs = [{"kind": "sales_order", "id": so.id, "no": so.so_no, "status": view_status}]
    if view_status == "draft":
        so_status = "active"
    elif view_status in ("pending_finance", "pending_eng"):
        so_status = "done"  # 录单已提交，停在财务/工程门
    elif view_status == "confirmed" and so.require_bom and not bom_bound:
        so_status = "active"
    elif view_status in ("confirmed", "planning", "executing", "partial_shipped", "done", "closed"):
        so_status = "done"
    else:
        so_status = "active"
    for st in steps:
        if st["key"] == "sales_order":
            st["status"] = so_status
            st["docs"] = so_docs
            st["hint"] = _so_confirm_hint(so, bom_bound=bom_bound, any_bom=any_bom)
            st["detail"] = _so_confirm_detail(so)
        elif st["key"] == "bind_bom":
            real_st = (so.status or "").strip()
            eng_bom_ok = bool(getattr(so, "eng_bom_checked", False))
            past_eng_bom = real_st in ("confirmed", "planning", "executing", "partial_shipped", "done", "closed")
            if real_st in ("draft", "pending_finance") or view_status in ("draft", "pending_finance"):
                st["status"] = "pending"
                st["hint"] = "先过财务审核，再由工程核对 BOM明细/坐标/Gerber"
            elif real_st == "void" or view_status == "void":
                st["status"] = "skipped"
                st["hint"] = "已作废"
            elif eng_bom_ok or past_eng_bom:
                st["status"] = "done"
                by = (getattr(so, "eng_bom_checked_by", None) or "").strip()
                at = _iso_dt(getattr(so, "eng_bom_checked_at", None))
                tip = "工程已核对 BOM明细、坐标与 Gerber"
                if by:
                    tip += f" · {by}"
                if at:
                    tip += f" · {at.replace('T', ' ')[:19]}"
                st["hint"] = tip
            else:
                st["status"] = "active"
                tip = "请工程查看 BOM明细，并确认坐标与 Gerber 齐全正确"
                if not bom_bound:
                    tip += "（行上尚未选定 BOM）"
                st["hint"] = tip
        elif st["key"] == "eng_process":
            eng_payload = so_eng_process_payload(so)
            eng_confirmed = bool(eng_payload.get("confirmed"))
            has_downstream = bool(mo_rows) or has_any_plan or mrp_status in ("done", "skipped")
            past = view_status in ("executing", "partial_shipped", "done", "closed") or float(shipped or 0) > 0
            real_st = (so.status or "").strip()
            if real_st in ("draft", "pending_finance") or view_status in ("draft", "pending_finance"):
                st["status"] = "pending"
                st["hint"] = "先过财务审核"
            elif eng_confirmed:
                by = (eng_payload.get("confirmed_by") or "").strip()
                at = (eng_payload.get("confirmed_at") or "").replace("T", " ")[:19]
                st["status"] = "done"
                st["hint"] = "已确认" + (f" · {by}" if by else "") + (f" · {at}" if at else "")
            elif has_downstream or past:
                st["status"] = "skipped"
                st["hint"] = "历史单已越过本步"
            elif view_status == "pending_eng" or real_st == "pending_eng":
                st["status"] = "active"
                st["hint"] = "请工程核对订单、BOM、资料与过站工序"
            else:
                st["status"] = "active"
                st["hint"] = "请工程核对订单、BOM、资料与过站工序"
            st["detail"] = {
                "confirmed_by": eng_payload.get("confirmed_by") or "",
                "confirmed_at": eng_payload.get("confirmed_at") or "",
                "route_display": eng_payload.get("route_display") or "",
                "selected_labels": eng_payload.get("selected_labels") or [],
            }
        elif st["key"] == "finance_approve":
            fin_by = (getattr(so, "finance_approved_by", None) or "").strip()
            fin_at = _iso_dt(getattr(so, "finance_approved_at", None))
            real_st = (so.status or "").strip()
            if real_st == "pending_finance":
                st["status"] = "active"
                st["hint"] = "财务审核本单金额/条款后通过"
            elif real_st in ("pending_eng", "confirmed", "planning", "executing", "partial_shipped", "done", "closed") or fin_by:
                st["status"] = "done"
                tip = "财务已审核"
                if fin_by:
                    tip += f" · {fin_by}"
                if fin_at:
                    tip += f" · {fin_at.replace('T', ' ')[:19]}"
                st["hint"] = tip
            elif real_st == "void":
                st["status"] = "skipped"
                st["hint"] = "已作废"
            else:
                st["status"] = "pending"
                st["hint"] = "先由销售提交财务审核"

    so_for_actions = so
    if view_status != so.status:

        class _SoView:
            pass

        so_for_actions = _SoView()
        for k in (
            "id",
            "so_no",
            "status",
            "status_name",
            "order_kind",
            "kgw_id",
            "require_bom",
            "eng_process_confirmed",
            "eng_process_confirmed_by",
            "eng_process_confirmed_at",
            "eng_process_json",
            "eng_bom_checked",
            "eng_bom_checked_by",
            "eng_bom_checked_at",
            "eng_bom_check_json",
            "material_source",
            "external_po_no",
            "customer_code",
            "customer_name",
            "order_category",
        ):
            setattr(so_for_actions, k, getattr(so, k, None))
        so_for_actions.status = view_status

    next_actions = _compute_next_actions(
        db,
        so=so_for_actions,
        bom_bound=bom_bound,
        plans=plans,
        po_rows=po_rows,
        mo_rows=mo_rows,
        ww_rows=ww_rows,
        issues=issues,
        deliveries=deliveries,
        ar_docs=ar_docs,
        shipped=shipped,
        qty=qty,
    )
    pmc_hint = "；".join(a["label"] for a in next_actions) if next_actions else "流程已完成或待人工处理"

    return {
        "so_id": so.id,
        "so_no": so.so_no,
        "external_po_no": (getattr(so, "external_po_no", None) or "") or "",
        "order_category": (getattr(so, "order_category", None) or "board") or "board",
        "customer_name": so.customer_name,
        # 机型工艺流程图查找用（仅展示，不参与扫码闸门）
        "customer_code": (getattr(so, "customer_code", None) or "").strip(),
        "status": view_status,
        "status_name": SO_STATUS_LABELS.get(view_status, getattr(so, "status_name", "") or view_status),
        "qty": qty,
        "shipped_qty": shipped,
        "steps": steps,
        "next_actions": next_actions,
        "next_step_label": next_actions[0]["label"] if next_actions else "暂无下一步",
        "pmc_hint": pmc_hint,
        "has_synced_mo": bool(mo_rows),
        "so_confirm": _so_confirm_detail(so),
        "eng_process": {
            **so_eng_process_payload(so),
            "multi_line": len(lines) > 1,
            # 多料号：顶层 steps 仅作确认快照预览，过站/卡控/工位入口以 lines[].process_steps 为准
            "station_truth": "per_line" if len(lines) > 1 else "so_or_line",
            "lines": so_line_process_summaries(lines),
        },
    }


def _derive_so_status_from_flow(
    so: ErpSalesOrder,
    *,
    has_plan: bool,
    mo_rows: list,
    issues: list,
    deliveries: list,
    qty: float,
    shipped: float,
) -> str:
    """根据流程链单据事实推导销售订单应处状态。"""
    if so.status in ("void", "closed"):
        return so.status
    # 财务/工程门未过：禁止按下游事实抬成「已确认」，否则界面假确认、mutate 还会写库跨门
    if so.status in ("draft", "pending_finance", "pending_eng"):
        return so.status
    # 行已出齐：即使无本系统发货单，也视为完成（库管王历史出货）
    if qty_fully_shipped(qty, shipped) or is_so_ship_complete(so, qty=qty, shipped=shipped):
        return "done"
    confirmed_dels = [d for d in deliveries if getattr(d, "status", "") == "confirmed"]
    if float(qty) > 0 and float(shipped) + 1e-6 >= float(qty) and confirmed_dels:
        return "done"
    if float(shipped) > 0:
        return "partial_shipped"
    if mo_rows or issues or deliveries:
        return "executing"
    if has_plan:
        return "planning"
    return "confirmed"


def _compute_next_actions(
    db: Session,
    *,
    so: ErpSalesOrder,
    bom_bound: bool,
    plans: dict,
    po_rows: list,
    mo_rows: list,
    ww_rows: list,
    issues: list,
    deliveries: list,
    ar_docs: list,
    shipped: float = 0,
    qty: float = 0,
    lite: bool = False,
) -> list[dict]:
    """主链（不走 MRP）：商务录单提交 → 财务审核 → 工程核对BOM → 工程核对生产工艺
    → 齐套锁帐 → PMC 排产计划 → 下达加工单 → 领料 → 工序过站 → 成品入库
    → 销售出库 → 发货确认 → 应收对账。

    lite=True：看板批量用，跳过 progress_for_mo 机台扫描（已领料统一提示入库）。
    """
    actions: list[dict] = []
    if so.status == "draft":
        return [
            _action(
                "submit_finance",
                "提交财务审核",
                navigate=f"/sales/orders?so_id={so.id}",
            )
        ]
    if so.status == "pending_finance":
        return [
            _action(
                "finance_approve",
                "去财务订单确认",
                navigate="/finance/order-confirm",
            )
        ]
    if so.status == "pending_eng":
        return [
            _action(
                "confirm_so",
                "去工程订单核对 BOM/生产工艺",
                navigate=f"/engineering/order-confirm?so_id={so.id}",
            )
        ]
    if so.status == "void":
        return []
    if so.status == "closed":
        return []

    ship_complete = is_so_ship_complete(so, qty=qty, shipped=shipped) or qty_fully_shipped(qty, shipped)

    if so.status == "done" or ship_complete:
        return [
            _action(
                "hint_finance_recon",
                "去财务对账关账",
                navigate=_finance_recon_nav(so),
            )
        ]

    eng_bom_ok = bool(getattr(so, "eng_bom_checked", False))
    needs_eng_bom = so.require_bom or (getattr(so, "order_category", None) or "") in ("board", "finished")
    if so.status == "pending_eng" and needs_eng_bom and (not bom_bound or not eng_bom_ok):
        return [
            _action(
                "hint_bind_bom",
                "请在工程订单核对 BOM明细/坐标/Gerber",
                navigate=f"/engineering/order-confirm?so_id={so.id}",
            )
        ]

    has_plan = bool(plans["purchase"] or plans["production"] or plans["outsource"])
    active = so.status in ("confirmed", "planning", "executing", "partial_shipped")
    so_q = _so_seed_q(so)

    if so_needs_eng_process(
        so, has_plan=has_plan, has_mo=bool(mo_rows), has_shipped=float(shipped or 0) > 0
    ):
        return [
            _action(
                "confirm_eng_process",
                "去工程订单核对生产工艺",
                navigate=f"/engineering/order-confirm?so_id={so.id}",
            )
        ]

    # 库管王部分出货：跟进剩余出货（不逼 MRP）
    if active and not mo_rows and not ship_complete:
        kind = (getattr(so, "order_kind", None) or "").strip()
        if kind == "kgw_import" and float(shipped or 0) > 1e-6:
            issue_nav = f"/shipping/issues?so_id={so.id}"
            if so_q:
                issue_nav += f"&q={so_q}"
            return [
                _action(
                    "hint_partial_ship",
                    "部分出货，跟进剩余出货",
                    navigate=issue_nav,
                )
            ]

    # 主链（无 MRP，对齐 456）：缺料采购跟催 → 齐套锁帐 → 指挥台 → 加工单
    if active and not mo_rows:
        try:
            purch = _actions_purchase_followup(db, so, po_rows, so_q)
            if purch:
                return purch
        except Exception:
            pass
        try:
            ww_acts = _actions_outsource_followup(db, so, ww_rows, so_q)
            if ww_acts:
                return ww_acts
        except Exception:
            pass
        try:
            kit_acts = _actions_inbound_pre_kit(db, so, so_q)
            if kit_acts:
                return kit_acts
        except Exception:
            pass
        # 齐套 + 排产计划已就绪：按计划/订单下推加工单
        return [_action("mo_from_so", "下达加工单（指挥台/计划）")]

    # 已有关联加工单：领料 → 工序卡点 → 可入库 →（入满后）出库
    if mo_rows and active:
        from board_progress import _mo_fg_path, _mo_pick_path, _mo_pick_satisfied, progress_for_mo

        open_mos = [m for m in mo_rows if m.status not in ("fg_done", "closed", "void")]
        fg_done = _mos_fg_complete(db, [m for m in mo_rows if m.status != "void"])
        if open_mos and not fg_done:
            # 0) 仍有可领且采购跟催未完：先补料到货，再领（部分领后缺料回插）
            try:
                need_more_pick = False
                for m in open_mos:
                    try:
                        ok, _ = _mo_pick_satisfied(db, m)
                    except Exception:
                        ok = True
                    if not ok:
                        need_more_pick = True
                        break
                if need_more_pick:
                    purch = _actions_purchase_followup(db, so, po_rows, so_q)
                    if purch:
                        return purch
            except Exception:
                pass
            # 1) 待领料优先
            for m in open_mos:
                try:
                    mat_ok, _ = _mo_pick_satisfied(db, m)
                except Exception:
                    mat_ok = float(getattr(m, "issued_sets", 0) or 0) > 1e-6
                if mat_ok:
                    continue
                return [
                    _action(
                        "hint_mo_pick",
                        f"去生产领料（{m.mo_no}）",
                        navigate=_mo_pick_path(m, db) or f"/warehouse/material?so_id={so.id}",
                    )
                ]
            # 2) 工序卡点（非可入库）
            info = None
            for m in open_mos:
                try:
                    cand = progress_for_mo(db, m)
                except Exception:
                    cand = {}
                lab = (cand.get("stuck_label") or "").strip()
                if lab and lab not in ("可入库",) and "入库" not in lab:
                    info = cand
                    break
            if info:
                return [
                    _action(
                        "hint_station",
                        f"卡在{info['stuck_label']}",
                        navigate=info.get("path") or "/production/stations",
                    )
                ]
            # 3) 可入库
            m0 = open_mos[0]
            return [
                _action(
                    "hint_mo_fg",
                    "去生产入库",
                    navigate=_mo_fg_path(m0, db),
                )
            ]

    if not issues:
        # 仅在有加工单且成品入满、或明确无排产计划需求时，才进入销售出库
        issue_nav = f"/shipping/issues?so_id={so.id}&create=1"
        if so_q:
            issue_nav += f"&q={so_q}"
        if active and (mo_rows or has_plan):
            if mo_rows and _mos_fg_complete(db, [m for m in mo_rows if m.status != "void"]):
                return [_action("issue_from_so", "下推销售出库单", navigate=issue_nav)]
            if has_plan and not plans["production"] and not mo_rows:
                return [_action("issue_from_so", "下推销售出库单", navigate=issue_nav)]
        return []

    draft_issues = [i for i in issues if i.status == "draft"]
    if draft_issues:
        d0 = draft_issues[0]
        issue_nav = f"/shipping/issues?id={d0.id}&so_id={so.id}"
        if so_q:
            issue_nav += f"&q={so_q}"
        elif d0.issue_no:
            issue_nav += f"&q={quote(d0.issue_no)}"
        return [
            _action(
                "post_issue",
                "过账销售出库",
                issue_id=d0.id,
                navigate=issue_nav,
            )
        ]

    posted = [i for i in issues if i.status == "posted"]
    delivered_issue_ids = {int(d.issue_id) for d in deliveries if getattr(d, "issue_id", None)}
    posted_open = next((i for i in posted if int(i.id) not in delivered_issue_ids), None)
    if posted_open:
        p0 = posted_open
        issue_nav = f"/shipping/issues?id={p0.id}&so_id={so.id}"
        if so_q:
            issue_nav += f"&q={so_q}"
        elif p0.issue_no:
            issue_nav += f"&q={quote(p0.issue_no)}"
        # 出库过账 → 先打包条码 → 再生成发货
        from models import SalesIssueBarcode

        has_pack = (
            db.query(SalesIssueBarcode.id)
            .filter(SalesIssueBarcode.issue_id == int(p0.id))
            .first()
            is not None
        )
        if not has_pack:
            pack_nav = issue_nav + ("&" if "?" in issue_nav else "?") + "pack=1"
            return [
                _action(
                    "hint_pack",
                    "登记打包条码",
                    issue_id=p0.id,
                    navigate=pack_nav,
                )
            ]
        return [
            _action(
                "delivery_from_issue",
                "生成发货单",
                issue_id=p0.id,
                navigate=issue_nav,
            )
        ]

    open_deli = [d for d in deliveries if d.status != "confirmed"]
    if open_deli:
        d0 = open_deli[0]
        deli_nav = f"/shipping/deliveries?id={d0.id}&so_id={so.id}"
        if so_q:
            deli_nav += f"&q={so_q}"
        elif d0.delivery_no:
            deli_nav += f"&q={quote(d0.delivery_no)}"
        return [
            _action(
                "confirm_delivery",
                "确认发货→应收",
                delivery_id=d0.id,
                navigate=deli_nav,
            )
        ]

    # 部分发货：数量未齐且成品已入满 → 继续下推销售出库（勿直接跳财务）
    if active and not ship_complete:
        issue_nav = f"/shipping/issues?so_id={so.id}&create=1"
        if so_q:
            issue_nav += f"&q={so_q}"
        fg_ready = bool(mo_rows) and _mos_fg_complete(db, [m for m in mo_rows if m.status != "void"])
        purch_only = (not mo_rows) and has_plan and not plans["production"]
        if fg_ready or purch_only:
            return [_action("issue_from_so", "下推销售出库单（未出齐）", navigate=issue_nav)]

    # 发货已确认且数量已齐（或上游 ship_complete 已拦）：财务对账关账
    if deliveries and any(d.status == "confirmed" for d in deliveries) and so.status != "closed":
        return [
            _action(
                "hint_finance_recon",
                "去财务对账关账",
                navigate=_finance_recon_nav(so, so_q),
            )
        ]

    return []


def batch_flow_board_summaries(db: Session, so_ids: list[int]) -> dict[int, dict[str, Any]]:
    """看板专用：一次预取多单计划/加工单/出库，lite 计算 next_actions（Sprint-3）。

    不构建完整 steps UI，不做 mutate/进度机台扫描。
    """
    from models import ErpSalesOrderLine

    ids: list[int] = []
    seen: set[int] = set()
    for x in so_ids or []:
        try:
            sid = int(x)
        except (TypeError, ValueError):
            continue
        if sid <= 0 or sid in seen:
            continue
        seen.add(sid)
        ids.append(sid)
    if not ids:
        return {}

    sos = db.query(ErpSalesOrder).filter(ErpSalesOrder.id.in_(ids)).all()
    so_by = {int(s.id): s for s in sos}

    lines_by: dict[int, list] = {}
    for ln in db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id.in_(ids)).all():
        lines_by.setdefault(int(ln.so_id), []).append(ln)

    # 计划：三线 plan_id ← line.source_so_id
    pur_plan_ids_by_so: dict[int, set[int]] = {i: set() for i in ids}
    prod_plan_ids_by_so: dict[int, set[int]] = {i: set() for i in ids}
    outs_plan_ids_by_so: dict[int, set[int]] = {i: set() for i in ids}
    for sid, pid in (
        db.query(PurchasePlanLine.source_so_id, PurchasePlanLine.plan_id)
        .filter(PurchasePlanLine.source_so_id.in_(ids))
        .distinct()
        .all()
    ):
        if sid and pid:
            pur_plan_ids_by_so.setdefault(int(sid), set()).add(int(pid))
    for sid, pid in (
        db.query(ProductionPlanLine.source_so_id, ProductionPlanLine.plan_id)
        .filter(ProductionPlanLine.source_so_id.in_(ids))
        .distinct()
        .all()
    ):
        if sid and pid:
            prod_plan_ids_by_so.setdefault(int(sid), set()).add(int(pid))
    for sid, pid in (
        db.query(OutsourcePlanLine.source_so_id, OutsourcePlanLine.plan_id)
        .filter(OutsourcePlanLine.source_so_id.in_(ids))
        .distinct()
        .all()
    ):
        if sid and pid:
            outs_plan_ids_by_so.setdefault(int(sid), set()).add(int(pid))

    all_pur = {p for s in pur_plan_ids_by_so.values() for p in s}
    all_prod = {p for s in prod_plan_ids_by_so.values() for p in s}
    all_outs = {p for s in outs_plan_ids_by_so.values() for p in s}
    pur_plans = (
        {int(p.id): p for p in db.query(PurchasePlan).filter(PurchasePlan.id.in_(list(all_pur))).all()}
        if all_pur
        else {}
    )
    prod_plans = (
        {int(p.id): p for p in db.query(ProductionPlan).filter(ProductionPlan.id.in_(list(all_prod))).all()}
        if all_prod
        else {}
    )
    outs_plans = (
        {int(p.id): p for p in db.query(OutsourcePlan).filter(OutsourcePlan.id.in_(list(all_outs))).all()}
        if all_outs
        else {}
    )

    mos_by: dict[int, list] = {i: [] for i in ids}
    for m in (
        db.query(ProductionOrder)
        .filter(ProductionOrder.source_so_id.in_(ids), ProductionOrder.status != "void")
        .all()
    ):
        mos_by.setdefault(int(m.source_so_id), []).append(m)

    po_by_plan: dict[int, list] = {}
    if all_pur:
        for po in (
            db.query(PurchaseOrder)
            .filter(PurchaseOrder.source_plan_id.in_(list(all_pur)), PurchaseOrder.status != "void")
            .all()
        ):
            po_by_plan.setdefault(int(po.source_plan_id), []).append(po)
    ww_by_plan: dict[int, list] = {}
    if all_outs:
        for ww in (
            db.query(OutsourceOrder)
            .filter(OutsourceOrder.source_plan_id.in_(list(all_outs)), OutsourceOrder.status != "void")
            .all()
        ):
            ww_by_plan.setdefault(int(ww.source_plan_id), []).append(ww)

    issues_by: dict[int, list] = {i: [] for i in ids}
    for iss in (
        db.query(SalesIssue).filter(SalesIssue.so_id.in_(ids), SalesIssue.status != "void").all()
    ):
        issues_by.setdefault(int(iss.so_id), []).append(iss)
    deli_by: dict[int, list] = {i: [] for i in ids}
    for d in (
        db.query(DeliveryNote).filter(DeliveryNote.so_id.in_(ids), DeliveryNote.status != "void").all()
    ):
        deli_by.setdefault(int(d.so_id), []).append(d)

    out: dict[int, dict[str, Any]] = {}
    for sid in ids:
        so = so_by.get(sid)
        if not so:
            continue
        lines = lines_by.get(sid, [])
        qty = sum(float(ln.qty or 0) for ln in lines)
        shipped = sum(float(ln.shipped_qty or 0) for ln in lines)
        bom_bound = all(bool(ln.bom_model_id) for ln in lines) if lines else False
        plans = {
            "purchase": [pur_plans[i] for i in pur_plan_ids_by_so.get(sid, set()) if i in pur_plans],
            "production": [prod_plans[i] for i in prod_plan_ids_by_so.get(sid, set()) if i in prod_plans],
            "outsource": [outs_plans[i] for i in outs_plan_ids_by_so.get(sid, set()) if i in outs_plans],
        }
        po_rows = []
        for pid in pur_plan_ids_by_so.get(sid, set()):
            po_rows.extend(po_by_plan.get(pid, []))
        ww_rows = []
        for pid in outs_plan_ids_by_so.get(sid, set()):
            ww_rows.extend(ww_by_plan.get(pid, []))
        mo_rows = mos_by.get(sid, [])
        issues = issues_by.get(sid, [])
        deliveries = deli_by.get(sid, [])
        actions = _compute_next_actions(
            db,
            so=so,
            bom_bound=bom_bound,
            plans=plans,
            po_rows=po_rows,
            mo_rows=mo_rows,
            ww_rows=ww_rows,
            issues=issues,
            deliveries=deliveries,
            ar_docs=[],
            shipped=shipped,
            qty=qty,
            lite=True,
        )
        pmc_hint = "；".join(a["label"] for a in actions) if actions else "流程已完成或待人工处理"
        out[sid] = {
            "so_id": so.id,
            "so_no": so.so_no,
            "customer_name": so.customer_name or "",
            "status": so.status,
            "status_name": SO_STATUS_LABELS.get(so.status or "", getattr(so, "status_name", "") or so.status or ""),
            "qty": qty,
            "shipped_qty": shipped,
            "next_actions": actions,
            "next_step_label": actions[0]["label"] if actions else "暂无下一步",
            "pmc_hint": pmc_hint,
            "has_synced_mo": bool(mo_rows),
            "lines": lines,
        }
    return out


def push_flow_step(
    db: Session,
    so_id: int,
    step: str,
    *,
    user: str,
    plan_id: Optional[int] = None,
    issue_id: Optional[int] = None,
    delivery_id: Optional[int] = None,
    supplier_name: str = "",
    process_steps: Optional[dict] = None,
) -> dict:
    step = (step or "").strip()
    so, _lines = get_sales_order(db, so_id)
    result: dict[str, Any] = {"step": step, "ok": True}

    if step == "submit_finance":
        from sales_service import submit_so_for_finance

        submit_so_for_finance(db, so_id, user=user)
        result["message"] = "已提交财务审核"

    elif step == "finance_approve":
        from sales_service import finance_approve_so

        finance_approve_so(db, so_id, user=user)
        result["message"] = "财务已审核通过，请工程核对订单"

    elif step == "confirm_so":
        if (so.status or "").strip() != "pending_eng":
            raise ValueError("请先由财务审核通过后再工程核对")
        set_sales_order_status(db, so_id, "confirmed", user=user)
        result["message"] = "销售订单已确认"

    elif step == "confirm_eng_process":
        was_confirmed = bool(getattr(so, "eng_process_confirmed", False))
        confirm_so_eng_process(db, so_id, process_steps or {}, user=user)
        if was_confirmed:
            result["message"] = "生产工艺已更改，现场过站按各料号工序卡控"
        else:
            result["message"] = "工程已完成各料号生产工艺核对，可 PMC 跑 MRP"

    elif step == "mrp":
        raise ValueError("主链不走 MRP。请按：齐套锁帐 → PMC 排产计划 → 下达加工单 → 领料过站")

    elif step == "mo_from_so":
        from planning_service import create_production_from_so, set_production_plan_status
        from production_service import create_mo_from_plan

        if so.status in ("draft", "pending_finance", "pending_eng"):
            raise ValueError("请先完成财务审核与工程核对（BOM/生产工艺）")
        exist = (
            db.query(ProductionOrder)
            .filter(ProductionOrder.source_so_id == so_id, ProductionOrder.status != "void")
            .count()
        )
        if exist:
            raise ValueError("本单已有加工单，无需再下推")
        plans = _plans_for_so(db, so_id)
        pid = 0
        for p in plans["production"]:
            if p.status in ("confirmed", "released"):
                pid = int(p.id)
                break
        if not pid:
            for p in plans["production"]:
                if p.status == "draft":
                    set_production_plan_status(db, p.id, "confirmed")
                    pid = int(p.id)
                    break
        if not pid:
            plan = create_production_from_so(db, so_id=so_id, user=user)
            set_production_plan_status(db, plan.id, "confirmed")
            pid = int(plan.id)
        mos = create_mo_from_plan(db, pid, user=user)
        if not mos:
            raise ValueError("未能下推加工单（计划行可能已齐量）")
        result["message"] = f"已下推加工单 {len(mos)} 张：" + "、".join(m.mo_no for m in mos)
        result["docs"] = [{"kind": "production_order", "id": m.id, "no": m.mo_no} for m in mos]
        result["doc"] = {"kind": "production_order", "id": mos[0].id, "no": mos[0].mo_no}

    elif step == "confirm_plans":
        plans = _plans_for_so(db, so_id)
        n = 0
        for p in plans["purchase"]:
            if p.status == "draft":
                set_purchase_plan_status(db, p.id, "confirmed")
                n += 1
        for p in plans["production"]:
            if p.status == "draft":
                set_production_plan_status(db, p.id, "confirmed")
                n += 1
        for p in plans["outsource"]:
            if p.status == "draft":
                set_outsource_plan_status(db, p.id, "confirmed")
                n += 1
        if n == 0:
            raise ValueError("没有可确认的草案计划")
        result["message"] = f"已确认 {n} 张计划"

    elif step == "push_purchase":
        mat_src = (getattr(so, "material_source", None) or "").strip()
        if mat_src in ("客供", "customer", "customer_supply"):
            raise ValueError("客供料不下推采购单")
        plans = _plans_for_so(db, so_id)
        pid = plan_id or (plans["purchase"][0].id if plans["purchase"] else 0)
        if not pid:
            raise ValueError("无采购计划可下推")
        po = create_po_from_plan(db, pid, supplier_name=supplier_name or "流程链供应商", user=user)
        result["message"] = f"已下推采购单 {po.po_no}"
        result["doc"] = {"kind": "purchase_order", "id": po.id, "no": po.po_no}

    elif step == "push_production":
        plans = _plans_for_so(db, so_id)
        pid = plan_id or (plans["production"][0].id if plans["production"] else 0)
        if not pid:
            raise ValueError("无排产计划可下推")
        mos = create_mo_from_plan(db, pid, user=user)
        n_issue = sum(len(getattr(m, "_synced_issue_docs", None) or []) for m in mos)
        extra = f"，已同步发料计划 {n_issue} 张" if n_issue else ""
        result["message"] = f"已下推生产单 {len(mos)} 张{extra}"
        result["docs"] = [{"kind": "production_order", "id": m.id, "no": m.mo_no} for m in mos]
        if mos:
            result["doc"] = {"kind": "production_order", "id": mos[0].id, "no": mos[0].mo_no}

    elif step == "push_outsource":
        plans = _plans_for_so(db, so_id)
        pid = plan_id or (plans["outsource"][0].id if plans["outsource"] else 0)
        if not pid:
            raise ValueError("无委外计划可下推")
        ww = create_ww_from_plan(db, pid, supplier_name=supplier_name or "流程链委外厂", user=user)
        result["message"] = f"已下推委外单 {ww.ww_no}"
        result["doc"] = {"kind": "outsource_order", "id": ww.id, "no": ww.ww_no}

    elif step == "push_execute":
        msgs: list[str] = []
        docs: list[dict[str, Any]] = []
        plans = _plans_for_so(db, so_id)
        mat_src = (getattr(so, "material_source", None) or "").strip()
        so_is_cs = mat_src in ("客供", "customer", "customer_supply")
        if plans["purchase"] and not so_is_cs:
            po_exist = (
                db.query(PurchaseOrder)
                .filter(
                    PurchaseOrder.source_plan_id.in_([p.id for p in plans["purchase"]]),
                    PurchaseOrder.status != "void",
                )
                .count()
            )
            if not po_exist:
                po = create_po_from_plan(
                    db, plans["purchase"][0].id, supplier_name=supplier_name or "流程链供应商", user=user
                )
                msgs.append(po.po_no)
                docs.append({"kind": "purchase_order", "id": po.id, "no": po.po_no})
        mo_exist = (
            db.query(ProductionOrder)
            .filter(ProductionOrder.source_so_id == so_id, ProductionOrder.status != "void")
            .count()
        )
        mos_new: list[Any] = []
        if plans["production"] and not mo_exist:
            mos_new = create_mo_from_plan(db, plans["production"][0].id, user=user)
            msgs.extend(m.mo_no for m in mos_new)
            docs.extend({"kind": "production_order", "id": m.id, "no": m.mo_no} for m in mos_new)
        if plans["outsource"]:
            ww_exist = (
                db.query(OutsourceOrder)
                .filter(
                    OutsourceOrder.source_plan_id.in_([p.id for p in plans["outsource"]]),
                    OutsourceOrder.status != "void",
                )
                .count()
            )
            if not ww_exist:
                ww = create_ww_from_plan(
                    db, plans["outsource"][0].id, supplier_name=supplier_name or "流程链委外厂", user=user
                )
                msgs.append(ww.ww_no)
                docs.append({"kind": "outsource_order", "id": ww.id, "no": ww.ww_no})
        if not msgs:
            raise ValueError("三线已下推或无计划")
        result["message"] = "已下推：" + "、".join(msgs)
        if docs:
            result["docs"] = docs
            mo_doc = next((d for d in docs if d["kind"] == "production_order"), None)
            result["doc"] = mo_doc or docs[0]

    elif step == "issue_from_so":
        cur = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
        if cur and cur.status == "confirmed":
            try:
                set_sales_order_status(db, so_id, "planning", user=user)
            except ValueError:
                pass
            try:
                set_sales_order_status(db, so_id, "executing", user=user)
            except ValueError:
                try:
                    set_sales_order_status(db, so_id, "executing", user=user)
                except ValueError:
                    pass
        elif cur and cur.status == "planning":
            try:
                set_sales_order_status(db, so_id, "executing", user=user)
            except ValueError:
                pass
        issue = create_issue_from_so(db, so_id, user=user)
        result["message"] = f"已建销售出库 {issue.issue_no}"
        result["doc"] = {"kind": "sales_issue", "id": issue.id, "no": issue.issue_no}

    elif step == "post_issue":
        iid = issue_id
        if not iid:
            row = (
                db.query(SalesIssue)
                .filter(SalesIssue.so_id == so_id, SalesIssue.status == "draft")
                .order_by(SalesIssue.id.desc())
                .first()
            )
            iid = row.id if row else 0
        if not iid:
            raise ValueError("无待过账出库单")
        issue = post_issue(db, int(iid), user=user)
        result["message"] = f"出库已过账 {issue.issue_no}"
        result["doc"] = {"kind": "sales_issue", "id": issue.id, "no": issue.issue_no}

    elif step == "delivery_from_issue":
        iid = issue_id
        if not iid:
            row = (
                db.query(SalesIssue)
                .filter(SalesIssue.so_id == so_id, SalesIssue.status == "posted")
                .order_by(SalesIssue.id.desc())
                .first()
            )
            iid = row.id if row else 0
        if not iid:
            raise ValueError("无已过账出库单")
        deli = create_delivery_from_issue(db, int(iid), user=user, carrier="流程链")
        result["message"] = f"已生成发货单 {deli.delivery_no}"
        result["doc"] = {"kind": "delivery", "id": deli.id, "no": deli.delivery_no}

    elif step == "confirm_delivery":
        did = delivery_id
        if not did:
            row = (
                db.query(DeliveryNote)
                .filter(DeliveryNote.so_id == so_id, DeliveryNote.status != "confirmed")
                .order_by(DeliveryNote.id.desc())
                .first()
            )
            did = row.id if row else 0
        if not did:
            raise ValueError("无待确认发货单")
        deli = confirm_delivery(db, int(did), user=user)
        result["message"] = f"发货已确认 {deli.delivery_no}"
        result["doc"] = {"kind": "delivery", "id": deli.id, "no": deli.delivery_no}

    else:
        raise ValueError(f"未知下推步骤：{step}")

    db.flush()
    result["chain"] = get_flow_chain(db, so_id, mutate=True)
    return result
