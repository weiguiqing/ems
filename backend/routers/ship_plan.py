"""PMC 发货计划 API。"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from ship_plan_service import (
    confirm_ship_day,
    create_plan,
    delete_plan,
    get_confirmed_plan_filter,
    get_plan,
    list_plans,
    list_ready_pool,
    list_ship_board,
    plan_to_dict,
    set_plan_status,
    set_ship_day_qty,
)
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/ship-plans",
    tags=["ship-plans"],
    dependencies=[Depends(require_system_auth)],
)


def _require_pmc(principal: AuthPrincipal) -> None:
    if principal.role in ("admin", "planner", "pmc", "warehouse"):
        return
    if principal.has_page(
        "plan-ship-plan",
        "plan-pmc-schedule",
        "plan-pmc-pool",
        "prd-in-board",
        "prd-in-finished",
        "ship-issue",
        "warehouse-finished",
    ):
        return
    raise HTTPException(status_code=403, detail="无发货计划权限")


def _op(principal: AuthPrincipal) -> str:
    return (principal.display_name or principal.username or "").strip()


class PlanLineIn(BaseModel):
    line_key: str
    plan_qty: Optional[float] = None
    remark: str = ""


class CreatePlanIn(BaseModel):
    plan_date: str = Field(..., description="计划发货日期 YYYY-MM-DD")
    lines: list[PlanLineIn]
    customer_id: str = ""
    customer_name: str = ""
    category: str = ""
    remark: str = ""


class StatusIn(BaseModel):
    status: str


class ShipDayQtyIn(BaseModel):
    line_key: str
    plan_date: str = Field(..., description="YYYY-MM-DD")
    qty: float = 0
    remark: str = ""


class ConfirmDayIn(BaseModel):
    plan_date: str = Field(..., description="YYYY-MM-DD")


@router.get("")
def api_list_plans(
    status: str = Query("all"),
    customer_id: str = Query(""),
    q: str = Query(""),
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_pmc(principal)
    return {"items": list_plans(db, status=status, customer_id=customer_id, keyword=q, limit=limit)}


@router.get("/ready")
def api_ready_pool(
    customer_id: str = Query(""),
    category: str = Query(""),
    q: str = Query(""),
    limit: int = Query(500, ge=1, le=2000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_pmc(principal)
    return {
        "items": list_ready_pool(
            db, customer_id=customer_id, category=category, keyword=q, limit=limit
        )
    }


@router.get("/board")
def api_ship_board(
    from_date: str = Query("", description="起始日 YYYY-MM-DD，默认今天"),
    days: int = Query(7, ge=1, le=31),
    category: str = Query(""),
    q: str = Query(""),
    limit: int = Query(800, ge=1, le=2000),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """发货日排看板。"""
    _require_pmc(principal)
    return list_ship_board(
        db,
        from_date=from_date or None,
        days=days,
        category=category,
        keyword=q,
        limit=limit,
    )


@router.post("/day-qty")
def api_set_day_qty(
    body: ShipDayQtyIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """按天改发货数量（即时保存）。"""
    _require_pmc(principal)
    try:
        data = set_ship_day_qty(
            db,
            line_key=body.line_key,
            plan_date=body.plan_date,
            qty=body.qty,
            remark=body.remark,
            created_by=_op(principal),
        )
        db.commit()
        return data
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/confirm-day")
def api_confirm_day(
    body: ConfirmDayIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """确认某日全部草稿计划。"""
    _require_pmc(principal)
    try:
        data = confirm_ship_day(db, plan_date=body.plan_date, operator=_op(principal))
        db.commit()
        return data
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{plan_id}")
def api_get_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_pmc(principal)
    try:
        plan, lines = get_plan(db, plan_id)
        return plan_to_dict(plan, lines)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{plan_id}/ship-filter")
def api_ship_filter(
    plan_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """出货仓按计划过滤用。"""
    _require_pmc(principal)
    try:
        return get_confirmed_plan_filter(db, plan_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("")
def api_create_plan(
    body: CreatePlanIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_pmc(principal)
    try:
        data = create_plan(
            db,
            plan_date=body.plan_date,
            lines=[x.model_dump() for x in body.lines],
            customer_id=body.customer_id,
            customer_name=body.customer_name,
            category=body.category,
            remark=body.remark,
            created_by=_op(principal),
        )
        db.commit()
        return data
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{plan_id}/status")
def api_set_status(
    plan_id: int,
    body: StatusIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_pmc(principal)
    try:
        data = set_plan_status(db, plan_id, body.status, operator=_op(principal))
        db.commit()
        return data
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{plan_id}")
def api_delete_plan(
    plan_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_pmc(principal)
    try:
        data = delete_plan(db, plan_id)
        db.commit()
        return data
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
