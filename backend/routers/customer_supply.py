"""订单物料核实 API"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from customer_supply_service import (
    confirm_supply_return,
    create_from_so,
    create_supply,
    get_supply,
    judge_supply,
    list_supplies,
    post_supply_pass,
    preview_from_so,
    reverse_supply_pass,
    reverse_supply_return,
    set_supply_status,
    supply_to_dict,
)
from database import get_db
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/customer-supply",
    tags=["customer-supply"],
    dependencies=[Depends(require_system_auth)],
)

WRITE_ROLES = frozenset({"admin", "sales", "pmc", "planner", "warehouse", "purchasing", "quality"})


def _require_write(principal: AuthPrincipal) -> None:
    if principal.role not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="无订单物料核实权限")


class LineIn(BaseModel):
    material_code: str
    material_name: str = ""
    spec: str = ""
    qty: float
    unit: str = "PCS"
    remark: str = ""


class SupplyIn(BaseModel):
    so_id: Optional[int] = None
    so_no: str = ""
    customer_code: str = ""
    customer_name: str = ""
    remark: str = ""
    lines: list[LineIn] = Field(default_factory=list)


class StatusIn(BaseModel):
    status: str


class JudgeLineIn(BaseModel):
    line_id: int
    pass_qty: float = 0
    fail_qty: float = 0


class JudgeIn(BaseModel):
    lines: list[JudgeLineIn]


class ReturnIn(BaseModel):
    remark: str = ""


@router.get("/orders")
def api_list(q: str = "", so_id: Optional[int] = None, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_system_auth)):
    rows = list_supplies(db, q=q, so_id=so_id)
    items = []
    for r in rows:
        _, lines = get_supply(db, r.id)
        items.append(supply_to_dict(r, lines))
    return {"items": items}


@router.get("/from-so/preview")
def api_preview_from_so(
    so_id: Optional[int] = None,
    so_no: str = "",
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    """按销售单预填客供发料行（采购计划客供来源）。"""
    try:
        return preview_from_so(db, so_id=so_id, so_no=so_no)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


class FromSoIn(BaseModel):
    so_id: Optional[int] = None
    so_no: str = ""
    remark: str = ""
    force_new: bool = False


@router.post("/from-so")
def api_create_from_so(
    body: FromSoIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """按销售单一键建订单物料核实（已有未关闭单则返回已有）。"""
    _require_write(principal)
    try:
        row = create_from_so(
            db,
            so_id=body.so_id,
            so_no=body.so_no or "",
            user=principal.username,
            remark=body.remark or "",
            force_new=bool(body.force_new),
        )
        db.commit()
        row, lines = get_supply(db, row.id)
        return supply_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/orders")
def api_create(body: SupplyIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    _require_write(principal)
    try:
        data = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        row = create_supply(db, data, user=principal.username)
        db.commit()
        row, lines = get_supply(db, row.id)
        return supply_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/orders/{sid}")
def api_get(sid: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_system_auth)):
    try:
        row, lines = get_supply(db, sid)
        return supply_to_dict(row, lines)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/orders/{sid}/status")
def api_status(sid: int, body: StatusIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    _require_write(principal)
    try:
        set_supply_status(db, sid, body.status)
        db.commit()
        row, lines = get_supply(db, sid)
        return supply_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/orders/{sid}/judge")
def api_judge(sid: int, body: JudgeIn, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    _require_write(principal)
    try:
        data = body.model_dump() if hasattr(body, "model_dump") else body.dict()
        judge_supply(db, sid, data.get("lines") or [], user=principal.username)
        db.commit()
        row, lines = get_supply(db, sid)
        return supply_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/orders/{sid}/post-pass")
def api_post_pass(sid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    _require_write(principal)
    try:
        result = post_supply_pass(db, sid, user=principal.username)
        db.commit()
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/orders/{sid}/post-pass/reverse")
def api_reverse_post_pass(sid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    _require_write(principal)
    try:
        reverse_supply_pass(db, sid, user=principal.username)
        db.commit()
        row, lines = get_supply(db, sid)
        return supply_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/orders/{sid}/return")
def api_return(sid: int, body: ReturnIn = ReturnIn(), db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    _require_write(principal)
    try:
        ret = confirm_supply_return(db, sid, user=principal.username, remark=body.remark or "")
        db.commit()
        return {
            "id": ret.id,
            "return_no": ret.return_no,
            "cs_no": ret.cs_no,
            "total_qty": ret.total_qty,
            "status": ret.status,
        }
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/returns/{rid}/reverse")
def api_reverse_return(rid: int, db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    _require_write(principal)
    try:
        ret = reverse_supply_return(db, rid, user=principal.username)
        db.commit()
        return {
            "id": ret.id,
            "return_no": ret.return_no,
            "cs_no": ret.cs_no,
            "total_qty": ret.total_qty,
            "status": ret.status,
        }
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
