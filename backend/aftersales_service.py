"""阶段8：售后 — 投诉单、销售退货（补发/补货）、借样还入/转销售"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from doc_number import next_doc_number
from models import (
    ArReceivableStub,
    ComplaintDoc,
    DeliveryNote,
    ErpSalesOrder,
    ErpSalesOrderLine,
    SalesIssue,
    SalesIssueLine,
    SalesReturn,
    SalesReturnLine,
    SampleLoan,
    StockInRecord,
    WarehouseMaterial,
)
from warehouse_service import record_inbound


def _now() -> datetime:
    return datetime.utcnow()


def _touch(row: Any) -> None:
    if hasattr(row, "updated_at"):
        row.updated_at = _now()


def _get_or_create_mat(db: Session, *, owner: str, code: str, name: str = "") -> WarehouseMaterial:
    owner = (owner or "internal").strip() or "internal"
    code = (code or "").strip()
    if not code:
        raise ValueError("料号不能为空")
    row = (
        db.query(WarehouseMaterial)
        .filter(WarehouseMaterial.customer_id == owner, WarehouseMaterial.material_code == code)
        .first()
    )
    if row:
        return row
    row = WarehouseMaterial(
        customer_id=owner,
        customer_name="内部库存" if owner == "internal" else owner,
        material_code=code,
        material_name=name or code,
        qty=0,
        locked_qty=0,
    )
    db.add(row)
    db.flush()
    return row


# —— 投诉单 ——


def complaint_to_dict(row: ComplaintDoc) -> dict:
    return {
        "id": row.id,
        "complaint_no": row.complaint_no,
        "so_id": row.so_id,
        "so_no": row.so_no or "",
        "delivery_id": row.delivery_id,
        "delivery_no": row.delivery_no or "",
        "customer_name": row.customer_name or "",
        "title": row.title or "",
        "content": row.content or "",
        "status": row.status,
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "created_at": row.created_at,
    }


def list_complaints(db: Session, *, q: str = "", limit: int = 100) -> list[ComplaintDoc]:
    query = db.query(ComplaintDoc)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            (ComplaintDoc.complaint_no.like(like))
            | (ComplaintDoc.customer_name.like(like))
            | (ComplaintDoc.so_no.like(like))
            | (ComplaintDoc.title.like(like))
        )
    return query.order_by(ComplaintDoc.id.desc()).limit(limit).all()


def create_complaint(db: Session, data: dict, *, user: str) -> ComplaintDoc:
    so_id = data.get("so_id")
    delivery_id = data.get("delivery_id")
    so_no = (data.get("so_no") or "").strip()
    delivery_no = (data.get("delivery_no") or "").strip()
    customer_name = (data.get("customer_name") or "").strip()
    if so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == so_id).first()
        if not so:
            raise ValueError("关联销售订单不存在")
        so_no = so.so_no
        customer_name = customer_name or so.customer_name or ""
    if delivery_id:
        dn = db.query(DeliveryNote).filter(DeliveryNote.id == delivery_id).first()
        if not dn:
            raise ValueError("关联发货单不存在")
        delivery_no = dn.delivery_no
        so_id = so_id or dn.so_id
        so_no = so_no or dn.so_no or ""
        customer_name = customer_name or dn.customer_name or ""
    title = (data.get("title") or "").strip()
    if not title:
        raise ValueError("投诉标题必填")
    row = ComplaintDoc(
        complaint_no=next_doc_number(db, "complaint"),
        so_id=so_id,
        so_no=so_no,
        delivery_id=delivery_id,
        delivery_no=delivery_no,
        customer_name=customer_name,
        title=title,
        content=(data.get("content") or "").strip(),
        status=(data.get("status") or "open").strip() or "open",
        remark=(data.get("remark") or "").strip(),
        created_by=user,
    )
    db.add(row)
    db.flush()
    return row


def set_complaint_status(db: Session, cid: int, status: str, *, user: str = "") -> ComplaintDoc:
    row = db.query(ComplaintDoc).filter(ComplaintDoc.id == cid).first()
    if not row:
        raise ValueError("投诉单不存在")
    target = (status or "").strip()
    if target not in ("draft", "open", "closed", "void"):
        raise ValueError("非法状态")
    row.status = target
    _touch(row)
    db.flush()
    return row


# —— 销售退货 ——


def return_line_to_dict(ln: SalesReturnLine) -> dict:
    return {
        "id": ln.id,
        "so_line_id": ln.so_line_id,
        "material_code": ln.material_code,
        "material_name": ln.material_name,
        "qty": ln.qty,
        "unit": ln.unit,
        "unit_price": ln.unit_price,
    }


def return_to_dict(row: SalesReturn, lines: list[SalesReturnLine] | None = None) -> dict:
    d = {
        "id": row.id,
        "return_no": row.return_no,
        "so_id": row.so_id,
        "so_no": row.so_no or "",
        "issue_id": row.issue_id,
        "issue_no": row.issue_no or "",
        "delivery_id": row.delivery_id,
        "delivery_no": row.delivery_no or "",
        "customer_name": row.customer_name or "",
        "stock_owner": row.stock_owner or "internal",
        "warehouse_code": row.warehouse_code or "RETURN",
        "status": row.status,
        "branch": row.branch or "none",
        "defect_kind": getattr(row, "defect_kind", "") or "",
        "defect_kind_label": {
            "internal": "内部不良",
            "incoming": "来料不良",
        }.get(getattr(row, "defect_kind", "") or "", ""),
        "reissue_issue_id": row.reissue_issue_id,
        "reissue_delivery_id": row.reissue_delivery_id,
        "replenish_mo_id": row.replenish_mo_id,
        "flow_doc_id": getattr(row, "flow_doc_id", None),
        "flow_doc_no": getattr(row, "flow_doc_no", "") or "",
        "remark": row.remark or "",
        "created_by": row.created_by or "",
        "confirmed_at": row.confirmed_at,
        "created_at": row.created_at,
    }
    if lines is not None:
        d["lines"] = [return_line_to_dict(ln) for ln in lines]
    return d


def list_returns(db: Session, *, limit: int = 100) -> list[SalesReturn]:
    return db.query(SalesReturn).order_by(SalesReturn.id.desc()).limit(limit).all()


def get_return(db: Session, rid: int) -> tuple[SalesReturn, list[SalesReturnLine]]:
    row = db.query(SalesReturn).filter(SalesReturn.id == rid).first()
    if not row:
        raise ValueError("销售退货单不存在")
    lines = db.query(SalesReturnLine).filter(SalesReturnLine.return_id == rid).all()
    return row, lines


def create_return_from_issue(db: Session, issue_id: int, *, user: str, qtys: list[dict] | None = None) -> SalesReturn:
    issue = db.query(SalesIssue).filter(SalesIssue.id == issue_id).first()
    if not issue:
        raise ValueError("销售出库单不存在")
    if issue.status not in ("posted", "delivered"):
        raise ValueError("仅已过账/已发货出库单可退货")
    lines = db.query(SalesIssueLine).filter(SalesIssueLine.issue_id == issue_id).all()
    qty_map = {int(x["issue_line_id"]): float(x["qty"]) for x in (qtys or []) if x.get("issue_line_id")}
    row = SalesReturn(
        return_no=next_doc_number(db, "sales_return"),
        so_id=issue.so_id,
        so_no=issue.so_no,
        issue_id=issue.id,
        issue_no=issue.issue_no,
        customer_name=issue.customer_name,
        stock_owner=issue.stock_owner or "internal",
        warehouse_code="RETURN",
        status="draft",
        created_by=user,
        remark=f"来源出库 {issue.issue_no}",
    )
    db.add(row)
    db.flush()
    for ln in lines:
        q = qty_map.get(ln.id, float(ln.qty or 0))
        if q <= 0:
            continue
        db.add(
            SalesReturnLine(
                return_id=row.id,
                so_line_id=ln.so_line_id,
                material_code=ln.material_code,
                material_name=ln.material_name,
                qty=q,
                unit=ln.unit,
                unit_price=ln.unit_price,
            )
        )
    db.flush()
    if not db.query(SalesReturnLine).filter(SalesReturnLine.return_id == row.id).count():
        raise ValueError("无退货行")
    return row


def create_return_from_delivery(db: Session, delivery_id: int, *, user: str) -> SalesReturn:
    dn = db.query(DeliveryNote).filter(DeliveryNote.id == delivery_id).first()
    if not dn:
        raise ValueError("发货单不存在")
    if dn.status != "confirmed":
        raise ValueError("仅已确认发货单可退货")
    row = create_return_from_issue(db, dn.issue_id, user=user)
    row.delivery_id = dn.id
    row.delivery_no = dn.delivery_no
    _touch(row)
    db.flush()
    return row


def _ar_stub_for_return(db: Session, row: SalesReturn) -> ArReceivableStub | None:
    """按退货关联的发货单找未作废应收。"""
    deli_id = int(row.delivery_id or 0)
    if deli_id <= 0 and row.issue_id:
        d = (
            db.query(DeliveryNote)
            .filter(
                DeliveryNote.issue_id == int(row.issue_id),
                DeliveryNote.status == "confirmed",
            )
            .order_by(DeliveryNote.id.desc())
            .first()
        )
        if d:
            deli_id = int(d.id)
    if deli_id <= 0:
        return None
    return (
        db.query(ArReceivableStub)
        .filter(
            ArReceivableStub.source_type == "delivery_note",
            ArReceivableStub.source_id == deli_id,
            ArReceivableStub.status != "void",
        )
        .order_by(ArReceivableStub.id.desc())
        .first()
    )


def confirm_return(db: Session, rid: int, *, user: str) -> SalesReturn:
    row, lines = get_return(db, rid)
    if row.status != "draft":
        raise ValueError(f"退货单状态 {row.status} 不可确认")
    credit = round(sum(float(ln.qty or 0) * float(ln.unit_price or 0) for ln in lines), 4)
    stub = _ar_stub_for_return(db, row)
    if stub and credit > 1e-9:
        from finance_service import _sync_ar_status

        new_amt = round(max(0.0, float(stub.amount or 0) - credit), 4)
        settled = round(float(getattr(stub, "settled_amount", 0) or 0), 4)
        if settled > new_amt + 1e-9:
            raise ValueError(
                f"原发货应收已核销 {settled:g}，退货冲减后金额应为 {new_amt:g}，"
                "请先做贷项/冲销收款后再确认退货"
            )
        stub.amount = new_amt
        stub.remark = ((stub.remark or "") + f" · 销退冲减 {row.return_no} -{credit:g}").strip(" ·")
        _sync_ar_status(stub)
    for ln in lines:
        qty = float(ln.qty or 0)
        if qty <= 0:
            raise ValueError("退货数量须大于 0")
        mat = _get_or_create_mat(
            db, owner=row.stock_owner or "internal", code=ln.material_code, name=ln.material_name
        )
        mat.qty = round(float(mat.qty or 0) + qty, 4)
        mat.updated_at = _now()
        record_inbound(
            db,
            mat,
            qty,
            "customer_return",
            operator=user,
            remark=f"销售退货 {row.return_no}",
            ref_no=row.return_no,
        )
        if ln.so_line_id:
            sln = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id == ln.so_line_id).first()
            if sln:
                sln.shipped_qty = max(0.0, round(float(sln.shipped_qty or 0) - qty, 4))
                sln.return_qty = round(float(getattr(sln, "return_qty", 0) or 0) + qty, 4)
    row.status = "confirmed"
    row.confirmed_by = user
    row.confirmed_at = _now()
    _touch(row)
    if row.so_id:
        so = db.query(ErpSalesOrder).filter(ErpSalesOrder.id == row.so_id).first()
        if so and so.status in ("done", "closed", "partial_shipped"):
            so_lines = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so.id).all()
            any_open = any(float(ln.shipped_qty or 0) + 1e-6 < float(ln.qty or 0) for ln in so_lines)
            if any_open:
                so.status = "partial_shipped" if any(float(ln.shipped_qty or 0) > 0 for ln in so_lines) else "executing"
                _touch(so)
    db.flush()
    return row


def reverse_return_branch(db: Session, rid: int, *, user: str = "") -> SalesReturn:
    """反审销退分流：撤回补发/返工/IQC/补货下游，branch 回 none。销退本身仍保持已确认。"""
    from models import OutsourceInspect, OutsourceOrder, ProductionOrder, ProdMaterialDoc
    from outsource_service import reverse_inspect, set_ww_status
    from shipping_service import reverse_delivery, reverse_issue, void_delivery, void_issue

    row, _ = get_return(db, rid)
    if row.status != "confirmed":
        raise ValueError(f"退货单状态 {row.status} 不可反审分流")
    branch = (row.branch or "none").strip() or "none"
    if branch in ("none", ""):
        raise ValueError("未分流，无需反审分流")

    if branch == "reissue":
        if row.reissue_delivery_id:
            deli_id = int(row.reissue_delivery_id)
            reverse_delivery(db, deli_id, user=user)
            void_delivery(db, deli_id, user=user)
            row.reissue_delivery_id = None
        if row.reissue_issue_id:
            issue_id = int(row.reissue_issue_id)
            reverse_issue(db, issue_id, user=user)
            void_issue(db, issue_id, user=user)
            row.reissue_issue_id = None
    elif branch in ("rework", "replenish"):
        mo_id = int(row.replenish_mo_id or row.flow_doc_id or 0)
        if mo_id:
            posted = (
                db.query(ProdMaterialDoc)
                .filter(
                    ProdMaterialDoc.mo_id == mo_id,
                    ProdMaterialDoc.status.in_(("confirmed", "audited", "received")),
                )
                .first()
            )
            if posted:
                raise ValueError(f"工单已有领料/发料 {posted.doc_no}，请先反审后再撤分流")
            mo = db.query(ProductionOrder).filter(ProductionOrder.id == mo_id).first()
            if mo and (mo.status or "") not in ("void",):
                if (mo.status or "") not in ("draft", "released"):
                    raise ValueError(f"工单状态 {mo.status} 已推进，不能撤分流")
                mo.status = "void"
                _touch(mo)
        row.replenish_mo_id = None
    elif branch == "iqc":
        insp_id = int(row.flow_doc_id or 0)
        if insp_id:
            insp = db.query(OutsourceInspect).filter(OutsourceInspect.id == insp_id).first()
            if insp:
                st = (insp.status or "").strip()
                if st == "judged":
                    reverse_inspect(db, insp.id, user=user)
                    insp = db.query(OutsourceInspect).filter(OutsourceInspect.id == insp_id).first()
                if insp and (insp.status or "") == "draft":
                    insp.status = "void"
                    _touch(insp)
                    ww = db.query(OutsourceOrder).filter(OutsourceOrder.id == int(insp.ww_id or 0)).first()
                    if ww and (ww.status or "") in ("confirmed", "draft"):
                        set_ww_status(db, ww.id, "void", user=user)
                elif insp and (insp.status or "") not in ("void", "draft"):
                    raise ValueError(f"送检单状态 {insp.status}，请先处理下游后再反审分流")
    else:
        raise ValueError(f"未知分流 {branch}，不能反审")

    row.branch = "none"
    row.flow_doc_id = None
    row.flow_doc_no = ""
    row.remark = ((row.remark or "") + f" · 分流反审 {user}").strip(" ·")
    _touch(row)
    db.flush()
    return row


def reverse_return(db: Session, rid: int, *, user: str) -> SalesReturn:
    """反审销退：回滚库存/应收冲减/订单已发退货量，单据回草稿。已分流(补发/返工/IQC)不可反审。"""
    from warehouse_service import _append_ledger

    row, lines = get_return(db, rid)
    if row.status != "confirmed":
        raise ValueError(f"退货单状态 {row.status} 不可反审，仅已确认可反审")
    if (row.branch or "none") not in ("none", ""):
        raise ValueError(f"已分流 {row.branch}，请先反审分流后再反审销退")
    credit = round(sum(float(ln.qty or 0) * float(ln.unit_price or 0) for ln in lines), 4)
    stub = _ar_stub_for_return(db, row)
    if stub and credit > 1e-9:
        from finance_service import _sync_ar_status

        stub.amount = round(float(stub.amount or 0) + credit, 4)
        stub.remark = ((stub.remark or "") + f" · 销退反审恢复 {row.return_no} +{credit:g}").strip(" ·")
        _sync_ar_status(stub)
    for ln in lines:
        qty = float(ln.qty or 0)
        if qty <= 0:
            continue
        mat = _get_or_create_mat(
            db, owner=row.stock_owner or "internal", code=ln.material_code, name=ln.material_name
        )
        avail = round(float(mat.qty or 0) - float(mat.locked_qty or 0), 4)
        if qty > avail + 1e-9:
            raise ValueError(f"{ln.material_code} 可用不足（{avail:g}），退货料可能已领走，不能反审")
        mat.qty = round(float(mat.qty or 0) - qty, 4)
        mat.updated_at = _now()
        _append_ledger(
            db,
            mat,
            "customer_return_reverse",
            -qty,
            ref_no=row.return_no,
            operator=user,
            remark=f"销售退货反审 {row.return_no}",
        )
        if ln.so_line_id:
            sln = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.id == ln.so_line_id).first()
            if sln:
                sln.shipped_qty = round(float(sln.shipped_qty or 0) + qty, 4)
                sln.return_qty = max(0.0, round(float(getattr(sln, "return_qty", 0) or 0) - qty, 4))
    # 作废确认时写入的 customer_return 入库流水，避免孤儿已审行
    for sir in (
        db.query(StockInRecord)
        .filter(
            StockInRecord.receipt_no == row.return_no,
            StockInRecord.source == "customer_return",
            StockInRecord.status == "approved",
        )
        .all()
    ):
        sir.status = "rejected"
        sir.remark = ((sir.remark or "") + f" · 销退反审 {user}").strip(" ·")
    row.status = "draft"
    row.confirmed_by = ""
    row.confirmed_at = None
    row.defect_kind = ""
    _touch(row)
    db.flush()
    return row


def branch_reissue(db: Session, rid: int, *, user: str, auto_deliver: bool = True) -> SalesReturn:
    """补发：按退货数量重新出库并可选生成发货单。"""
    from shipping_service import (
        confirm_delivery,
        create_delivery_from_issue,
        create_issue,
        post_issue,
    )

    row, lines = get_return(db, rid)
    if row.status != "confirmed":
        raise ValueError("仅已确认退货可补发")
    if row.branch == "reissue" and row.reissue_issue_id:
        raise ValueError("已补发，勿重复")
    if not row.so_id:
        raise ValueError("无关联销售订单，无法补发")
    issue = create_issue(
        db,
        {
            "so_id": row.so_id,
            "so_no": row.so_no,
            "customer_name": row.customer_name,
            "stock_owner": row.stock_owner or "internal",
            "remark": f"销退补发 ← {row.return_no}",
            "lines": [
                {
                    "so_line_id": ln.so_line_id,
                    "material_code": ln.material_code,
                    "material_name": ln.material_name,
                    "qty": ln.qty,
                    "unit": ln.unit,
                    "unit_price": ln.unit_price,
                }
                for ln in lines
            ],
        },
        user=user,
    )
    post_issue(db, issue.id, user=user)
    row.reissue_issue_id = issue.id
    row.branch = "reissue"
    if auto_deliver:
        deli = create_delivery_from_issue(db, issue.id, user=user, carrier="补发")
        confirm_delivery(db, deli.id, user=user)
        row.reissue_delivery_id = deli.id
    _touch(row)
    db.flush()
    return row


def set_return_defect_kind(db: Session, rid: int, defect_kind: str) -> SalesReturn:
    """不良判定：internal=内部不良 → 可回流返工；incoming=来料不良 → 可回流 IQC"""
    row, _ = get_return(db, rid)
    kind = (defect_kind or "").strip()
    if kind not in ("internal", "incoming"):
        raise ValueError("defect_kind 须为 internal（内部不良）或 incoming（来料不良）")
    if row.status not in ("draft", "confirmed"):
        raise ValueError(f"退货单状态 {row.status} 不可判定")
    if row.branch not in ("none", ""):
        raise ValueError("已回流/补发的退货单不可改判定")
    row.defect_kind = kind
    _touch(row)
    db.flush()
    return row


def branch_rework(db: Session, rid: int, *, user: str) -> SalesReturn:
    """内部不良回流：建返工生产单（released）"""
    from production_service import create_mo

    row, lines = get_return(db, rid)
    if row.status != "confirmed":
        raise ValueError("仅已确认退货可回流返工")
    if (row.defect_kind or "") != "internal":
        raise ValueError("仅「内部不良」可回流返工生产")
    if row.branch not in ("none", ""):
        raise ValueError(f"已处理分支 {row.branch}，勿重复")
    ln0 = lines[0]
    mo = create_mo(
        db,
        {
            "material_code": ln0.material_code,
            "material_name": ln0.material_name,
            "qty": sum(float(ln.qty or 0) for ln in lines),
            "source_so_id": row.so_id,
            "source_so_no": row.so_no,
            "remark": f"销退内部不良返工 ← {row.return_no}",
        },
        user=user,
    )
    mo.status = "released"
    _touch(mo)
    row.replenish_mo_id = mo.id
    row.flow_doc_id = mo.id
    row.flow_doc_no = mo.mo_no
    row.branch = "rework"
    _touch(row)
    db.flush()
    return row


def branch_iqc(db: Session, rid: int, *, user: str) -> SalesReturn:
    """来料不良回流：建委外送检（IQC）任务"""
    from outsource_service import create_inspect_from_ww, create_ww, set_ww_status

    row, lines = get_return(db, rid)
    if row.status != "confirmed":
        raise ValueError("仅已确认退货可回流 IQC")
    if (row.defect_kind or "") != "incoming":
        raise ValueError("仅「来料不良」可回流 IQC 复检")
    if row.branch not in ("none", ""):
        raise ValueError(f"已处理分支 {row.branch}，勿重复")

    ww = create_ww(
        db,
        {
            "supplier_name": row.customer_name or "销退来料复检",
            "process": "IQC复检",
            "stock_owner": row.stock_owner or "internal",
            "remark": f"销退来料不良 IQC ← {row.return_no} SO={row.so_no}",
            "lines": [
                {
                    "material_code": ln.material_code,
                    "material_name": ln.material_name,
                    "qty": float(ln.qty or 0),
                    "unit_price": float(ln.unit_price or 0),
                    "process": "IQC复检",
                }
                for ln in lines
                if float(ln.qty or 0) > 0
            ],
        },
        user=user,
    )
    set_ww_status(db, ww.id, "confirmed", user=user)
    insp = create_inspect_from_ww(db, ww.id, user=user)
    row.flow_doc_id = insp.id
    row.flow_doc_no = insp.inspect_no
    row.branch = "iqc"
    _touch(row)
    db.flush()
    return row


def branch_replenish(db: Session, rid: int, *, user: str) -> SalesReturn:
    """补货回生产：按退货行建生产单草稿。"""
    from production_service import create_mo

    row, lines = get_return(db, rid)
    if row.status != "confirmed":
        raise ValueError("仅已确认退货可补货生产")
    if row.branch == "replenish" and row.replenish_mo_id:
        raise ValueError("已补货，勿重复")
    ln0 = lines[0]
    mo = create_mo(
        db,
        {
            "material_code": ln0.material_code,
            "material_name": ln0.material_name,
            "qty": sum(float(ln.qty or 0) for ln in lines),
            "source_so_id": row.so_id,
            "source_so_no": row.so_no,
            "remark": f"销退补货 ← {row.return_no}",
        },
        user=user,
    )
    row.replenish_mo_id = mo.id
    row.branch = "replenish"
    _touch(row)
    db.flush()
    return row


# —— 借样还入 / 转销售 ——


def return_loan(db: Session, lid: int, *, user: str, restock: bool = True) -> SampleLoan:
    from warehouse_service import _append_ledger

    row = db.query(SampleLoan).filter(SampleLoan.id == lid).first()
    if not row:
        raise ValueError("借样单不存在")
    if row.status not in ("lent",):
        raise ValueError(f"借样状态 {row.status} 不可还入")
    row.status = "returned"
    row.returned_at = _now().strftime("%Y-%m-%d")
    _touch(row)
    if restock and row.product_code:
        # 只改结存+ledger，不写 customer_return 入库流水（避免与销退混、也无物料页二次反审）
        mat = _get_or_create_mat(db, owner="internal", code=row.product_code, name=row.product_name)
        qty = float(row.qty or 1)
        mat.qty = round(float(mat.qty or 0) + qty, 4)
        mat.updated_at = _now()
        _append_ledger(
            db,
            mat,
            "sample_loan_return",
            qty,
            ref_no=row.loan_no,
            operator=user,
            remark=f"借样还入 {row.loan_no}",
        )
        row.remark = ((row.remark or "") + " · restocked").strip(" ·")
    db.flush()
    return row


def reverse_loan_return(db: Session, lid: int, *, user: str) -> SampleLoan:
    """反审借样还入：扣回还入库存（若曾回库），状态回借出中。已转销售不可反审。"""
    from warehouse_service import _append_ledger

    row = db.query(SampleLoan).filter(SampleLoan.id == lid).first()
    if not row:
        raise ValueError("借样单不存在")
    if row.status != "returned":
        raise ValueError(f"借样状态 {row.status} 不可反审还入，仅已还入可反审")
    if row.converted_so_id:
        raise ValueError("已转销售，不能反审还入")
    restocked = "restocked" in (row.remark or "") or bool(
        db.query(StockInRecord)
        .filter(StockInRecord.receipt_no == row.loan_no, StockInRecord.status == "approved")
        .first()
    )
    if restocked and row.product_code:
        mat = _get_or_create_mat(db, owner="internal", code=row.product_code, name=row.product_name)
        qty = float(row.qty or 1)
        avail = round(float(mat.qty or 0) - float(mat.locked_qty or 0), 4)
        if qty > avail + 1e-9:
            raise ValueError(f"{row.product_code} 可用不足（{avail:g}），还入料可能已领走，不能反审")
        mat.qty = round(float(mat.qty or 0) - qty, 4)
        mat.updated_at = _now()
        _append_ledger(
            db,
            mat,
            "sample_loan_return_reverse",
            -qty,
            ref_no=row.loan_no,
            operator=user,
            remark=f"借样还入反审 {row.loan_no}",
        )
        for sir in (
            db.query(StockInRecord)
            .filter(
                StockInRecord.receipt_no == row.loan_no,
                StockInRecord.status == "approved",
            )
            .all()
        ):
            sir.status = "rejected"
            sir.remark = ((sir.remark or "") + f" · 借样还入反审 {user}").strip(" ·")
        if "restocked" in (row.remark or ""):
            row.remark = (row.remark or "").replace(" · restocked", "").replace("restocked", "").strip(" ·")
    row.status = "lent"
    row.returned_at = ""
    _touch(row)
    db.flush()
    return row


def convert_loan_to_so(db: Session, lid: int, *, user: str, unit_price: float = 0) -> ErpSalesOrder:
    from sales_service import create_sales_order

    row = db.query(SampleLoan).filter(SampleLoan.id == lid).first()
    if not row:
        raise ValueError("借样单不存在")
    if row.status not in ("lent", "returned"):
        raise ValueError(f"借样状态 {row.status} 不可转销售")
    if row.converted_so_id:
        raise ValueError("已转销售")
    so = create_sales_order(
        db,
        {
            "order_kind": "sample_convert",
            "customer_id": row.customer_id,
            "customer_name": row.customer_name,
            "remark": f"借样转销售 {row.loan_no}",
            "lines": [
                {
                    "material_code": row.product_code,
                    "material_name": row.product_name,
                    "qty": float(row.qty or 1),
                    "unit_price": unit_price,
                }
            ],
        },
        user=user,
    )
    row.status = "converted"
    row.converted_so_id = so.id
    if not row.returned_at:
        row.returned_at = _now().strftime("%Y-%m-%d")
    _touch(row)
    db.flush()
    return so
