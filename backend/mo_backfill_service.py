"""维修池临时补齐：订单已在产但缺加工单时，系统自动建单并回绑申补。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import (
    AoiBoardResult,
    BoardRepairTicket,
    BomModel,
    ErpSalesOrder,
    ErpSalesOrderLine,
    ProdMaterialDoc,
    ProductionOrder,
)


def _now() -> datetime:
    return datetime.utcnow()


def _norm(s: str | None) -> str:
    return (s or "").strip()


def find_existing_mo(
    db: Session, *, purchase_no: str, model_code: str = ""
) -> Optional[ProductionOrder]:
    from shop_supplement_service import _resolve_mo

    return _resolve_mo(db, purchase_no=purchase_no, model_code=model_code)


def _guess_model_code(db: Session, *, purchase_no: str, model_code: str = "") -> str:
    mc = _norm(model_code)
    if mc:
        return mc
    t = (
        db.query(BoardRepairTicket)
        .filter(BoardRepairTicket.purchase_no == purchase_no)
        .order_by(BoardRepairTicket.id.desc())
        .first()
    )
    if t and _norm(t.model_code):
        return _norm(t.model_code)
    aoi = (
        db.query(AoiBoardResult)
        .filter(AoiBoardResult.purchase_no == purchase_no)
        .order_by(AoiBoardResult.id.desc())
        .first()
    )
    if aoi and _norm(getattr(aoi, "model_code", None)):
        return _norm(getattr(aoi, "model_code", None))
    return ""


def _guess_qty(db: Session, *, purchase_no: str, so: ErpSalesOrder | None) -> float:
    if so:
        lines = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so.id).all()
        total = sum(float(ln.qty or 0) for ln in lines)
        if total > 0:
            return total
    ticket_bcs = {
        _norm(r.barcode)
        for r in db.query(BoardRepairTicket.barcode)
        .filter(BoardRepairTicket.purchase_no == purchase_no)
        .all()
        if _norm(r.barcode)
    }
    aoi_bcs = {
        _norm(r.barcode)
        for r in db.query(AoiBoardResult.barcode)
        .filter(AoiBoardResult.purchase_no == purchase_no)
        .limit(5000)
        .all()
        if _norm(r.barcode)
    }
    n = len(ticket_bcs | aoi_bcs)
    return float(max(n, 1))


def _guess_bom_id(db: Session, *, purchase_no: str, model_code: str) -> Optional[int]:
    mc = _norm(model_code)
    pn = _norm(purchase_no)
    if not mc:
        return None
    hit = (
        db.query(BomModel)
        .filter(BomModel.model_code == mc, BomModel.purchase_no == pn, BomModel.is_active.is_(True))
        .order_by(BomModel.id.desc())
        .first()
    )
    if hit:
        return int(hit.id)
    hit = (
        db.query(BomModel)
        .filter(BomModel.model_code == mc, BomModel.is_active.is_(True))
        .order_by(BomModel.id.desc())
        .first()
    )
    return int(hit.id) if hit else None


def ensure_mo_for_purchase(
    db: Session,
    *,
    purchase_no: str,
    model_code: str = "",
    barcode: str = "",
    user: str = "system-backfill",
) -> ProductionOrder:
    """有则返回；无则按维修池/订单信息自动补建并置为在制。"""
    pn = _norm(purchase_no)
    if not pn:
        raise ValueError("订单号为空，无法补建加工单")
    existing = find_existing_mo(db, purchase_no=pn, model_code=model_code)
    if existing:
        return existing

    from production_service import create_mo

    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == pn).first()
    mc = _guess_model_code(db, purchase_no=pn, model_code=model_code)
    material_name = ""
    so_id = None
    due = ""
    if so:
        so_id = int(so.id)
        lines = (
            db.query(ErpSalesOrderLine)
            .filter(ErpSalesOrderLine.so_id == so.id)
            .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
            .all()
        )
        if lines:
            # 优先匹配机型行
            pick = None
            if mc:
                for ln in lines:
                    if _norm(ln.material_code) == mc:
                        pick = ln
                        break
            pick = pick or lines[0]
            mc = _norm(pick.material_code) or mc
            material_name = _norm(pick.material_name)
            due = _norm(pick.due_date) or _norm(getattr(so, "delivery_date", None))
    if not mc:
        # 板码前缀兜底
        bc = _norm(barcode)
        if bc:
            mc = bc.split()[0].strip() or bc[:32]
    if not mc:
        mc = f"REPAIR-{pn}"[:64]
    if not material_name:
        bom = (
            db.query(BomModel)
            .filter(BomModel.model_code == mc)
            .order_by(BomModel.id.desc())
            .first()
        )
        if bom:
            material_name = _norm(bom.model_name) or mc

    qty = _guess_qty(db, purchase_no=pn, so=so)
    bom_id = _guess_bom_id(db, purchase_no=pn, model_code=mc)
    mo = create_mo(
        db,
        {
            "material_code": mc,
            "material_name": material_name or mc,
            "qty": qty,
            "unit": "PCS",
            "source_so_id": so_id,
            "source_so_no": pn,
            "bom_model_id": bom_id,
            "due_date": due,
            "remark": "维修池缺单自动补建（临时）",
        },
        user=user or "system-backfill",
    )
    # 已在产：直接置在制，便于申补推仓
    mo.status = "in_process"
    mo.updated_at = _now()
    db.flush()
    return mo


def bind_shop_supplements_for_purchase(db: Session, *, purchase_no: str, mo: ProductionOrder) -> int:
    """把同订单待绑申补单挂上加工单。"""
    import re

    pn = _norm(purchase_no)
    if not pn or not mo:
        return 0
    docs = (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.source.in_(("shop_supp", "repair", "loss")),
            (ProdMaterialDoc.mo_id == 0) | (ProdMaterialDoc.mo_id.is_(None)),
        )
        .order_by(ProdMaterialDoc.id.asc())
        .limit(500)
        .all()
    )
    n = 0
    for doc in docs:
        hit = False
        tid = int(getattr(doc, "ticket_id", 0) or 0)
        if tid > 0:
            ticket = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == tid).first()
            if ticket and _norm(ticket.purchase_no) == pn:
                hit = True
        if not hit:
            m = re.search(r"订单[:：]\s*([^\s\]]+)", doc.remark or "")
            if m and _norm(m.group(1)) == pn:
                hit = True
        if not hit:
            continue
        doc.mo_id = int(mo.id)
        doc.mo_no = mo.mo_no or ""
        remark = (doc.remark or "").replace("[待绑加工单]", "").strip()
        doc.remark = remark[:512]
        doc.updated_at = _now()
        n += 1
    if n:
        db.flush()
    return n


def backfill_missing_mos_from_repair_pool(
    db: Session, *, user: str = "system-backfill"
) -> dict[str, Any]:
    """扫描维修池/待绑申补，缺加工单的订单全部自动补建并回绑。"""
    pns: set[str] = set()
    for row in (
        db.query(BoardRepairTicket.purchase_no)
        .filter(BoardRepairTicket.status.in_(("open", "repairing")))
        .distinct()
        .all()
    ):
        pn = _norm(row[0] if row else "")
        if pn:
            pns.add(pn)
    for doc in (
        db.query(ProdMaterialDoc)
        .filter(
            ProdMaterialDoc.source.in_(("shop_supp", "repair", "loss")),
            (ProdMaterialDoc.mo_id == 0) | (ProdMaterialDoc.mo_id.is_(None)),
        )
        .limit(500)
        .all()
    ):
        tid = int(getattr(doc, "ticket_id", 0) or 0)
        if tid > 0:
            ticket = db.query(BoardRepairTicket).filter(BoardRepairTicket.id == tid).first()
            if ticket and _norm(ticket.purchase_no):
                pns.add(_norm(ticket.purchase_no))
        import re

        m = re.search(r"订单[:：]\s*([^\s\]]+)", doc.remark or "")
        if m:
            pns.add(_norm(m.group(1)))

    created: list[dict[str, Any]] = []
    reused: list[dict[str, Any]] = []
    bound_total = 0
    for pn in sorted(pns):
        before = find_existing_mo(db, purchase_no=pn)
        mo = ensure_mo_for_purchase(db, purchase_no=pn, user=user)
        bound = bind_shop_supplements_for_purchase(db, purchase_no=pn, mo=mo)
        bound_total += bound
        item = {
            "purchase_no": pn,
            "mo_id": mo.id,
            "mo_no": mo.mo_no,
            "material_code": mo.material_code,
            "qty": mo.qty,
            "bound_docs": bound,
            "created": before is None,
        }
        (created if before is None else reused).append(item)
    return {
        "purchase_count": len(pns),
        "created_count": len(created),
        "reused_count": len(reused),
        "bound_docs": bound_total,
        "created": created,
        "reused": reused,
    }
