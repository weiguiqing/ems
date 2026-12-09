"""阶段7：销售出货 — 销售出库 → 打包条码 → 发货单 → 回写 SO / 应收 stub"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from doc_number import next_doc_number
from models import (
    ArReceivableStub,
    DeliveryNote,
    DeliveryNoteLine,
    ErpSalesOrder,
    ErpSalesOrderLine,
    SalesIssue,
    SalesIssueBarcode,
    SalesIssueLine,
    ShipmentBox,
    WarehouseMaterial,
)
from warehouse_service import record_inbound, record_outbound

ISSUE_TRANSITIONS = {
    "draft": frozenset({"posted", "void"}),
    "posted": frozenset({"delivered", "draft", "void"}),  # draft=反审
    "delivered": frozenset(),
    "void": frozenset(),
}

SHIPPABLE_SO = frozenset({"confirmed", "planning", "executing", "partial_shipped"})


def _now() -> datetime:
    return datetime.utcnow()


def _touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


def _get_material(db: Session, *, stock_owner: str, material_code: str, material_name: str = "") -> WarehouseMaterial:
    owner = (stock_owner or "kgw").strip() or "kgw"
    code = (material_code or "").strip()
    if not code:
        raise ValueError("料号不能为空")
    row = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == owner, WarehouseMaterial.material_code == code)
        .first()
    )
    if not row:
        # 成品入库多在 kgw：兼容旧单 stock_owner=internal
        for alt in ("kgw", "internal"):
            if alt == owner:
                continue
            row = (
                db.query(WarehouseMaterial)
                .filter(WarehouseMaterial.customer_id == alt, WarehouseMaterial.material_code == code)
                .first()
            )
            if row:
                break
    if not row:
        raise ValueError(f"成品库存不存在：{code}（已查 owner={owner}/kgw/internal）")
    if material_name and not row.material_name:
        row.material_name = material_name
    return row


def _default_issue_stock_owner(db: Session, so_id: Optional[int], material_code: str = "") -> str:
    """出库货主：优先关联加工单仓，其次有库存的 kgw。"""
    if so_id:
        from models import ProductionOrder

        mo = (
            db.query(ProductionOrder)
            .filter(ProductionOrder.source_so_id == so_id, ProductionOrder.status != "void")
            .order_by(ProductionOrder.id.desc())
            .first()
        )
        if mo and (mo.stock_owner or "").strip():
            return mo.stock_owner.strip()
    code = (material_code or "").strip()
    if code:
        for owner in ("kgw", "internal"):
            row = (
                db.query(WarehouseMaterial)
                .filter(WarehouseMaterial.customer_id == owner, WarehouseMaterial.material_code == code)
                .first()
            )
            if row and float(row.qty or 0) > 0:
                return owner
    return "kgw"


def issue_line_to_dict(ln: SalesIssueLine) -> dict:
    return {
        "id": ln.id,
        "so_line_id": ln.so_line_id,
        "material_code": ln.material_code,
        "material_name": ln.material_name,
        "qty": ln.qty,
        "unit": ln.unit,
        "unit_price": ln.unit_price,
        "packed_qty": ln.packed_qty,
    }


def issue_to_dict(row: SalesIssue, lines: list[SalesIssueLine] | None = None) -> dict:
    d = {
        "id": row.id,
        "issue_no": row.issue_no,
        "so_id": row.so_id,
        "so_no": row.so_no or "",
        "customer_name": row.customer_name or "",
        "stock_owner": row.stock_owner or "internal",
        "warehouse_code": row.warehouse_code or "GOOD",
        "status": row.status,
        "source_fg_receipt_id": row.source_fg_receipt_id,
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "posted_by": row.posted_by or "",
        "posted_at": row.posted_at,
        "created_at": row.created_at,
    }
    if lines is not None:
        d["lines"] = [issue_line_to_dict(ln) for ln in lines]
    return d


def list_issues(db: Session, *, q: str = "", status: str = "", limit: int = 200) -> list[SalesIssue]:
    """显式 status 时保持原过滤；否则草稿始终保留，历史按 limit 截断。"""
    st = (status or "").strip()
    query = db.query(SalesIssue)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            (SalesIssue.issue_no.like(like))
            | (SalesIssue.so_no.like(like))
            | (SalesIssue.customer_name.like(like))
        )
    if st:
        return query.filter(SalesIssue.status == st).order_by(SalesIssue.id.desc()).limit(limit).all()
    draft_cap = max(int(limit or 200), 500)
    drafts = (
        query.filter(SalesIssue.status == "draft")
        .order_by(SalesIssue.id.desc())
        .limit(draft_cap)
        .all()
    )
    done = (
        query.filter(SalesIssue.status != "draft")
        .order_by(SalesIssue.id.desc())
        .limit(limit)
        .all()
    )
    return list(drafts) + list(done)


def get_issue(db: Session, issue_id: int) -> tuple[SalesIssue, list[SalesIssueLine]]:
    row = db.query(SalesIssue).filter(SalesIssue.id == issue_id).first()
    if not row:
        raise ValueError("销售出库单不存在")
    lines = (
        db.query(SalesIssueLine)
        .filter(SalesIssueLine.issue_id == issue_id)
        .order_by(SalesIssueLine.sort_order, SalesIssueLine.id)
        .all()
    )
    return row, lines


def create_issue(db: Session, data: dict, *, user: str) -> SalesIssue:
    lines = data.get("lines") or []
    if not lines:
        raise ValueError("出库单至少一行")
    first_code = (lines[0].get("material_code") or "").strip() if lines else ""
    stock_owner = (data.get("stock_owner") or "").strip() or _default_issue_stock_owner(
        db, data.get("so_id"), first_code
    )
    row = SalesIssue(
        issue_no=next_doc_number(db, "sales_issue"),
        so_id=data.get("so_id"),
        so_no=(data.get("so_no") or "").strip(),
        customer_id=data.get("customer_id"),
        customer_name=(data.get("customer_name") or "").strip(),
        stock_owner=stock_owner,
        warehouse_code=(data.get("warehouse_code") or "GOOD").strip() or "GOOD",
        status="draft",
        source_fg_receipt_id=data.get("source_fg_receipt_id"),
        remark=(data.get("remark") or "").strip(),
        created_by=user,
    )
    db.add(row)
    db.flush()
    for i, raw in enumerate(lines):
        db.add(
            SalesIssueLine(
                issue_id=row.id,
                so_line_id=raw.get("so_line_id"),
                sort_order=i,
                material_code=(raw.get("material_code") or "").strip(),
                material_name=(raw.get("material_name") or "").strip(),
                qty=float(raw.get("qty") or 0),
                unit=(raw.get("unit") or "PCS").strip() or "PCS",
                unit_price=float(raw.get("unit_price") or 0),
            )
        )
    db.flush()
    try:
        sync_kgw_boxes_to_issue_pack(db, row.id, user=user)
    except Exception:
        pass
    return row


def create_issue_from_so(db: Session, so_id: int, *, user: str, line_qtys: list[dict] | None = None) -> SalesIssue:
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not so:
        raise ValueError("销售订单不存在")
    if so.status not in SHIPPABLE_SO:
        raise ValueError(f"销售订单状态 {so.status} 不可出库")
    so_lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so_id)
        .order_by(ErpSalesOrderLine.sort_order, ErpSalesOrderLine.id)
        .all()
    )
    if not so_lines:
        raise ValueError("销售订单无明细")
    qty_map = {int(x["so_line_id"]): float(x["qty"]) for x in (line_qtys or []) if x.get("so_line_id")}
    out_lines = []
    for ln in so_lines:
        pending = max(0.0, float(ln.qty or 0) - float(ln.shipped_qty or 0))
        if ln.id in qty_map:
            pending = min(pending, qty_map[ln.id])
        if pending <= 0:
            continue
        out_lines.append(
            {
                "so_line_id": ln.id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": pending,
                "unit": ln.unit,
                "unit_price": ln.unit_price,
            }
        )
    if not out_lines:
        raise ValueError("无可出库数量（已全部出货）")
    return create_issue(
        db,
        {
            "so_id": so.id,
            "so_no": so.so_no,
            "customer_id": so.customer_id,
            "customer_name": so.customer_name,
            "remark": f"下推自销售订单 {so.so_no}",
            "lines": out_lines,
        },
        user=user,
    )


def create_issue_from_fg(
    db: Session, fg_receipt_id: int, *, user: str, so_id: Optional[int] = None
) -> SalesIssue:
    """成品入库 direct_outbound：按 MO 关联销售单生成出库草稿。"""
    from models import FgReceipt, ProductionOrder

    fg = db.query(FgReceipt).filter(FgReceipt.id == fg_receipt_id).first()
    if not fg:
        raise ValueError("成品入库单不存在")
    if fg.status != "posted":
        raise ValueError("仅已过账成品入库可生成出库草稿")
    existing = (
        db.query(SalesIssue)
        .filter(SalesIssue.source_fg_receipt_id == fg.id, SalesIssue.status != "void")
        .first()
    )
    if existing:
        raise ValueError(f"已有出库单 {existing.issue_no}")
    mo = db.query(ProductionOrder).filter(ProductionOrder.id == fg.mo_id).first()
    target_so = so_id or (mo.source_so_id if mo else None)
    if not target_so:
        # 无销售单时建孤立出库草稿
        return create_issue(
            db,
            {
                "so_no": (mo.source_so_no if mo else "") or "",
                "customer_name": "",
                "source_fg_receipt_id": fg.id,
                "remark": f"入库直接出库 ← {fg.receipt_no}",
                "lines": [
                    {
                        "material_code": fg.material_code,
                        "material_name": fg.material_name,
                        "qty": float(fg.qty or 0),
                        "unit": "PCS",
                        "unit_price": 0,
                    }
                ],
            },
            user=user,
        )
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == target_so).first()
    if not so:
        raise ValueError("关联销售订单不存在")
    so_lines = (
        db.query(ErpSalesOrderLine)
        .filter(ErpSalesOrderLine.so_id == so.id, ErpSalesOrderLine.material_code == fg.material_code)
        .all()
    )
    if not so_lines:
        so_lines = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so.id).all()
    ln = so_lines[0] if so_lines else None
    qty = float(fg.qty or 0)
    if ln:
        pending = max(0.0, float(ln.qty or 0) - float(ln.shipped_qty or 0))
        if pending <= 1e-6:
            raise ValueError("订单已出完，不能再出库")
        qty = min(qty, pending)
    return create_issue(
        db,
        {
            "so_id": so.id,
            "so_no": so.so_no,
            "customer_id": so.customer_id,
            "customer_name": so.customer_name,
            "source_fg_receipt_id": fg.id,
            "remark": f"入库直接出库 ← {fg.receipt_no}",
            "lines": [
                {
                    "so_line_id": ln.id if ln else None,
                    "material_code": fg.material_code,
                    "material_name": fg.material_name,
                    "qty": qty,
                    "unit": (ln.unit if ln else "PCS"),
                    "unit_price": float(ln.unit_price or 0) if ln else 0,
                }
            ],
        },
        user=user,
    )


def _sync_so_after_ship(db: Session, so_id: int) -> None:
    so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
    if not so or so.status in ("void", "closed", "done"):
        return
    lines = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so_id).all()
    if not lines:
        return
    all_done = all(float(ln.shipped_qty or 0) + 1e-6 >= float(ln.qty or 0) for ln in lines)
    any_shipped = any(float(ln.shipped_qty or 0) > 0 for ln in lines)
    # 推进到可出货态
    if so.status in ("confirmed", "planning"):
        so.status = "executing"
        _touch(so)
    if all_done:
        if so.status in ("executing", "partial_shipped"):
            so.status = "done"
            _touch(so)
    elif any_shipped:
        if so.status == "executing":
            so.status = "partial_shipped"
            _touch(so)
    db.flush()


def post_issue(db: Session, issue_id: int, *, user: str) -> SalesIssue:
    row, lines = get_issue(db, issue_id)
    if row.status != "draft":
        raise ValueError(f"出库单状态 {row.status} 不可过账")
    if (row.warehouse_code or "").upper() != "GOOD":
        raise ValueError("销售出库仅允许从 GOOD 扣减")
    if not lines:
        raise ValueError("无明细不可过账")
    for ln in lines:
        qty = float(ln.qty or 0)
        if qty <= 0:
            raise ValueError("出库数量须大于 0")
        mat = _get_material(
            db,
            stock_owner=row.stock_owner or "kgw",
            material_code=ln.material_code,
            material_name=ln.material_name,
        )
        # 对齐单据货主到实际扣账仓
        if mat.customer_id and row.stock_owner != mat.customer_id:
            row.stock_owner = mat.customer_id
        avail = round(float(mat.qty or 0) - float(mat.locked_qty or 0), 4)
        if qty > avail + 1e-9:
            raise ValueError(
                f"{ln.material_code} 成品可用不足（{mat.customer_id} 仓可用 {avail:g}，需 {qty:g}）。请先完成成品入库"
            )
        record_outbound(
            db,
            mat,
            qty,
            "sales",
            operator=user,
            remark=f"销售出库 {row.issue_no}",
            ref_no=row.issue_no,
        )
        if ln.so_line_id:
            sln = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id == ln.so_line_id).first()
            if sln:
                new_shipped = round(float(sln.shipped_qty or 0) + qty, 4)
                if new_shipped > float(sln.qty or 0) + 1e-6:
                    raise ValueError(f"{sln.material_code} 出库后已发量超订单量")
                sln.shipped_qty = new_shipped
    row.status = "posted"
    row.posted_by = user
    row.posted_at = _now()
    _touch(row)
    if row.so_id:
        _sync_so_after_ship(db, row.so_id)
        try:
            from progress_bridge_service import sync_progress_shipped_from_so

            sync_progress_shipped_from_so(db, row.so_id)
        except Exception:
            pass
    db.flush()
    try:
        sync_kgw_boxes_to_issue_pack(db, row.id, user=user)
    except Exception:
        pass
    return row


def void_issue(db: Session, issue_id: int, *, user: str = "") -> SalesIssue:
    row, _ = get_issue(db, issue_id)
    if row.status != "draft":
        raise ValueError("仅草稿可作废")
    row.status = "void"
    _touch(row)
    db.flush()
    return row


def approve_issue(db: Session, issue_id: int, *, user: str) -> SalesIssue:
    """审核出库单（=过账扣账）。"""
    return post_issue(db, issue_id, user=user)


def reverse_issue(db: Session, issue_id: int, *, user: str) -> SalesIssue:
    """反审出库单：还回成品库存，单据回草稿。已有有效发货单则禁止。"""
    from warehouse_service import _append_ledger

    row, lines = get_issue(db, issue_id)
    if row.status != "posted":
        raise ValueError(f"出库单状态 {row.status} 不可反审，仅已审核(过账)可反审")
    linked = (
        db.query(DeliveryNote.id)
        .filter(DeliveryNote.issue_id == issue_id, DeliveryNote.status != "void")
        .first()
    )
    if linked:
        raise ValueError("已生成发货单，请先作废或反审发货单后再反审出库单")
    for ln in lines:
        qty = float(ln.qty or 0)
        if qty <= 0:
            continue
        mat = _get_material(
            db,
            stock_owner=row.stock_owner or "kgw",
            material_code=ln.material_code,
            material_name=ln.material_name,
        )
        mat.qty = round(float(mat.qty or 0) + qty, 4)
        mat.updated_at = _now()
        _append_ledger(
            db,
            mat,
            "return_in",
            qty,
            ref_no=row.issue_no,
            operator=user,
            remark=f"销售出库反审 {row.issue_no}",
        )
        if ln.so_line_id:
            sln = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id == ln.so_line_id).first()
            if sln:
                sln.shipped_qty = max(0.0, round(float(sln.shipped_qty or 0) - qty, 4))
    row.status = "draft"
    row.posted_by = ""
    row.posted_at = None
    _touch(row)
    if row.so_id:
        _sync_so_after_ship(db, row.so_id)
    db.flush()
    return row


# —— 打包条码 ——


def register_pack_barcode(db: Session, data: dict, *, user: str) -> SalesIssueBarcode:
    issue, lines = get_issue(db, int(data.get("issue_id") or 0))
    if issue.status not in ("draft", "posted"):
        raise ValueError("出库单状态不可登记打包条码")
    code = (data.get("barcode") or "").strip()
    if not code:
        raise ValueError("条码不能为空")
    if db.query(SalesIssueBarcode).filter(SalesIssueBarcode.barcode == code).first():
        raise ValueError(f"条码已存在：{code}")
    qty = float(data.get("qty") or 1)
    material_code = (data.get("material_code") or "").strip() or (lines[0].material_code if lines else "")
    # 二合一：若包装扫码（OrderScan）已有同码，校验同销售单，避免两套各记各的
    try:
        from models import OrderScan

        prior = db.query(OrderScan).filter(OrderScan.barcode == code).first()
        if prior and issue.so_id:
            lk = (prior.line_key or "").strip()
            if lk.startswith("ems_so|") and not lk.startswith(f"ems_so|{int(issue.so_id)}|"):
                raise ValueError(f"该条码已包装在其他销售单（{prior.line_key}）")
    except ValueError:
        raise
    except Exception:
        pass
    row = SalesIssueBarcode(
        issue_id=issue.id,
        barcode=code,
        material_code=material_code,
        qty=qty,
        box_no=(data.get("box_no") or "").strip(),
        scanned_by=user,
    )
    db.add(row)
    if lines and material_code:
        for ln in lines:
            if ln.material_code == material_code:
                ln.packed_qty = round(float(ln.packed_qty or 0) + qty, 4)
                break
    db.flush()
    return row


def list_pack_barcodes(db: Session, issue_id: int) -> list[SalesIssueBarcode]:
    return (
        db.query(SalesIssueBarcode)
        .filter(SalesIssueBarcode.issue_id == issue_id)
        .order_by(SalesIssueBarcode.id.desc())
        .all()
    )


_KGW_BOX_OK = frozenset({"sealed", "awaiting", "shipped"})


def _kgw_shipment_boxes_for_issue(
    db: Session, issue: SalesIssue, lines: list[SalesIssueLine] | None = None
) -> list[ShipmentBox]:
    """一单到底装箱（ShipmentBox）→ 按 SO 外部单号/行键关联到本出库单。"""
    so: ErpSalesOrder | None = None
    if issue.so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(issue.so_id)).first()
    if not so and (issue.so_no or "").strip():
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.so_no == (issue.so_no or "").strip()).first()
    keys: list[str] = []
    pos: list[str] = []
    if so:
        lk = (so.source_srm_line_key or "").strip()
        if lk:
            keys.append(lk)
        for cand in ((so.external_po_no or "").strip(), (so.so_no or "").strip()):
            if cand and cand not in pos:
                pos.append(cand)
    for cand in ((issue.so_no or "").strip(), (issue.issue_no or "").strip()):
        if cand and cand not in pos:
            pos.append(cand)
    if not keys and not pos:
        return []
    q = db.query(ShipmentBox).filter(ShipmentBox.status.in_(tuple(_KGW_BOX_OK)))
    clauses = []
    if keys:
        clauses.append(ShipmentBox.line_key.in_(keys))
    if pos:
        clauses.append(ShipmentBox.purchase_no.in_(pos))
    if len(clauses) == 1:
        q = q.filter(clauses[0])
    else:
        from sqlalchemy import or_

        q = q.filter(or_(*clauses))
    boxes = q.order_by(ShipmentBox.box_index.asc(), ShipmentBox.id.asc()).limit(200).all()
    if not boxes and lines:
        # 按成品料号兜底（同客户多单时可能偏宽，仅在无 PO/行键命中时用）
        codes = {(ln.material_code or "").strip() for ln in lines if (ln.material_code or "").strip()}
        if codes and (issue.customer_name or "").strip():
            boxes = (
                db.query(ShipmentBox)
                .filter(
                    ShipmentBox.status.in_(tuple(_KGW_BOX_OK)),
                    ShipmentBox.customer_name == (issue.customer_name or "").strip(),
                    ShipmentBox.product_goods_no.in_(list(codes)),
                )
                .order_by(ShipmentBox.box_index.asc(), ShipmentBox.id.asc())
                .limit(50)
                .all()
            )
    return boxes


def _box_to_pack_dict(box: ShipmentBox, *, fallback_material: str = "") -> dict[str, Any]:
    return {
        "barcode": (box.box_no or "").strip(),
        "material_code": (box.product_goods_no or "").strip() or fallback_material,
        "qty": float(box.qty or box.qty_target or 0) or 1.0,
        "box_no": str(box.box_index or ""),
        "source": "kgw_box",
    }


def pack_barcodes_for_issue(db: Session, issue_id: int) -> list[dict[str, Any]]:
    """发货打印/展示用：ERP 出库打包条码 + 尚未登记的一单到底箱码。"""
    packs = list_pack_barcodes(db, issue_id)
    out: list[dict[str, Any]] = [
        {
            "barcode": p.barcode,
            "material_code": p.material_code,
            "qty": p.qty,
            "box_no": p.box_no,
            "source": "sales_issue",
        }
        for p in packs
    ]
    seen = {(p.barcode or "").strip() for p in packs if (p.barcode or "").strip()}
    try:
        issue, lines = get_issue(db, issue_id)
    except ValueError:
        return out
    fallback_mat = (lines[0].material_code if lines else "") or ""
    for box in _kgw_shipment_boxes_for_issue(db, issue, lines):
        code = (box.box_no or "").strip()
        if not code or code in seen:
            continue
        out.append(_box_to_pack_dict(box, fallback_material=fallback_mat))
        seen.add(code)
    return out


def sync_kgw_boxes_to_issue_pack(db: Session, issue_id: int, *, user: str) -> int:
    """把一单到底已封箱增量写入出库打包条码（已有箱码跳过该条，不整单跳过）。"""
    try:
        issue, lines = get_issue(db, issue_id)
    except ValueError:
        return 0
    if issue.status not in ("draft", "posted"):
        return 0
    existing = {(p.barcode or "").strip() for p in list_pack_barcodes(db, issue_id) if (p.barcode or "").strip()}
    fallback_mat = (lines[0].material_code if lines else "") or ""
    n = 0
    for box in _kgw_shipment_boxes_for_issue(db, issue, lines):
        code = (box.box_no or "").strip()
        if not code or code in existing:
            continue
        try:
            register_pack_barcode(
                db,
                {
                    "issue_id": issue.id,
                    "barcode": code,
                    "box_no": str(box.box_index or ""),
                    "qty": float(box.qty or box.qty_target or 0) or 1.0,
                    "material_code": (box.product_goods_no or "").strip() or fallback_mat,
                },
                user=user or "kgw-sync",
            )
            existing.add(code)
            n += 1
        except ValueError:
            continue
    return n


# —— 发货单 ——


def _delivery_line_print_fields(
    db: Session,
    ln: DeliveryNoteLine,
    *,
    so: ErpSalesOrder | None,
    so_line_cache: dict[int, ErpSalesOrderLine],
) -> dict[str, Any]:
    """送货单明细：客户订单号 / 料号 / 订单批量 / 本次 / 累计。"""
    sln: ErpSalesOrderLine | None = None
    sid = int(ln.so_line_id or 0)
    if sid > 0:
        sln = so_line_cache.get(sid)
        if sln is None:
            sln = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id == sid).first()
            if sln:
                so_line_cache[sid] = sln
    if sln is None and so is not None and (ln.material_code or "").strip():
        code = (ln.material_code or "").strip()
        cand = [
            x
            for x in so_line_cache.values()
            if int(x.so_id or 0) == int(so.id) and (x.material_code or "").strip() == code
        ]
        if not cand:
            cand = (
                db.query(ErpSalesOrderLine)
                .filter(ErpSalesOrderLine.so_id == so.id, ErpSalesOrderLine.material_code == code)
                .order_by(ErpSalesOrderLine.id.asc())
                .all()
            )
            for x in cand:
                so_line_cache[int(x.id)] = x
        if len(cand) == 1:
            sln = cand[0]

    purchase_no = ""
    if sln and (sln.customer_wo_no or "").strip():
        purchase_no = (sln.customer_wo_no or "").strip()
    elif so and (so.external_po_no or "").strip():
        purchase_no = (so.external_po_no or "").strip()
    elif so and (so.so_no or "").strip():
        purchase_no = (so.so_no or "").strip()

    order_qty = float(sln.qty or 0) if sln else 0.0
    shipped_base = 0.0
    if sln:
        shipped_base = float(sln.shipped_qty or 0) or float(getattr(sln, "shipped_total", 0) or 0)
    delivery_qty = float(ln.qty or 0)
    # 累计：销售行已发；若尚未含本行（草稿未回写），补上本次数量
    shipped_qty = shipped_base
    if shipped_qty + 1e-6 < delivery_qty:
        shipped_qty = round(shipped_base + delivery_qty, 4)
    elif shipped_qty <= 0 and delivery_qty > 0:
        shipped_qty = delivery_qty

    return {
        "purchase_no": purchase_no,
        "goods_no": (ln.material_code or "").strip(),
        "goods_name": (ln.material_name or "").strip(),
        "order_qty": order_qty,
        "delivery_qty": delivery_qty,
        "shipped_qty": shipped_qty,
        "customer_wo_no": (sln.customer_wo_no or "").strip() if sln else "",
        "so_line_id": int(ln.so_line_id) if ln.so_line_id else None,
    }


def delivery_to_dict(
    row: DeliveryNote,
    lines: list[DeliveryNoteLine] | None = None,
    *,
    db: Session | None = None,
) -> dict:
    d = {
        "id": row.id,
        "delivery_no": row.delivery_no,
        "issue_id": row.issue_id,
        "issue_no": row.issue_no,
        "ship_plan_id": getattr(row, "ship_plan_id", None),
        "ship_plan_no": getattr(row, "ship_plan_no", "") or "",
        "so_id": row.so_id,
        "so_no": row.so_no,
        "customer_name": row.customer_name,
        "customer_code": getattr(row, "customer_code", "") or "",
        "status": row.status,
        "ship_date": row.ship_date,
        "carrier": row.carrier,
        "tracking_no": row.tracking_no,
        "remark": row.remark,
        "created_by": row.created_by,
        "confirmed_by": row.confirmed_by,
        "confirmed_at": row.confirmed_at,
        "created_at": row.created_at,
    }
    if lines is not None:
        so = None
        cache: dict[int, ErpSalesOrderLine] = {}
        if db is not None and row.so_id:
            so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(row.so_id)).first()
            if so and (so.customer_code or "").strip() and not d.get("customer_code"):
                d["customer_code"] = (so.customer_code or "").strip()
        line_dicts = []
        for ln in lines:
            base = {
                "id": ln.id,
                "material_code": ln.material_code,
                "material_name": ln.material_name,
                "qty": ln.qty,
                "unit": ln.unit,
                "unit_price": ln.unit_price,
                "so_line_id": ln.so_line_id,
            }
            if db is not None:
                extra = _delivery_line_print_fields(db, ln, so=so, so_line_cache=cache)
                base.update(
                    {
                        "purchase_no": extra["purchase_no"],
                        "order_qty": extra["order_qty"],
                        "delivery_qty": extra["delivery_qty"],
                        "shipped_qty": extra["shipped_qty"],
                        "customer_wo_no": extra["customer_wo_no"],
                    }
                )
            line_dicts.append(base)
        d["lines"] = line_dicts
    return d


def list_issue_ready(db: Session) -> list[dict]:
    """已过账成品入库、还没建出库单的数量。"""
    from models import FgReceipt, ProductionOrder

    fgs = (
        db.query(FgReceipt)
        .filter(FgReceipt.status == "posted")
        .order_by(FgReceipt.id.desc())
        .limit(200)
        .all()
    )
    out = []
    for fg in fgs:
        exists = (
            db.query(SalesIssue.id)
            .filter(SalesIssue.source_fg_receipt_id == fg.id, SalesIssue.status != "void")
            .first()
        )
        if exists:
            continue
        mo = db.query(ProductionOrder).filter(ProductionOrder.id == fg.mo_id).first()
        so_no = (mo.source_so_no if mo else "") or ""
        so_id = int(mo.source_so_id) if mo and mo.source_so_id else None
        can = float(fg.qty or 0)
        if mo and mo.source_so_id:
            ln = (
                db.query(ErpSalesOrderLine)
                .filter(
                    ErpSalesOrderLine.so_id == mo.source_so_id,
                    ErpSalesOrderLine.material_code == fg.material_code,
                )
                .first()
            )
            if ln:
                pending = max(0.0, float(ln.qty or 0) - float(ln.shipped_qty or 0))
                if pending <= 1e-6:
                    continue
                can = min(can, pending)
        if can <= 1e-6:
            continue
        out.append(
            {
                "fg_id": fg.id,
                "receipt_no": fg.receipt_no,
                "mo_no": fg.mo_no,
                "so_id": so_id,
                "so_no": so_no,
                "material_code": fg.material_code,
                "qty": can,
            }
        )
    return out


def list_delivery_ready(db: Session) -> list[dict]:
    """可生成送货单草稿：①已过账出库未建单；②已确认发货计划未建单。"""
    from models import ShipPlan, ShipPlanLine

    out: list[dict] = []
    issues = (
        db.query(SalesIssue)
        .filter(SalesIssue.status == "posted")
        .order_by(SalesIssue.id.desc())
        .limit(200)
        .all()
    )
    for iss in issues:
        exists = (
            db.query(DeliveryNote.id)
            .filter(DeliveryNote.issue_id == iss.id, DeliveryNote.status != "void")
            .first()
        )
        if exists:
            continue
        lines = db.query(SalesIssueLine).filter(SalesIssueLine.issue_id == iss.id).all()
        out.append(
            {
                "source": "issue",
                "issue_id": iss.id,
                "issue_no": iss.issue_no,
                "ship_plan_id": None,
                "ship_plan_no": "",
                "so_no": iss.so_no or "",
                "so_id": int(iss.so_id) if iss.so_id else None,
                "customer_name": iss.customer_name or "",
                "customer_code": "",
                "material_code": lines[0].material_code if lines else "",
                "qty": round(sum(float(ln.qty or 0) for ln in lines), 4),
            }
        )

    plans = (
        db.query(ShipPlan)
        .filter(ShipPlan.status.in_(("confirmed", "done")))
        .order_by(ShipPlan.id.desc())
        .limit(100)
        .all()
    )
    for plan in plans:
        exists = (
            db.query(DeliveryNote.id)
            .filter(DeliveryNote.ship_plan_id == plan.id, DeliveryNote.status != "void")
            .first()
        )
        if exists:
            continue
        lines = (
            db.query(ShipPlanLine)
            .filter(ShipPlanLine.plan_id == plan.id)
            .order_by(ShipPlanLine.sort_order.asc(), ShipPlanLine.id.asc())
            .all()
        )
        remain_lines = [ln for ln in lines if float(ln.plan_qty or 0) - float(ln.shipped_qty or 0) > 1e-6]
        use_lines = remain_lines or lines
        qty = round(
            sum(max(0.0, float(ln.plan_qty or 0) - float(ln.shipped_qty or 0)) for ln in use_lines)
            or sum(float(ln.plan_qty or 0) for ln in use_lines),
            4,
        )
        if qty <= 1e-6 and not use_lines:
            continue
        cust_code = (plan.customer_id or "").strip()
        if cust_code.lower().startswith("ems:"):
            cust_code = cust_code.split(":", 1)[-1]
        out.append(
            {
                "source": "ship_plan",
                "issue_id": None,
                "issue_no": "",
                "ship_plan_id": plan.id,
                "ship_plan_no": plan.plan_no or "",
                "so_no": use_lines[0].purchase_no if use_lines else "",
                "so_id": None,
                "customer_name": plan.customer_name or "",
                "customer_code": cust_code,
                "material_code": use_lines[0].model_code if use_lines else "",
                "qty": qty,
            }
        )
    return out


def list_deliveries(db: Session, *, limit: int = 100, include_void: bool = False) -> list[DeliveryNote]:
    """草稿始终保留；已确认等历史按 limit 截断。include_void 仅作用于历史切片。"""
    draft_cap = max(int(limit or 100), 500)
    drafts = (
        db.query(DeliveryNote)
        .filter(DeliveryNote.status == "draft")
        .order_by(DeliveryNote.id.desc())
        .limit(draft_cap)
        .all()
    )
    done_q = db.query(DeliveryNote).filter(DeliveryNote.status != "draft")
    if not include_void:
        done_q = done_q.filter(DeliveryNote.status != "void")
    done = done_q.order_by(DeliveryNote.id.desc()).limit(limit).all()
    return list(drafts) + list(done)


def get_delivery(db: Session, did: int) -> tuple[DeliveryNote, list[DeliveryNoteLine]]:
    row = db.query(DeliveryNote).filter(DeliveryNote.id == did).first()
    if not row:
        raise ValueError("发货单不存在")
    lines = db.query(DeliveryNoteLine).filter(DeliveryNoteLine.delivery_id == did).all()
    return row, lines


def update_delivery(
    db: Session,
    delivery_id: int,
    *,
    user: str,
    carrier: str | None = None,
    tracking_no: str | None = None,
    ship_date: str | None = None,
    remark: str | None = None,
) -> DeliveryNote:
    """草稿发货单保存：承运、运单、发货日、备注。"""
    doc, _ = get_delivery(db, delivery_id)
    if doc.status != "draft":
        raise ValueError(f"发货单状态 {doc.status} 不可修改，仅草稿可保存")
    if carrier is not None:
        doc.carrier = (carrier or "").strip()
    if tracking_no is not None:
        doc.tracking_no = (tracking_no or "").strip()
    if ship_date is not None:
        doc.ship_date = (ship_date or "").strip()
    if remark is not None:
        doc.remark = (remark or "").strip()
    _touch(doc)
    db.flush()
    return doc


def void_delivery(db: Session, delivery_id: int, *, user: str) -> DeliveryNote:
    """作废草稿发货单，同一出库单可重新生成。"""
    doc, _ = get_delivery(db, delivery_id)
    if doc.status != "draft":
        raise ValueError(f"发货单状态 {doc.status} 不可作废，仅草稿可作废")
    doc.status = "void"
    doc.remark = ((doc.remark or "") + f" · 作废人 {user}").strip(" ·")
    _touch(doc)
    db.flush()
    return doc


def create_delivery_from_issue(
    db: Session,
    issue_id: int,
    *,
    user: str,
    carrier: str = "",
    tracking_no: str = "",
    ship_date: str = "",
) -> DeliveryNote:
    issue, lines = get_issue(db, issue_id)
    if issue.status != "posted":
        raise ValueError("仅已过账出库单可生成发货单")
    existing = (
        db.query(DeliveryNote)
        .filter(DeliveryNote.issue_id == issue_id, DeliveryNote.status != "void")
        .first()
    )
    if existing:
        raise ValueError(f"该出库单已有发货单 {existing.delivery_no}")
    doc = DeliveryNote(
        delivery_no=next_doc_number(db, "delivery_note"),
        issue_id=issue.id,
        issue_no=issue.issue_no,
        ship_plan_id=None,
        ship_plan_no="",
        so_id=issue.so_id,
        so_no=issue.so_no,
        customer_name=issue.customer_name,
        customer_code="",
        status="draft",
        ship_date=(ship_date or _now().strftime("%Y-%m-%d")),
        carrier=(carrier or "").strip(),
        tracking_no=(tracking_no or "").strip(),
        created_by=user,
        remark=f"来源出库 {issue.issue_no}",
    )
    db.add(doc)
    db.flush()
    for ln in lines:
        db.add(
            DeliveryNoteLine(
                delivery_id=doc.id,
                issue_line_id=ln.id,
                so_line_id=ln.so_line_id,
                material_code=ln.material_code,
                material_name=ln.material_name,
                qty=ln.qty,
                unit=ln.unit,
                unit_price=ln.unit_price,
            )
        )
    db.flush()
    try:
        sync_kgw_boxes_to_issue_pack(db, issue.id, user=user)
    except Exception:
        pass
    return doc


def create_delivery_from_ship_plan(
    db: Session,
    plan_id: int,
    *,
    user: str,
    carrier: str = "",
    tracking_no: str = "",
    ship_date: str = "",
) -> DeliveryNote:
    """已确认发货计划 → 送货单草稿（不强制先做出库单）。"""
    from models import SrmOrder
    from ship_plan_service import _line_remaining, get_plan

    plan, plan_lines = get_plan(db, int(plan_id))
    if (plan.status or "") not in ("confirmed", "done"):
        raise ValueError("仅已确认/已完成的发货计划可生成送货单")
    existing = (
        db.query(DeliveryNote)
        .filter(DeliveryNote.ship_plan_id == plan.id, DeliveryNote.status != "void")
        .first()
    )
    if existing:
        raise ValueError(f"该发货计划已有送货单 {existing.delivery_no}")
    rows = []
    for ln in plan_lines:
        qty = _line_remaining(ln)
        if qty <= 1e-6:
            qty = float(ln.plan_qty or 0)
        if qty <= 1e-6:
            continue
        rows.append((ln, qty))
    if not rows:
        raise ValueError("发货计划无剩余可送数量")

    cust_code = (plan.customer_id or "").strip()
    if cust_code.lower().startswith("ems:"):
        cust_code = cust_code.split(":", 1)[-1]

    doc = DeliveryNote(
        delivery_no=next_doc_number(db, "delivery_note"),
        issue_id=None,
        issue_no="",
        ship_plan_id=plan.id,
        ship_plan_no=plan.plan_no or "",
        so_id=None,
        so_no=rows[0][0].purchase_no or "",
        customer_name=plan.customer_name or "",
        customer_code=cust_code,
        status="draft",
        ship_date=(ship_date or _now().strftime("%Y-%m-%d")),
        carrier=(carrier or "").strip(),
        tracking_no=(tracking_no or "").strip(),
        created_by=user,
        remark=f"来源发货计划 {plan.plan_no}",
    )
    db.add(doc)
    db.flush()
    for ln, qty in rows:
        so_line_id = None
        unit_price = 0.0
        # 尽量挂销售订单行（按客户订单号+料号），便于打印订单批量/累计
        po = (ln.purchase_no or "").strip()
        code = (ln.model_code or "").strip()
        if po and code:
            so = (
                db.query(ErpSalesOrder)
                .filter(
                    (ErpSalesOrder.external_po_no == po) | (ErpSalesOrder.so_no == po)
                )
                .order_by(ErpSalesOrder.id.desc())
                .first()
            )
            if so:
                if not doc.so_id:
                    doc.so_id = so.id
                    doc.so_no = so.so_no or po
                sln = (
                    db.query(ErpSalesOrderLine)
                    .filter(
                        ErpSalesOrderLine.so_id == so.id,
                        ErpSalesOrderLine.material_code == code,
                    )
                    .order_by(ErpSalesOrderLine.id.asc())
                    .first()
                )
                if sln:
                    so_line_id = int(sln.id)
                    unit_price = float(sln.unit_price or 0)
        elif (ln.line_key or "").strip():
            srm = db.query(SrmOrder).filter(SrmOrder.line_key == ln.line_key).first()
            if srm and not doc.so_no:
                doc.so_no = (srm.purchase_no or po or "").strip()
        db.add(
            DeliveryNoteLine(
                delivery_id=doc.id,
                issue_line_id=None,
                so_line_id=so_line_id,
                material_code=code,
                material_name=(ln.model_name or "").strip(),
                qty=float(qty),
                unit=(ln.unit or "PCS").strip() or "PCS",
                unit_price=unit_price,
            )
        )
    db.flush()
    return doc


def confirm_delivery(db: Session, delivery_id: int, *, user: str) -> DeliveryNote:
    doc, lines = get_delivery(db, delivery_id)
    if doc.status != "draft":
        raise ValueError(f"发货单状态 {doc.status} 不可确认")
    amount = sum(float(ln.qty or 0) * float(ln.unit_price or 0) for ln in lines)
    doc.status = "confirmed"
    doc.confirmed_by = user
    doc.confirmed_at = _now()
    _touch(doc)
    # 计划直出草稿可能无出库单；出库单已删也不挡确认
    iid = int(doc.issue_id or 0)
    if iid > 0:
        issue = db.query(SalesIssue).filter(SalesIssue.id == iid).first()
        if issue and issue.status == "posted":
            issue.status = "delivered"
            _touch(issue)
        elif not issue:
            doc.issue_id = None
            doc.issue_no = ""
    # 发货计划回写完成率
    if doc.ship_plan_id:
        try:
            from ship_plan_service import apply_shipment_to_plan, get_plan

            plan, plan_lines = get_plan(db, int(doc.ship_plan_id))
            by_model = {(x.model_code or "").strip(): x for x in plan_lines}
            for ln in lines:
                code = (ln.material_code or "").strip()
                hit = by_model.get(code)
                if not hit:
                    continue
                apply_shipment_to_plan(
                    db,
                    ship_plan_id=plan.id,
                    line_key=hit.line_key or "",
                    qty=int(round(float(ln.qty or 0))),
                )
        except Exception:
            pass
    # 同一发货单只保留一张应收：反审后再确认时复用 void 行，避免翻倍
    stub = (
        db.query(ArReceivableStub)
        .filter(
            ArReceivableStub.source_type == "delivery_note",
            ArReceivableStub.source_id == doc.id,
        )
        .order_by(ArReceivableStub.id.desc())
        .first()
    )
    if stub:
        stub.source_no = doc.delivery_no
        stub.customer_name = doc.customer_name or ""
        stub.amount = round(amount, 4)
        stub.settled_amount = 0.0
        stub.status = "pending"
        stub.remark = "发货确认自动生成（复用原应收）"
    else:
        db.add(
            ArReceivableStub(
                source_type="delivery_note",
                source_id=doc.id,
                source_no=doc.delivery_no,
                customer_name=doc.customer_name or "",
                amount=round(amount, 4),
                status="pending",
                remark="发货确认自动生成（阶段9正式启用）",
            )
        )
    db.flush()
    try:
        from gl_service import voucher_from_delivery

        voucher_from_delivery(
            db, delivery_id=doc.id, delivery_no=doc.delivery_no, amount=round(amount, 4), user=user
        )
    except Exception:
        pass
    if doc.so_id:
        try:
            from progress_bridge_service import sync_progress_shipped_from_so

            sync_progress_shipped_from_so(db, doc.so_id)
        except Exception:
            pass
    return doc


def approve_delivery(db: Session, delivery_id: int, *, user: str) -> DeliveryNote:
    """审核发货单（=确认发货）。"""
    return confirm_delivery(db, delivery_id, user=user)


def reverse_delivery(db: Session, delivery_id: int, *, user: str) -> DeliveryNote:
    """反审发货单：仅应收仍为 pending 时可回草稿；出库单回到已过账。"""
    doc, _ = get_delivery(db, delivery_id)
    if doc.status != "confirmed":
        raise ValueError(f"发货单状态 {doc.status} 不可反审，仅已审核可反审")
    stubs = (
        db.query(ArReceivableStub)
        .filter(ArReceivableStub.source_type == "delivery_note", ArReceivableStub.source_id == doc.id)
        .all()
    )
    for stub in stubs:
        st = (stub.status or "").strip()
        if st and st not in ("pending", "open", "draft"):
            raise ValueError(f"应收已处理（{st}），不能反审发货单")
        stub.status = "void"
        stub.remark = ((stub.remark or "") + f" · 发货反审 {user}").strip(" ·")
    iid = int(doc.issue_id or 0)
    if iid > 0:
        issue = db.query(SalesIssue).filter(SalesIssue.id == iid).first()
        if issue and issue.status == "delivered":
            issue.status = "posted"
            _touch(issue)
        elif not issue:
            doc.issue_id = None
            doc.issue_no = ""
    doc.status = "draft"
    doc.confirmed_by = ""
    doc.confirmed_at = None
    doc.remark = ((doc.remark or "") + f" · 反审人 {user}").strip(" ·")
    _touch(doc)
    db.flush()
    return doc


def delivery_print_payload(db: Session, delivery_id: int) -> dict:
    """送货单打印数据（对齐《送货单.xlsx》模板 / ship_print.html）。"""
    from packing_service import COMPANY_ADDRESS, COMPANY_NAME

    doc, lines = get_delivery(db, delivery_id)
    so = None
    if doc.so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == int(doc.so_id)).first()
    customer = ""
    if so and (so.customer_code or "").strip():
        customer = (so.customer_code or "").strip()
    if not customer:
        customer = (doc.customer_name or "").strip()
    cache: dict[int, ErpSalesOrderLine] = {}
    print_lines = []
    for idx, ln in enumerate(lines, start=1):
        extra = _delivery_line_print_fields(db, ln, so=so, so_line_cache=cache)
        print_lines.append(
            {
                "seq": idx,
                "purchase_no": extra["purchase_no"],
                "goods_no": extra["goods_no"],
                "goods_name": extra["goods_name"],
                "spec": extra["goods_name"],
                "unit": (ln.unit or "PCS").strip() or "PCS",
                "order_qty": extra["order_qty"],
                "delivery_qty": extra["delivery_qty"],
                "shipped_qty": extra["shipped_qty"],
                "remark": "",
            }
        )
    packs = pack_barcodes_for_issue(db, int(doc.issue_id)) if doc.issue_id else []
    # 计划直出：打印行优先用计划订单号
    if doc.ship_plan_id and print_lines:
        try:
            from ship_plan_service import get_plan

            _plan, plan_lines = get_plan(db, int(doc.ship_plan_id))
            by_model = {(x.model_code or "").strip(): x for x in plan_lines}
            for row in print_lines:
                hit = by_model.get((row.get("goods_no") or "").strip())
                if hit and (hit.purchase_no or "").strip():
                    row["purchase_no"] = (hit.purchase_no or "").strip()
                if hit and float(hit.plan_qty or 0) > 0 and not row.get("order_qty"):
                    row["order_qty"] = float(hit.plan_qty or 0)
        except Exception:
            pass
    if not customer:
        customer = (getattr(doc, "customer_code", "") or "").strip() or (doc.customer_name or "").strip()
    base = delivery_to_dict(doc, lines, db=db)
    delivery_no = (doc.delivery_no or "").strip()
    # 计划直出：二维码暗码 = 送货单号#发货计划号；否则仅送货单号
    batch_ref = (getattr(doc, "ship_plan_no", None) or "").strip() or (
        (doc.issue_no or "").strip()
    )
    qr_text = f"{delivery_no}#{batch_ref}" if delivery_no and batch_ref else delivery_no
    qr_data_url = ""
    if qr_text:
        try:
            from packing_service import _qr_png_data_url

            qr_data_url = _qr_png_data_url(qr_text)
        except Exception:
            qr_data_url = ""
    return {
        **base,
        "company_name": COMPANY_NAME,
        "company_address": COMPANY_ADDRESS,
        "address": COMPANY_ADDRESS,
        "customer_name": customer,
        "customer_code": (getattr(doc, "customer_code", "") or "").strip()
        or ((so.customer_code or "").strip() if so else ""),
        "ship_date": (doc.ship_date or "").strip() or _now().strftime("%Y-%m-%d"),
        "shipment_no": delivery_no,
        "delivery_no": delivery_no,
        "batch_no": batch_ref,
        "qr_text": qr_text,
        "qr_data_url": qr_data_url,
        "operator": (doc.created_by or "").strip(),
        "approver": (doc.confirmed_by or "").strip(),
        "print_title": "送货单",
        "can_print": (doc.status or "") == "confirmed",
        "lines": print_lines,
        "pack_barcodes": [
            {
                "barcode": p.get("barcode"),
                "material_code": p.get("material_code"),
                "qty": p.get("qty"),
                "box_no": p.get("box_no"),
            }
            for p in packs
        ],
    }
