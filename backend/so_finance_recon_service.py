"""财务核算对账：按销售订单勾稽出货 / 应收 / 退货 / 收款，确认后关账"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from doc_number import next_doc_number
from finance_service import (
    _ar_open,
    create_receipt,
    ensure_default_accounts,
    list_accounts,
    post_receipt,
)
from models import (
    ArReceivableStub,
    DeliveryNote,
    ErpSalesOrder,
    ErpSalesOrderLine,
    ReceiptDoc,
    ReceiptDocLine,
    SalesIssue,
    SalesReturn,
    SoFinanceRecon,
)


def _now() -> datetime:
    return datetime.utcnow()


def _touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


STATUS_LABEL = {
    "open": "待核销",
    "ready": "可关账",
    "closed": "已对账关账",
}


def get_so_recon(db: Session, *, so_no: str = "", so_id: Optional[int] = None) -> dict:
    so: Optional[ErpSalesOrder] = None
    if so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    elif (so_no or "").strip():
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == so_no.strip()).first()
    if not so:
        raise ValueError("销售订单不存在")

    so_lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    order_amount = round(
        sum(float(ln.qty or 0) * float(ln.unit_price or 0) + float(getattr(ln, "engineering_fee", 0) or 0) for ln in so_lines),
        4,
    )
    shipped_qty = round(sum(float(ln.shipped_qty or 0) for ln in so_lines), 4)
    order_qty = round(sum(float(ln.qty or 0) for ln in so_lines), 4)

    deliveries = (
        db.query(DeliveryNote)
        .filter(DeliveryNote.so_id == so.id, DeliveryNote.status != "void")
        .order_by(DeliveryNote.id.desc())
        .all()
    )
    delivery_nos = [d.delivery_no for d in deliveries]
    issues = (
        db.query(SalesIssue)
        .filter(SalesIssue.so_id == so.id, SalesIssue.status != "void")
        .order_by(SalesIssue.id.desc())
        .all()
    )
    returns = (
        db.query(SalesReturn)
        .filter(SalesReturn.so_id == so.id, SalesReturn.status != "void")
        .order_by(SalesReturn.id.desc())
        .all()
    )

    ar_rows = []
    if delivery_nos:
        ar_rows = (
            db.query(ArReceivableStub)
            .filter(
                ArReceivableStub.source_no.in_(delivery_nos),
                ArReceivableStub.status != "void",
            )
            .order_by(ArReceivableStub.id.desc())
            .all()
        )
    # 也按客户名兜底（同客户多单时可能混入，优先 source_no）
    ar_amount = round(sum(float(a.amount or 0) for a in ar_rows), 4)
    ar_settled = round(sum(float(getattr(a, "settled_amount", 0) or 0) for a in ar_rows), 4)
    ar_open = round(sum(_ar_open(a) for a in ar_rows), 4)

    receipt_nos: list[str] = []
    if ar_rows:
        ar_ids = [a.id for a in ar_rows]
        rlines = db.query(ReceiptDocLine).filter(ReceiptDocLine.ar_id.in_(ar_ids)).all()
        rids = {ln.receipt_id for ln in rlines}
        if rids:
            for r in db.query(ReceiptDoc).filter(ReceiptDoc.id.in_(rids), ReceiptDoc.status == "posted").all():
                receipt_nos.append(r.receipt_no)

    existing = (
        db.query(SoFinanceRecon)
        .filter(SoFinanceRecon.so_id == so.id, SoFinanceRecon.status != "void")
        .order_by(SoFinanceRecon.id.desc())
        .first()
    )

    if existing and existing.status == "closed":
        hub_status = "closed"
    elif ar_rows and ar_open <= 1e-6 and deliveries:
        hub_status = "ready"
    elif deliveries or ar_rows:
        hub_status = "open"
    else:
        hub_status = "open"

    return {
        "so_id": so.id,
        "so_no": so.so_no,
        "so_status": so.status,
        "customer_name": so.customer_name or "",
        "hub_status": hub_status,
        "hub_status_label": STATUS_LABEL.get(hub_status, hub_status),
        "summary": {
            "order_amount": order_amount,
            "order_qty": order_qty,
            "shipped_qty": shipped_qty,
            "delivery_count": len(deliveries),
            "issue_count": len(issues),
            "return_count": len(returns),
            "ar_amount": ar_amount,
            "ar_settled": ar_settled,
            "ar_open": ar_open,
            "receipt_count": len(receipt_nos),
        },
        "deliveries": [
            {"id": d.id, "delivery_no": d.delivery_no, "status": d.status, "issue_no": d.issue_no}
            for d in deliveries
        ],
        "ar_items": [
            {
                "id": a.id,
                "source_no": a.source_no,
                "amount": float(a.amount or 0),
                "settled_amount": float(getattr(a, "settled_amount", 0) or 0),
                "open_amount": _ar_open(a),
                "status": a.status,
            }
            for a in ar_rows
        ],
        "returns": [
            {
                "id": r.id,
                "return_no": r.return_no,
                "status": r.status,
                "branch": r.branch,
                "defect_kind": getattr(r, "defect_kind", "") or "",
                "flow_doc_no": getattr(r, "flow_doc_no", "") or "",
            }
            for r in returns
        ],
        "receipt_nos": receipt_nos,
        "recon": (
            {
                "id": existing.id,
                "recon_no": existing.recon_no,
                "status": existing.status,
                "closed_at": existing.closed_at,
                "closed_by": existing.closed_by,
            }
            if existing
            else None
        ),
    }


def list_recon_ready(db: Session) -> list[dict]:
    """已确认发货、还没对账关账的销售订单。"""
    rows = (
        db.query(DeliveryNote)
        .filter(DeliveryNote.status == "confirmed", DeliveryNote.so_id.isnot(None))
        .order_by(DeliveryNote.id.desc())
        .limit(300)
        .all()
    )
    seen: set[int] = set()
    out: list[dict] = []
    for doc in rows:
        sid = int(doc.so_id or 0)
        if sid <= 0 or sid in seen:
            continue
        seen.add(sid)
        closed = (
            db.query(SoFinanceRecon.id)
            .filter(SoFinanceRecon.so_id == sid, SoFinanceRecon.status == "closed")
            .first()
        )
        if closed:
            continue
        try:
            hub = get_so_recon(db, so_id=sid)
        except ValueError:
            continue
        if hub["hub_status"] == "closed":
            continue
        out.append(
            {
                "so_id": hub["so_id"],
                "so_no": hub["so_no"],
                "customer_name": hub["customer_name"],
                "hub_status": hub["hub_status"],
                "hub_status_label": hub["hub_status_label"],
                "delivery_no": doc.delivery_no,
                "ar_amount": hub["summary"]["ar_amount"],
                "ar_open": hub["summary"]["ar_open"],
            }
        )
    return out


def settle_so_ar(db: Session, *, so_no: str, user: str = "", account_id: Optional[int] = None) -> dict:
    """为订单关联应收一键生成收款并过账"""
    hub = get_so_recon(db, so_no=so_no)
    open_ars = [a for a in hub["ar_items"] if a["open_amount"] > 1e-6]
    if not open_ars:
        raise ValueError("无可核销应收（已结清或无发货应收）")
    ensure_default_accounts(db)
    if not account_id:
        accs = list_accounts(db)
        if not accs:
            raise ValueError("无收款账户")
        account_id = accs[0].id
    rc = create_receipt(
        db,
        {
            "account_id": account_id,
            "ar_ids": [a["id"] for a in open_ars],
            "customer_name": hub["customer_name"],
            "remark": f"订单对账收款 ← {so_no}",
        },
        user=user,
    )
    post_receipt(db, rc.id, user=user)
    hub2 = get_so_recon(db, so_no=so_no)
    return {"receipt_no": rc.receipt_no, "amount": float(rc.amount or 0), "hub": hub2}


def close_so_recon(db: Session, *, so_no: str, user: str = "") -> SoFinanceRecon:
    hub = get_so_recon(db, so_no=so_no)
    if hub["hub_status"] == "closed":
        existing = hub.get("recon")
        if existing:
            row = db.query(SoFinanceRecon).filter(SoFinanceRecon.id == existing["id"]).first()
            if row:
                return row
    if hub["hub_status"] != "ready":
        raise ValueError(f"尚未可关账：{hub['hub_status_label']}（需发货应收已全部核销）")

    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == hub["so_id"]).first()
    existing = (
        db.query(SoFinanceRecon)
        .filter(SoFinanceRecon.so_id == so.id, SoFinanceRecon.status.in_(("open", "ready")))
        .first()
    )
    if not existing:
        existing = SoFinanceRecon(
            recon_no=next_doc_number(db, "so_finance_recon"),
            so_id=so.id,
            so_no=so.so_no,
            status="open",
            created_by=user,
        )
        db.add(existing)
        db.flush()

    existing.status = "closed"
    existing.ar_amount = hub["summary"]["ar_amount"]
    existing.ar_settled = hub["summary"]["ar_settled"]
    existing.delivery_count = hub["summary"]["delivery_count"]
    existing.return_count = hub["summary"]["return_count"]
    existing.receipt_nos = ",".join(hub["receipt_nos"])
    existing.closed_by = user
    existing.closed_at = _now()
    existing.remark = f"订单 {so.so_no} 财务对账关账"
    _touch(existing)

    if so.status not in ("void", "closed"):
        so.status = "closed"
        _touch(so)
    db.flush()
    return existing


def recon_to_dict(row: SoFinanceRecon) -> dict:
    return {
        "id": row.id,
        "recon_no": row.recon_no,
        "so_id": row.so_id,
        "so_no": row.so_no,
        "status": row.status,
        "ar_amount": float(row.ar_amount or 0),
        "ar_settled": float(row.ar_settled or 0),
        "delivery_count": row.delivery_count,
        "return_count": row.return_count,
        "receipt_nos": row.receipt_nos or "",
        "closed_by": row.closed_by or "",
        "closed_at": row.closed_at,
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
    }
