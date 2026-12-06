"""生产派工：生产计划确认后，指定线体/班组/数量，确认后下推生产单"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from doc_number import next_doc_number
from mrs_master_service import default_work_line
from models import (
    ProdMaterialDoc,
    ProductionDispatch,
    ProductionDispatchLine,
    ProductionPlan,
    ProductionPlanLine,
)
from production_service import _release_and_sync_issue_plan, create_mo, set_mo_status, void_material_doc

STATUS_LABEL = {
    "draft": "草稿",
    "confirmed": "已派工",
    "void": "作废",
}


def _now() -> datetime:
    return datetime.utcnow()


def _touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


def dispatch_to_dict(row: ProductionDispatch, lines: list[ProductionDispatchLine] | None = None) -> dict:
    d = {
        "id": row.id,
        "dispatch_no": row.dispatch_no,
        "plan_id": row.plan_id,
        "plan_no": row.plan_no or "",
        "so_id": row.so_id,
        "so_no": row.so_no or "",
        "status": row.status,
        "status_label": STATUS_LABEL.get(row.status, row.status),
        "work_line": row.work_line or "",
        "work_team": row.work_team or "",
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
    if lines is not None:
        d["lines"] = [
            {
                "id": ln.id,
                "plan_line_id": ln.plan_line_id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": float(ln.qty or 0),
                "unit": ln.unit or "PCS",
                "due_date": ln.due_date or "",
                "bom_model_id": ln.bom_model_id,
                "work_line": ln.work_line or "",
                "work_team": ln.work_team or "",
                "mo_id": ln.mo_id,
                "mo_no": ln.mo_no or "",
                "remark": ln.remark or "",
            }
            for ln in lines
        ]
        d["line_count"] = len(lines)
        d["total_qty"] = round(sum(float(ln.qty or 0) for ln in lines), 4)
        d["mo_count"] = sum(1 for ln in lines if ln.mo_id)
    return d


def get_dispatch(db: Session, did: int) -> tuple[ProductionDispatch, list[ProductionDispatchLine]]:
    row = db.query(ProductionDispatch).filter(ProductionDispatch.id == did).first()
    if not row:
        raise ValueError("生产派工单不存在")
    lines = (
        db.query(ProductionDispatchLine)
        .filter(ProductionDispatchLine.dispatch_id == did)
        .order_by(ProductionDispatchLine.sort_order, ProductionDispatchLine.id)
        .all()
    )
    return row, lines


def list_dispatches(
    db: Session,
    *,
    q: str = "",
    so_no: str = "",
    plan_no: str = "",
    status: str = "",
    limit: int = 100,
) -> list[ProductionDispatch]:
    query = db.query(ProductionDispatch)
    if so_no.strip():
        query = query.filter(ProductionDispatch.so_no == so_no.strip())
    if plan_no.strip():
        query = query.filter(ProductionDispatch.plan_no == plan_no.strip())
    if status.strip():
        query = query.filter(ProductionDispatch.status == status.strip())
    qq = (q or "").strip()
    if qq:
        like = f"%{qq}%"
        query = query.filter(
            or_(
                ProductionDispatch.dispatch_no.ilike(like),
                ProductionDispatch.plan_no.ilike(like),
                ProductionDispatch.so_no.ilike(like),
                ProductionDispatch.work_line.ilike(like),
                ProductionDispatch.work_team.ilike(like),
            )
        )
    return query.order_by(ProductionDispatch.id.desc()).limit(limit).all()


def create_dispatch_from_plan(
    db: Session,
    plan_id: int,
    *,
    work_line: str = "",
    work_team: str = "甲班",
    user: str = "",
    remark: str = "",
) -> ProductionDispatch:
    plan = db.query(ProductionPlan).filter(ProductionPlan.id == plan_id).first()
    if not plan:
        raise ValueError("生产计划不存在")
    if plan.status not in ("confirmed", "released"):
        raise ValueError(f"生产计划须为已确认/已下达，当前: {plan.status}")

    existing = (
        db.query(ProductionDispatch)
        .filter(
            ProductionDispatch.plan_id == plan.id,
            ProductionDispatch.status.in_(("draft", "confirmed")),
        )
        .first()
    )
    if existing:
        raise ValueError(f"该生产计划已有派工单 {existing.dispatch_no}（{existing.status}）")

    lines = (
        db.query(ProductionPlanLine)
        .filter(ProductionPlanLine.plan_id == plan.id)
        .order_by(ProductionPlanLine.sort_order, ProductionPlanLine.id)
        .all()
    )
    if not lines:
        raise ValueError("生产计划无明细")

    so_nos = sorted({(ln.source_no or "") for ln in lines if ln.source_no})
    so_ids = [ln.source_so_id for ln in lines if ln.source_so_id]
    so_id = so_ids[0] if so_ids else None
    so_no = so_nos[0] if so_nos else ""

    wl = (work_line or "").strip() or default_work_line()
    wt = (work_team or "").strip() or "甲班"

    row = ProductionDispatch(
        dispatch_no=next_doc_number(db, "production_dispatch"),
        plan_id=plan.id,
        plan_no=plan.plan_no,
        so_id=so_id,
        so_no=so_no,
        status="draft",
        work_line=wl,
        work_team=wt,
        remark=(remark or "").strip() or f"由生产计划 {plan.plan_no} 派工",
        created_by=user or "",
    )
    db.add(row)
    db.flush()

    for i, ln in enumerate(lines):
        qty = float(ln.qty or 0)
        if qty <= 0:
            continue
        db.add(
            ProductionDispatchLine(
                dispatch_id=row.id,
                sort_order=i,
                plan_line_id=ln.id,
                material_code=ln.material_code or "",
                material_name=ln.material_name or "",
                qty=qty,
                unit=(ln.unit or "PCS").strip() or "PCS",
                due_date=ln.due_date or "",
                bom_model_id=ln.bom_model_id,
                work_line=wl,
                work_team=wt,
                remark="",
            )
        )
    db.flush()
    return row


def confirm_dispatch(db: Session, did: int, *, user: str = "") -> ProductionDispatch:
    """确认派工：为每行生成生产单，生产计划标记 released"""
    row, lines = get_dispatch(db, did)
    if row.status != "draft":
        raise ValueError(f"仅草稿派工单可确认，当前: {row.status}")
    if not lines:
        raise ValueError("派工单无明细")

    for ln in lines:
        qty = float(ln.qty or 0)
        if qty <= 0:
            raise ValueError(f"派工数量无效: {ln.material_code}")
        wl = ln.work_line or row.work_line or ""
        wt = ln.work_team or row.work_team or ""
        mo = create_mo(
            db,
            {
                "source_plan_id": row.plan_id,
                "source_plan_no": row.plan_no,
                "source_plan_line_id": ln.plan_line_id,
                "source_so_id": row.so_id,
                "source_so_no": row.so_no,
                "bom_model_id": ln.bom_model_id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": qty,
                "unit": ln.unit,
                "due_date": ln.due_date,
                "work_line": wl,
                "work_team": wt,
                "remark": f"派工 {row.dispatch_no} 线体={wl} 班组={wt}",
            },
            user=user,
        )
        # 下达生产单，并同步发料计划草稿（与计划下推加工单一致）
        mo.status = "released"
        _touch(mo)
        _release_and_sync_issue_plan(db, mo, user=user)
        ln.mo_id = mo.id
        ln.mo_no = mo.mo_no

    row.status = "confirmed"
    _touch(row)

    if row.plan_id:
        plan = db.query(ProductionPlan).filter(ProductionPlan.id == row.plan_id).first()
        if plan and plan.status == "confirmed":
            plan.status = "released"
            _touch(plan)

    db.flush()
    return row


def reverse_dispatch(db: Session, did: int, *, user: str = "") -> ProductionDispatch:
    """反审派工：作废关联加工单（及未入线边的发料草稿），派工回草稿。已领料/QA/入库会拦截。"""
    row, lines = get_dispatch(db, did)
    if row.status != "confirmed":
        raise ValueError(f"仅已派工可反审，当前: {row.status}")
    for ln in lines:
        mid = int(ln.mo_id or 0)
        if mid <= 0:
            continue
        open_docs = (
            db.query(ProdMaterialDoc)
            .filter(
                ProdMaterialDoc.mo_id == mid,
                ProdMaterialDoc.status.in_(("draft", "audited", "received")),
            )
            .all()
        )
        for doc in open_docs:
            try:
                void_material_doc(db, doc.id, user=user)
            except ValueError as e:
                raise ValueError(f"加工单 {ln.mo_no or mid}：{e}") from e
        try:
            set_mo_status(db, mid, "void", user=user)
        except ValueError as e:
            raise ValueError(f"加工单 {ln.mo_no or mid} 无法作废：{e}") from e
        ln.mo_id = None
        ln.mo_no = ""
    row.status = "draft"
    _touch(row)
    db.flush()
    return row
