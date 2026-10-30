"""品质智能体：汇总待检/待判定（不自动写合格或不合格）。"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Optional
from urllib.parse import quote

from sqlalchemy.orm import Session

from models import (
    ErpSalesOrder,
    OutsourceInspect,
    OutsourceOrder,
    OutsourcePlanLine,
    ProductionOrder,
    ProductionQa,
    PurchaseInspect,
    PurchaseOrder,
    PurchasePlanLine,
)


def _overdue(created_at: Optional[datetime], hours: int = 48) -> bool:
    if not created_at:
        return False
    return datetime.utcnow() - created_at > timedelta(hours=hours)


def _so_no(db: Session, so_id: Optional[int]) -> str:
    if not so_id:
        return ""
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    return (so.so_no if so else "") or ""


def _so_from_plan(db: Session, plan_id: Optional[int]) -> tuple[Optional[int], str]:
    if not plan_id:
        return None, ""
    ln = (
        db.query(PurchasePlanLine)
        .filter(PurchasePlanLine.plan_id == plan_id, PurchasePlanLine.source_so_id.isnot(None))
        .order_by(PurchasePlanLine.sort_order, PurchasePlanLine.id)
        .first()
    )
    if not ln:
        ln = (
            db.query(PurchasePlanLine)
            .filter(PurchasePlanLine.plan_id == plan_id)
            .order_by(PurchasePlanLine.sort_order, PurchasePlanLine.id)
            .first()
        )
    if not ln:
        return None, ""
    return (int(ln.source_so_id) if ln.source_so_id else None), (ln.source_no or "")


def _so_from_ww(db: Session, ww: Optional[OutsourceOrder]) -> tuple[Optional[int], str]:
    if not ww or not ww.source_plan_id:
        return None, ""
    ln = (
        db.query(OutsourcePlanLine)
        .filter(OutsourcePlanLine.plan_id == ww.source_plan_id, OutsourcePlanLine.source_so_id.isnot(None))
        .order_by(OutsourcePlanLine.sort_order, OutsourcePlanLine.id)
        .first()
    )
    if not ln:
        ln = (
            db.query(OutsourcePlanLine)
            .filter(OutsourcePlanLine.plan_id == ww.source_plan_id)
            .order_by(OutsourcePlanLine.sort_order, OutsourcePlanLine.id)
            .first()
        )
    if not ln:
        return None, ""
    return (int(ln.source_so_id) if ln.source_so_id else None), (ln.source_no or "")


def _nav(path: str, *, doc_id: Optional[int] = None, so_id: Optional[int] = None, q: str = "") -> str:
    parts: list[str] = []
    if doc_id:
        parts.append(f"id={int(doc_id)}")
    if so_id:
        parts.append(f"so_id={int(so_id)}")
    qq = (q or "").strip()
    if qq:
        parts.append(f"q={quote(qq)}")
    return f"{path}?{'&'.join(parts)}" if parts else path


def list_quality_board(db: Session, *, q: str = "", limit: int = 40) -> dict[str, Any]:
    qq = (q or "").strip().lower()
    items: list[dict[str, Any]] = []
    counts = {"purchase": 0, "production": 0, "outsource": 0, "overdue": 0}

    def push(row: dict[str, Any]) -> None:
        blob = f"{row.get('doc_no','')} {row.get('ref_no','')} {row.get('so_no','')}".lower()
        if qq and qq not in blob:
            return
        if row.get("overdue"):
            counts["overdue"] += 1
        counts[row["lane"]] += 1
        items.append(row)

    for row in (
        db.query(PurchaseInspect)
        .filter(PurchaseInspect.result == "pending", PurchaseInspect.status != "void")
        .order_by(PurchaseInspect.id.desc())
        .limit(150)
        .all()
    ):
        po = db.query(PurchaseOrder).filter(PurchaseOrder.id == row.po_id).first()
        so_id, so_no = _so_from_plan(db, po.source_plan_id if po else None)
        late = _overdue(row.created_at)
        ref = row.po_no or (po.po_no if po else "")
        push(
            {
                "lane": "purchase",
                "lane_label": "采购来料",
                "doc_id": row.id,
                "doc_no": row.inspect_no,
                "ref_no": ref,
                "so_id": so_id,
                "so_no": so_no,
                "status": row.status,
                "result": row.result,
                "overdue": late,
                "level": "critical" if late else "warning",
                "agent_message": "采购来料待判定" + ("，已超过 48 小时" if late else "") + "。品质人员填写结论，智能体不自动放行。",
                "primary_action": {
                    "code": "open_judge",
                    "label": "去判定",
                    "executable": False,
                    "navigate": _nav(
                        "/purchase/inspect",
                        doc_id=row.id,
                        so_id=so_id,
                        q=row.inspect_no or ref or so_no,
                    ),
                },
            }
        )

    open_qa_mo = set()
    for row in (
        db.query(ProductionQa)
        .filter(ProductionQa.status != "void", ProductionQa.result == "pending")
        .order_by(ProductionQa.id.desc())
        .limit(150)
        .all()
    ):
        open_qa_mo.add(row.mo_id)
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == row.mo_id).first()
        late = _overdue(row.created_at)
        so_id = mo.source_so_id if mo else None
        so_no = _so_no(db, so_id)
        push(
            {
                "lane": "production",
                "lane_label": "生产检验",
                "doc_id": row.id,
                "doc_no": row.qa_no,
                "ref_no": row.mo_no,
                "so_id": so_id,
                "so_no": so_no,
                "status": row.status,
                "result": row.result,
                "overdue": late,
                "level": "critical" if late else "warning",
                "agent_message": "生产待判定" + ("，已超过 48 小时" if late else "") + "。不自动写合格/不合格。",
                "primary_action": {
                    "code": "open_judge",
                    "label": "去判定",
                    "executable": False,
                    "navigate": _nav(
                        "/production/qa",
                        doc_id=row.id,
                        so_id=so_id,
                        q=row.qa_no or row.mo_no or so_no,
                    ),
                },
            }
        )

    for mo in (
        db.query(ProductionOrder)
        .filter(ProductionOrder.status == "qa")
        .order_by(ProductionOrder.id.desc())
        .limit(80)
        .all()
    ):
        if mo.id in open_qa_mo:
            continue
        late = _overdue(mo.updated_at)
        so_no = _so_no(db, mo.source_so_id)
        push(
            {
                "lane": "production",
                "lane_label": "生产检验",
                "doc_id": mo.id,
                "doc_no": "",
                "ref_no": mo.mo_no,
                "so_id": mo.source_so_id,
                "so_no": so_no,
                "status": mo.status,
                "result": "missing",
                "overdue": late,
                "level": "warning",
                "agent_message": "加工单已到检验，尚未建送检单。请品质在检验页建单并判定。",
                "primary_action": {
                    "code": "open_create",
                    "label": "去送检",
                    "executable": False,
                    "navigate": _nav(
                        "/production/qa",
                        doc_id=mo.id,
                        so_id=mo.source_so_id,
                        q=mo.mo_no or so_no,
                    ),
                },
            }
        )

    for row in (
        db.query(OutsourceInspect)
        .filter(OutsourceInspect.result == "pending", OutsourceInspect.status != "void")
        .order_by(OutsourceInspect.id.desc())
        .limit(150)
        .all()
    ):
        late = _overdue(row.created_at)
        ww = db.query(OutsourceOrder).filter(OutsourceOrder.id == row.ww_id).first()
        so_id, so_no_from_plan = _so_from_ww(db, ww)
        so_no = so_no_from_plan or _so_no(db, so_id)
        push(
            {
                "lane": "outsource",
                "lane_label": "委外来料",
                "doc_id": row.id,
                "doc_no": row.inspect_no,
                "ref_no": row.ww_no,
                "so_id": so_id,
                "so_no": so_no,
                "status": row.status,
                "result": row.result,
                "overdue": late,
                "level": "critical" if late else "warning",
                "agent_message": "委外来料待判定" + ("，已超过 48 小时" if late else "") + "。不自动放行。",
                "primary_action": {
                    "code": "open_judge",
                    "label": "去判定",
                    "executable": False,
                    "navigate": _nav(
                        "/outsource/inspect",
                        doc_id=row.id,
                        so_id=so_id,
                        q=row.inspect_no or row.ww_no or so_no,
                    ),
                },
            }
        )

    items = items[:limit]
    return {
        "agent": "品质智能体",
        "mode": "quality_m4",
        "description": "汇总采购、生产、委外待检；判定必须品质人员填写，智能体不自动放行",
        "items": items,
        "total": len(items),
        "counts": counts,
        "policy": "C_prompt_only",
    }
