"""销售出货 API：销售出库 / 打包条码 / 发货单"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from shipping_service import (
    approve_delivery,
    approve_issue,
    confirm_delivery,
    create_delivery_from_issue,
    create_delivery_from_ship_plan,
    create_issue,
    create_issue_from_fg,
    create_issue_from_so,
    delivery_print_payload,
    delivery_to_dict,
    get_delivery,
    get_issue,
    issue_to_dict,
    list_deliveries,
    list_delivery_ready,
    list_issue_ready,
    list_issues,
    list_pack_barcodes,
    post_issue,
    register_pack_barcode,
    reverse_delivery,
    reverse_issue,
    sync_kgw_boxes_to_issue_pack,
    update_delivery,
    void_delivery,
    void_issue,
)
from system_auth import AuthPrincipal, deny_unless_action, require_system_auth

router = APIRouter(
    prefix="/api/shipping",
    tags=["shipping"],
    dependencies=[Depends(require_system_auth)],
)

SHIP_ROLES = frozenset({"admin", "warehouse", "sales", "packing", "pmc", "planner"})


def require_ship(principal: AuthPrincipal = Depends(require_system_auth)) -> AuthPrincipal:
    name = (principal.username or "").strip().lower()
    if principal.role in SHIP_ROLES or name in {"wgq", "dx001", "dxbz001", "dxbz002"}:
        return principal
    raise HTTPException(status_code=403, detail="无出货模块权限")


class LineIn(BaseModel):
    so_line_id: Optional[int] = None
    material_code: str = ""
    material_name: str = ""
    qty: float = 0
    unit: str = "PCS"
    unit_price: float = 0


class IssueIn(BaseModel):
    so_id: Optional[int] = None
    so_no: str = ""
    customer_name: str = ""
    stock_owner: str = "internal"
    remark: str = ""
    lines: list[LineIn] = Field(default_factory=list)


class FromSoIn(BaseModel):
    line_qtys: list[dict] = Field(default_factory=list)


class BarcodeIn(BaseModel):
    issue_id: int
    barcode: str
    material_code: str = ""
    qty: float = 1
    box_no: str = ""


class DeliveryIn(BaseModel):
    carrier: str = ""
    tracking_no: str = ""
    ship_date: str = ""
    remark: str = ""


class DeliveryUpdateIn(BaseModel):
    carrier: Optional[str] = None
    tracking_no: Optional[str] = None
    ship_date: Optional[str] = None
    remark: Optional[str] = None


def _dump(m: BaseModel) -> dict[str, Any]:
    return m.model_dump() if hasattr(m, "model_dump") else m.dict()  # type: ignore[attr-defined]


@router.get("/issues/ready")
def api_issue_ready(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_ship)):
    return {"items": list_issue_ready(db)}


@router.get("/issues")
def api_list_issues(q: str = Query(""), status: str = Query(""), db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_ship)):
    from list_batch import batch_by_fk
    from models import SalesIssueLine

    rows = list_issues(db, q=q, status=status)
    by = batch_by_fk(
        db,
        SalesIssueLine,
        "issue_id",
        [int(r.id) for r in rows],
        order_cols=(SalesIssueLine.sort_order, SalesIssueLine.id),
    )
    return {"items": [issue_to_dict(r, by.get(int(r.id), [])) for r in rows]}


@router.post("/issues")
def api_create_issue(body: IssueIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    deny_unless_action(principal, 'ship-issue', 'add')
    try:
        row = create_issue(db, _dump(body), user=principal.username)
        db.commit()
        row, lines = get_issue(db, row.id)
        return issue_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/issues/from-so/{so_id}")
def api_from_so(so_id: int, body: FromSoIn = FromSoIn(), db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    deny_unless_action(principal, 'ship-issue', 'add')
    try:
        row = create_issue_from_so(db, so_id, user=principal.username, line_qtys=body.line_qtys or None)
        db.commit()
        row, lines = get_issue(db, row.id)
        return issue_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/issues/from-fg/{fg_id}")
def api_from_fg(fg_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    deny_unless_action(principal, 'ship-issue', 'add')
    try:
        row = create_issue_from_fg(db, fg_id, user=principal.username)
        db.commit()
        row, lines = get_issue(db, row.id)
        return issue_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/issues/{issue_id}/post")
def api_post(issue_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    deny_unless_action(principal, 'ship-issue', 'audit')
    try:
        post_issue(db, issue_id, user=principal.username)
        db.commit()
        row, lines = get_issue(db, issue_id)
        return issue_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/issues/{issue_id}/approve")
def api_approve_issue(issue_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    """审核出库单（=过账）。"""
    deny_unless_action(principal, 'ship-issue', 'audit')
    try:
        approve_issue(db, issue_id, user=principal.username)
        db.commit()
        row, lines = get_issue(db, issue_id)
        return issue_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/issues/{issue_id}/reverse")
def api_reverse_issue(issue_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    """反审出库单。"""
    deny_unless_action(principal, 'ship-issue', 'unaudit')
    try:
        reverse_issue(db, issue_id, user=principal.username)
        db.commit()
        row, lines = get_issue(db, issue_id)
        return issue_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/issues/{issue_id}")
def api_get_issue(issue_id: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_ship)):
    try:
        row, lines = get_issue(db, issue_id)
        return issue_to_dict(row, lines)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/issues/{issue_id}/void")
def api_void(issue_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    deny_unless_action(principal, 'ship-issue', 'delete')
    try:
        void_issue(db, issue_id, user=principal.username)
        db.commit()
        row, lines = get_issue(db, issue_id)
        return issue_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/pack-barcodes")
def api_pack(body: BarcodeIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    try:
        row = register_pack_barcode(db, _dump(body), user=principal.username)
        db.commit()
        return {"id": row.id, "barcode": row.barcode, "issue_id": row.issue_id, "box_no": row.box_no}
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/issues/{issue_id}/pack-barcodes")
def api_list_pack(issue_id: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    try:
        sync_kgw_boxes_to_issue_pack(db, issue_id, user=principal.username or "kgw-sync")
        db.commit()
    except Exception:
        db.rollback()
    rows = list_pack_barcodes(db, issue_id)
    return {
        "items": [
            {"id": r.id, "barcode": r.barcode, "material_code": r.material_code, "qty": r.qty, "box_no": r.box_no}
            for r in rows
        ]
    }


@router.post("/deliveries/from-issue/{issue_id}")
def api_del_from(issue_id: int, body: DeliveryIn = DeliveryIn(), db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    deny_unless_action(principal, 'ship-delivery', 'add')
    try:
        row = create_delivery_from_issue(
            db,
            issue_id,
            user=principal.username,
            carrier=body.carrier,
            tracking_no=body.tracking_no,
            ship_date=body.ship_date,
        )
        if (body.remark or "").strip():
            row.remark = (body.remark or "").strip()
            db.flush()
        db.commit()
        row, lines = get_delivery(db, row.id)
        return delivery_to_dict(row, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/deliveries/from-ship-plan/{plan_id}")
def api_del_from_plan(
    plan_id: int,
    body: DeliveryIn = DeliveryIn(),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_ship),
):
    """已确认发货计划 → 送货单草稿。"""
    deny_unless_action(principal, 'ship-delivery', 'add')
    try:
        row = create_delivery_from_ship_plan(
            db,
            plan_id,
            user=principal.username,
            carrier=body.carrier,
            tracking_no=body.tracking_no,
            ship_date=body.ship_date,
        )
        if (body.remark or "").strip():
            row.remark = (body.remark or "").strip()
            db.flush()
        db.commit()
        row, lines = get_delivery(db, row.id)
        return delivery_to_dict(row, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/deliveries/ready")
def api_delivery_ready(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_ship)):
    return {"items": list_delivery_ready(db)}


@router.get("/deliveries")
def api_list_del(db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_ship)):
    from list_batch import batch_by_fk
    from models import DeliveryNoteLine

    rows = list_deliveries(db)
    by = batch_by_fk(db, DeliveryNoteLine, "delivery_id", [int(r.id) for r in rows])
    # 列表不展开订单批量/累计，打开单据时再算
    return {"items": [delivery_to_dict(r, by.get(int(r.id), [])) for r in rows]}


@router.get("/deliveries/{did}")
def api_get_del(did: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_ship)):
    try:
        row, lines = get_delivery(db, did)
        return delivery_to_dict(row, lines, db=db)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.patch("/deliveries/{did}")
def api_update_del(
    did: int,
    body: DeliveryUpdateIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_ship),
):
    """草稿发货单保存。"""
    try:
        update_delivery(
            db,
            did,
            user=principal.username,
            carrier=body.carrier,
            tracking_no=body.tracking_no,
            ship_date=body.ship_date,
            remark=body.remark,
        )
        db.commit()
        row, lines = get_delivery(db, did)
        return delivery_to_dict(row, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/deliveries/{did}/confirm")
def api_confirm_del(did: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    deny_unless_action(principal, 'ship-delivery', 'audit')
    try:
        confirm_delivery(db, did, user=principal.username)
        db.commit()
        row, lines = get_delivery(db, did)
        return delivery_to_dict(row, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/deliveries/{did}/approve")
def api_approve_del(did: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    """审核发货单（=确认发货）。"""
    deny_unless_action(principal, 'ship-delivery', 'audit')
    try:
        approve_delivery(db, did, user=principal.username)
        db.commit()
        row, lines = get_delivery(db, did)
        return delivery_to_dict(row, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/deliveries/{did}/reverse")
def api_reverse_del(did: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    """反审发货单。"""
    deny_unless_action(principal, 'ship-delivery', 'unaudit')
    try:
        reverse_delivery(db, did, user=principal.username)
        db.commit()
        row, lines = get_delivery(db, did)
        return delivery_to_dict(row, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/deliveries/{did}/void")
def api_void_del(did: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_ship)):
    deny_unless_action(principal, 'ship-delivery', 'delete')
    try:
        void_delivery(db, did, user=principal.username)
        db.commit()
        row, lines = get_delivery(db, did)
        return delivery_to_dict(row, lines, db=db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/deliveries/{did}/print")
def api_print(did: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_ship)):
    """送货单打印 JSON（对齐 Excel 模板；正式打印请先确认发货单）。"""
    try:
        return delivery_print_payload(db, did)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
