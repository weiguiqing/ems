"""采购智能体：跟催下推/确认/到货（不改价、不关单、不自动过账）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from urllib.parse import quote

from sqlalchemy.orm import Session

from models import (
    PurchaseInspect,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchasePlan,
    PurchasePlanLine,
    PurchaseReceipt,
)


def _today() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d")


def _so_blob(db: Session, plan_id: Optional[int]) -> tuple[str, str, Optional[int]]:
    """返回 (blob, so_no, so_id)。"""
    if not plan_id:
        return "", "", None
    lines = (
        db.query(PurchasePlanLine)
        .filter(PurchasePlanLine.plan_id == plan_id)
        .order_by(PurchasePlanLine.sort_order, PurchasePlanLine.id)
        .all()
    )
    nos: list[str] = []
    so_id: Optional[int] = None
    for ln in lines:
        no = (ln.source_no or "").strip()
        if no and no not in nos:
            nos.append(no)
        if so_id is None and ln.source_so_id:
            so_id = int(ln.source_so_id)
    so_no = (lines[0].source_no if lines else "") or ""
    return "、".join(nos[:3]), so_no, so_id


def _nav(
    path: str,
    *,
    doc_id: Optional[int] = None,
    so_id: Optional[int] = None,
    q: str = "",
    plan_id: Optional[int] = None,
    create: bool = False,
) -> str:
    parts: list[str] = []
    if plan_id:
        parts.append(f"plan_id={int(plan_id)}")
    if create:
        parts.append("create=1")
    if doc_id:
        parts.append(f"id={int(doc_id)}")
    if so_id:
        parts.append(f"so_id={int(so_id)}")
    qq = (q or "").strip()
    if qq:
        parts.append(f"q={quote(qq)}")
    return f"{path}?{'&'.join(parts)}" if parts else path


def list_purchase_board(db: Session, *, q: str = "", limit: int = 40) -> dict[str, Any]:
    qq = (q or "").strip().lower()
    today = _today()
    items: list[dict[str, Any]] = []
    counts = {"urge_push": 0, "urge_confirm": 0, "urge_arrival": 0, "urge_inspect": 0, "urge_post": 0}

    existing_plan_ids = {
        row[0]
        for row in db.query(PurchaseOrder.source_plan_id)
        .filter(PurchaseOrder.source_plan_id.isnot(None), PurchaseOrder.status != "void")
        .all()
        if row[0]
    }
    plans = (
        db.query(PurchasePlan)
        .filter(PurchasePlan.status.in_(("confirmed", "released")))
        .order_by(PurchasePlan.id.desc())
        .limit(200)
        .all()
    )
    for plan in plans:
        if plan.id in existing_plan_ids:
            continue
        so_blob, so_no, so_id = _so_blob(db, plan.id)
        blob = f"{plan.plan_no} {so_blob}".lower()
        if qq and qq not in blob:
            continue
        items.append(
            {
                "kind": "plan",
                "plan_id": plan.id,
                "plan_no": plan.plan_no,
                "po_id": None,
                "po_no": "",
                "supplier_name": "",
                "so_id": so_id,
                "so_no": so_no,
                "status": plan.status,
                "due_date": "",
                "open_qty": 0,
                "level": "warning",
                "agent_message": "采购计划已确认，尚未下推采购单。计划下推仍由 PMC 执行，本岗只催办。",
                "primary_action": {
                    "code": "urge_push",
                    "label": "去下推采购单",
                    "executable": False,
                    "navigate": _nav(
                        "/purchase/orders",
                        plan_id=plan.id,
                        create=True,
                        so_id=so_id,
                        q=so_no or plan.plan_no,
                    ),
                },
            }
        )
        counts["urge_push"] += 1

    pos = (
        db.query(PurchaseOrder)
        .filter(PurchaseOrder.status.in_(("draft", "confirmed", "partial")))
        .order_by(PurchaseOrder.id.desc())
        .limit(200)
        .all()
    )
    po_ids = [p.id for p in pos]
    lines_by_po: dict[int, list[PurchaseOrderLine]] = {i: [] for i in po_ids}
    if po_ids:
        for ln in db.query(PurchaseOrderLine).filter(PurchaseOrderLine.po_id.in_(po_ids)).all():
            lines_by_po.setdefault(ln.po_id, []).append(ln)
    pending_inspect = {
        row.po_id
        for row in db.query(PurchaseInspect)
        .filter(PurchaseInspect.result == "pending", PurchaseInspect.status != "void")
        .all()
    }
    draft_receipt = {
        row.po_id
        for row in db.query(PurchaseReceipt).filter(PurchaseReceipt.status == "draft").all()
    }

    for po in pos:
        lines = lines_by_po.get(po.id) or []
        open_qty = sum(max(0.0, float(ln.qty or 0) - float(ln.received_qty or 0)) for ln in lines)
        dues = [ln.due_date for ln in lines if (ln.due_date or "").strip()]
        due = min(dues) if dues else ""
        overdue = bool(due and due < today and open_qty > 0)
        so_blob, so_no, so_id = _so_blob(db, po.source_plan_id)
        blob = f"{po.po_no} {po.supplier_name} {po.source_plan_no} {so_blob}".lower()
        if qq and qq not in blob:
            continue

        if po.status == "draft":
            code, label, bucket = "urge_confirm", "去确认采购单", "urge_confirm"
            message = "采购单仍是草稿，请采购确认（智能体不改价、不自动确认）"
            level = "warning"
            path = "/purchase/orders"
            doc_id = po.id
            qv = po.po_no or so_no
        elif open_qty > 0:
            code, label, bucket = "urge_arrival", "去采购单跟催", "urge_arrival"
            message = f"未到货 {open_qty:g}" + (f"，交期 {due} 已过" if overdue else (f"，交期 {due}" if due else ""))
            level = "critical" if overdue else "warning"
            path = "/purchase/orders"
            doc_id = po.id
            qv = po.po_no or so_no
        elif po.id in pending_inspect:
            code, label, bucket = "urge_inspect", "去送检", "urge_inspect"
            message = "已到货，待品质判定（不自动写合格/不合格）"
            level = "warning"
            path = "/purchase/inspect"
            insp = (
                db.query(PurchaseInspect)
                .filter(
                    PurchaseInspect.po_id == po.id,
                    PurchaseInspect.result == "pending",
                    PurchaseInspect.status != "void",
                )
                .order_by(PurchaseInspect.id.desc())
                .first()
            )
            doc_id = insp.id if insp else po.id
            qv = (insp.inspect_no if insp else "") or po.po_no or so_no
        elif po.id in draft_receipt:
            code, label, bucket = "urge_post", "去采购入库", "urge_post"
            message = "合格入库草稿待过账，交仓管确认（不自动入账）"
            level = "info"
            path = "/purchase/receipt"
            rcpt = (
                db.query(PurchaseReceipt)
                .filter(PurchaseReceipt.po_id == po.id, PurchaseReceipt.status == "draft")
                .order_by(PurchaseReceipt.id.desc())
                .first()
            )
            doc_id = rcpt.id if rcpt else po.id
            qv = (rcpt.receipt_no if rcpt else "") or po.po_no or so_no
        else:
            continue

        items.append(
            {
                "kind": "po",
                "plan_id": po.source_plan_id,
                "plan_no": po.source_plan_no or "",
                "po_id": po.id,
                "po_no": po.po_no,
                "supplier_name": po.supplier_name or "",
                "so_id": so_id,
                "so_no": so_no,
                "status": po.status,
                "due_date": due,
                "open_qty": open_qty,
                "level": level,
                "agent_message": message,
                "primary_action": {
                    "code": code,
                    "label": label,
                    "executable": False,
                    "navigate": _nav(path, doc_id=doc_id, so_id=so_id, q=qv),
                },
            }
        )
        counts[bucket] += 1

    items = items[:limit]
    return {
        "agent": "采购智能体",
        "mode": "purchase_m3",
        "description": "跟催采购下推、确认与到货；不改供应商价格、不关闭采购单、不自动入库",
        "items": items,
        "total": len(items),
        "counts": counts,
        "policy": "C_prompt_only",
    }
