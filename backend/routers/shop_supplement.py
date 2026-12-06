"""车间申补 API：制单 → 一级 → 二级推仓 / 退回 / 作废 / 打印导出。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from shop_supplement_service import (
    APPROVER_ROLE_OPTIONS,
    audit_shop_l1,
    audit_shop_l2,
    category_options,
    create_shop_supplement,
    export_shop_supplement_csv,
    export_shop_supplement_html,
    get_l1_approver_cfg,
    get_l2_approver_cfg,
    list_shop_supplements,
    reject_shop_to_draft,
    segment_options,
    set_l1_approvers,
    set_l2_approvers,
    void_shop_supplement,
)
from system_auth import AuthPrincipal, deny_unless_action, require_system_auth

router = APIRouter(
    prefix="/api/production",
    tags=["shop-supplement"],
    dependencies=[Depends(require_system_auth)],
)

PAGE = "prd-shop-supp"


def _op(principal: AuthPrincipal) -> str:
    return (principal.display_name or principal.username or "").strip()


def _uname(principal: AuthPrincipal) -> str:
    return (principal.username or "").strip()


class ApproverCfgIn(BaseModel):
    roles: list[str] = Field(default_factory=list)
    usernames: list[str] = Field(default_factory=list)


class ShopSuppLineIn(BaseModel):
    material_code: str
    material_name: str = ""
    spec: str = ""
    refdes: str = ""
    qty: float = 0
    unit: str = "PCS"
    remark: str = ""


class ShopSuppCreateIn(BaseModel):
    category: str
    shop_segment: str
    mo_id: int = 0
    purchase_no: str = ""
    model_code: str = ""
    ticket_id: int = 0
    repairer: str = ""
    remark: str = ""
    lines: list[ShopSuppLineIn] = Field(default_factory=list)


@router.get("/shop-supplements/meta")
def api_shop_supp_meta(
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "view")
    l1 = get_l1_approver_cfg(db)
    l2 = get_l2_approver_cfg(db)
    return {
        "categories": category_options(),
        "segments": segment_options(),
        "role_options": list(APPROVER_ROLE_OPTIONS),
        "l1_approvers": list(l1.get("usernames") or []),
        "l2_approvers": list(l2.get("usernames") or []),
        "l1_config": l1,
        "l2_config": l2,
    }


@router.get("/shop-supplements")
def api_shop_supp_list(
    status: str = Query(""),
    category: str = Query(""),
    shop_segment: str = Query(""),
    purchase_no: str = Query(""),
    mo_id: int = Query(0),
    ticket_id: int = Query(0),
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "view")
    items = list_shop_supplements(
        db,
        status=status,
        category=category,
        shop_segment=shop_segment,
        purchase_no=purchase_no,
        mo_id=mo_id,
        ticket_id=ticket_id,
        limit=limit,
    )
    return {"items": items}


@router.post("/shop-supplements")
def api_shop_supp_create(
    body: ShopSuppCreateIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "edit")
    try:
        data = create_shop_supplement(
            db,
            category=body.category,
            shop_segment=body.shop_segment,
            lines=[ln.model_dump() for ln in body.lines],
            user=_op(principal),
            username=_uname(principal),
            mo_id=body.mo_id,
            purchase_no=body.purchase_no,
            model_code=body.model_code,
            ticket_id=body.ticket_id,
            repairer=body.repairer,
            remark=body.remark,
        )
        db.commit()
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/shop-supplements/{doc_id}/audit-l1")
def api_shop_supp_l1(
    doc_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "edit")
    try:
        data = audit_shop_l1(
            db,
            doc_id,
            user=_op(principal),
            role=principal.role or "",
            username=_uname(principal),
        )
        db.commit()
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/shop-supplements/{doc_id}/audit-l2")
def api_shop_supp_l2(
    doc_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "edit")
    try:
        data = audit_shop_l2(
            db,
            doc_id,
            user=_op(principal),
            role=principal.role or "",
            username=_uname(principal),
        )
        db.commit()
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/shop-supplements/{doc_id}/reject")
def api_shop_supp_reject(
    doc_id: int,
    reason: str = Query(""),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "edit")
    try:
        data = reject_shop_to_draft(
            db,
            doc_id,
            user=_op(principal),
            username=_uname(principal),
            reason=reason,
        )
        db.commit()
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/shop-supplements/{doc_id}/void")
def api_shop_supp_void(
    doc_id: int,
    reason: str = Query(""),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "edit")
    try:
        data = void_shop_supplement(
            db,
            doc_id,
            user=_op(principal),
            username=_uname(principal),
            reason=reason,
        )
        db.commit()
        return data
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/shop-supplements/l1-approvers")
def api_l1_get(db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    deny_unless_action(principal, PAGE, "view")
    return get_l1_approver_cfg(db)


@router.put("/shop-supplements/l1-approvers")
def api_l1_put(
    body: ApproverCfgIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "edit")
    data = set_l1_approvers(
        db,
        usernames=body.usernames,
        roles=body.roles,
        user=_uname(principal) or _op(principal),
    )
    db.commit()
    return data


@router.get("/shop-supplements/l2-approvers")
def api_l2_get(db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    deny_unless_action(principal, PAGE, "view")
    return get_l2_approver_cfg(db)


@router.put("/shop-supplements/l2-approvers")
def api_l2_put(
    body: ApproverCfgIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "edit")
    data = set_l2_approvers(
        db,
        usernames=body.usernames,
        roles=body.roles,
        user=_uname(principal) or _op(principal),
    )
    db.commit()
    return data


@router.get("/shop-supplements/{doc_id}/print")
def api_shop_supp_print(
    doc_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "view")
    try:
        html = export_shop_supplement_html(db, doc_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return HTMLResponse(html)


@router.get("/shop-supplements/{doc_id}/export.csv")
def api_shop_supp_csv(
    doc_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    deny_unless_action(principal, PAGE, "view")
    try:
        name, text = export_shop_supplement_csv(db, doc_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    return Response(
        content=text.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
