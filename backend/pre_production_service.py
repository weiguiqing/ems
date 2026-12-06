"""预生产计划：物料入库汇合通过后，由销售订单生成，确认后可下推正式排产计划"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from doc_number import next_doc_number
from material_inbound_service import list_material_inbounds
from models import ErpSalesOrder, ErpSalesOrderLine, PreProductionPlan, PreProductionPlanLine
from sales_service import get_sales_order


def _now() -> datetime:
    return datetime.utcnow()


def _touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


STATUS_LABEL = {
    "draft": "草稿",
    "confirmed": "已确认",
    "released": "已下推",
    "void": "作废",
}


def plan_to_dict(row: PreProductionPlan, lines: list[PreProductionPlanLine] | None = None) -> dict:
    d = {
        "id": row.id,
        "plan_no": row.plan_no,
        "so_id": row.so_id,
        "so_no": row.so_no or "",
        "customer_name": row.customer_name or "",
        "status": row.status,
        "status_label": STATUS_LABEL.get(row.status, row.status),
        "inbound_hub_status": row.inbound_hub_status or "",
        "inbound_hub_label": row.inbound_hub_label or "",
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
    if lines is not None:
        d["lines"] = [
            {
                "id": ln.id,
                "so_line_id": ln.so_line_id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": float(ln.qty or 0),
                "unit": ln.unit or "PCS",
                "due_date": ln.due_date or "",
                "bom_model_id": ln.bom_model_id,
                "remark": ln.remark or "",
            }
            for ln in lines
        ]
        d["line_count"] = len(lines)
        d["total_qty"] = round(sum(float(ln.qty or 0) for ln in lines), 4)
    return d


def get_plan(db: Session, pid: int) -> tuple[PreProductionPlan, list[PreProductionPlanLine]]:
    row = db.query(PreProductionPlan).filter(PreProductionPlan.id == pid).first()
    if not row:
        raise ValueError("预生产计划不存在")
    lines = (
        db.query(PreProductionPlanLine)
        .filter(PreProductionPlanLine.plan_id == pid)
        .order_by(PreProductionPlanLine.sort_order, PreProductionPlanLine.id)
        .all()
    )
    return row, lines


def list_plans(
    db: Session,
    *,
    q: str = "",
    so_no: str = "",
    status: str = "",
    limit: int = 100,
) -> list[PreProductionPlan]:
    query = db.query(PreProductionPlan)
    if so_no.strip():
        query = query.filter(PreProductionPlan.so_no == so_no.strip())
    if status.strip():
        query = query.filter(PreProductionPlan.status == status.strip())
    qq = (q or "").strip()
    if qq:
        like = f"%{qq}%"
        query = query.filter(
            or_(
                PreProductionPlan.plan_no.ilike(like),
                PreProductionPlan.so_no.ilike(like),
                PreProductionPlan.customer_name.ilike(like),
            )
        )
    return query.order_by(PreProductionPlan.id.desc()).limit(limit).all()


def check_so_readiness(db: Session, so_no: str) -> dict:
    """检查销售订单是否具备生成预生产计划的条件（物料入库汇合）"""
    so_key = (so_no or "").strip()
    if not so_key:
        raise ValueError("销售单号不能为空")
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so_key).first()
    if not so:
        raise ValueError(f"销售订单不存在: {so_key}")
    if so.status in ("void", "draft"):
        raise ValueError(f"销售订单状态不可用: {so.status}")

    hub_so = list_material_inbounds(db, so_no=so_key)
    mat_src = (getattr(so, "material_source", None) or "").strip()
    # 客供单只认本单汇合；采购/部分采购在订单维度未绑 SO 时可回退全量汇合
    if hub_so.get("hub_status") == "ready" or mat_src in ("客供", "customer", "customer_supply"):
        hub = hub_so
    else:
        hub_all = list_material_inbounds(db)
        hub = hub_all if hub_all.get("hub_status") == "ready" else hub_so
    hub_ready = hub.get("hub_status") == "ready"
    # 对齐 456 旧路径：汇合未完成也可生成预生产（汇合为建议项，非硬挡）
    ready = True
    if hub_ready:
        msg = "物料入库已汇合，可生成预生产计划"
    else:
        msg = "可生成预生产计划（入库汇合尚未完成，建议稍后补核对）"
    return {
        "so_id": so.id,
        "so_no": so.so_no,
        "so_status": so.status,
        "customer_name": so.customer_name or "",
        "ready": ready,
        "inbound_hub_ready": hub_ready,
        "inbound_hub_status": hub.get("hub_status"),
        "inbound_hub_label": hub.get("hub_status_label"),
        "hub_summary": hub.get("summary"),
        "message": msg,
    }


def create_from_so(db: Session, *, so_id: Optional[int] = None, so_no: str = "", user: str = "", remark: str = "") -> PreProductionPlan:
    so: ErpSalesOrder
    lines: list[ErpSalesOrderLine]
    if so_id:
        so, lines = get_sales_order(db, int(so_id))
    elif (so_no or "").strip():
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so_no.strip()).first()
        if not so:
            raise ValueError(f"销售订单不存在: {so_no}")
        so, lines = get_sales_order(db, so.id)
    else:
        raise ValueError("请指定销售订单（so_id 或 so_no），不能空单生成预生产计划")

    readiness = check_so_readiness(db, so.so_no)
    # ready 恒为 True（汇合非硬挡）；仍记录汇合状态供计划页展示

    existing = (
        db.query(PreProductionPlan)
        .filter(
            PreProductionPlan.so_id == so.id,
            PreProductionPlan.status.in_(("draft", "confirmed", "released")),
        )
        .first()
    )
    if existing:
        raise ValueError(f"该销售订单已有预生产计划 {existing.plan_no}（{existing.status}）")

    if not lines:
        raise ValueError("销售订单无明细行，无法生成预生产计划")

    row = PreProductionPlan(
        plan_no=next_doc_number(db, "pre_production_plan"),
        so_id=so.id,
        so_no=so.so_no,
        customer_name=so.customer_name or "",
        status="draft",
        inbound_hub_status=readiness["inbound_hub_status"] or "",
        inbound_hub_label=readiness["inbound_hub_label"] or "",
        remark=(remark or "").strip() or f"由 {so.so_no} 生成",
        created_by=user or "",
    )
    db.add(row)
    db.flush()

    for i, ln in enumerate(lines):
        qty = float(ln.qty or 0)
        if qty <= 0:
            continue
        db.add(
            PreProductionPlanLine(
                plan_id=row.id,
                sort_order=i,
                so_line_id=ln.id,
                material_code=(ln.material_code or "").strip(),
                material_name=(ln.material_name or "").strip() or (ln.material_code or ""),
                qty=qty,
                unit=(ln.unit or "PCS").strip() or "PCS",
                due_date=(ln.due_date or "").strip(),
                bom_model_id=ln.bom_model_id,
                remark=(ln.remark or "").strip(),
            )
        )
    db.flush()

    # 销售订单进入 planning（若仍为 confirmed）
    if so.status == "confirmed":
        so.status = "planning"
        _touch(so)
        db.flush()

    return row


def set_plan_status(db: Session, pid: int, status: str) -> PreProductionPlan:
    row, _ = get_plan(db, pid)
    target = (status or "").strip()
    allowed = {
        "draft": frozenset({"confirmed", "void"}),
        "confirmed": frozenset({"released", "void"}),
        "released": frozenset(),
        "void": frozenset(),
    }
    if target not in allowed.get(row.status, frozenset()):
        raise ValueError(f"预生产计划状态不可从 {row.status} → {target}")
    row.status = target
    _touch(row)
    db.flush()
    return row
