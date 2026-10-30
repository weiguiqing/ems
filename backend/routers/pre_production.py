"""预生产计划 API"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from pre_production_service import (
    check_so_readiness,
    create_from_so,
    get_plan,
    list_plans,
    plan_to_dict,
    set_plan_status,
)
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/pre-production",
    tags=["pre-production"],
    dependencies=[Depends(require_system_auth)],
)

WRITE_ROLES = frozenset({"admin", "pmc", "planner", "sales", "production"})


def _require_write(principal: AuthPrincipal) -> None:
    if principal.role not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="无预生产计划权限")


class CreateFromSoIn(BaseModel):
    so_id: Optional[int] = None
    so_no: str = ""
    remark: str = ""


class StatusIn(BaseModel):
    status: str


@router.get("/readiness")
def api_readiness(
    so_no: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return check_so_readiness(db, so_no)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/plans")
def api_list(
    q: str = "",
    so_no: str = "",
    status: str = "",
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    rows = list_plans(db, q=q, so_no=so_no, status=status)
    items = []
    for r in rows:
        _, lines = get_plan(db, r.id)
        items.append(plan_to_dict(r, lines))
    return {"items": items}


@router.post("/plans/from-so")
def api_create_from_so(
    body: CreateFromSoIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal)
    try:
        row = create_from_so(
            db,
            so_id=body.so_id,
            so_no=body.so_no,
            user=principal.username,
            remark=body.remark,
        )
        db.commit()
        row, lines = get_plan(db, row.id)
        return plan_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/plans/{pid}")
def api_get(pid: int, db: Session = Depends(get_db), _: AuthPrincipal = Depends(require_system_auth)):
    try:
        row, lines = get_plan(db, pid)
        return plan_to_dict(row, lines)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/plans/{pid}/status")
def api_status(
    pid: int,
    body: StatusIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_write(principal)
    try:
        set_plan_status(db, pid, body.status)
        db.commit()
        row, lines = get_plan(db, pid)
        return plan_to_dict(row, lines)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
