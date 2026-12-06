"""PMC 订单清尾 API。"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from pmc_clearance_service import (
    CLEARANCE_DEFAULT_DAYS,
    CLEARANCE_MAX_ROUNDS,
    get_item,
    list_archive,
    list_items,
    process_overdues,
    refresh_clearance,
    reschedule_item,
    tick_clearance,
)
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/pmc-clearance",
    tags=["pmc-clearance"],
    dependencies=[Depends(require_system_auth)],
)


def _require_planner(principal: AuthPrincipal) -> None:
    if principal.role in ("admin", "planner", "pmc"):
        return
    if principal.has_page(
        "plan-pmc-clearance",
        "plan-pmc-schedule",
        "plan-pmc-pool",
        "prd-plan",
    ):
        return
    raise HTTPException(status_code=403, detail="无 PMC 清尾权限")


def _op(principal: AuthPrincipal) -> str:
    return principal.display_name or principal.username or ""


class RescheduleIn(BaseModel):
    due_at: str = Field(..., description="二次/三次清尾截止时间 YYYY-MM-DD 或带时分")
    owner_user: str = ""
    note: str = ""


class RefreshIn(BaseModel):
    purchase_no: str = ""
    so_id: int | None = None


def _parse_due(raw: str) -> datetime:
    text = (raw or "").strip().replace("T", " ")
    if not text:
        raise ValueError("请填写清尾截止时间")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text[:19], fmt)
            if fmt == "%Y-%m-%d":
                # 当天结束
                return dt.replace(hour=23, minute=59, second=59)
            return dt
        except ValueError:
            continue
    raise ValueError("截止时间格式无效，请用 YYYY-MM-DD")


@router.get("/meta")
def meta(principal: AuthPrincipal = Depends(require_system_auth)):
    _require_planner(principal)
    from pmc_clearance_service import CLEARANCE_WARN_HOURS

    return {
        "default_days": CLEARANCE_DEFAULT_DAYS,
        "max_rounds": CLEARANCE_MAX_ROUNDS,
        "warn_hours": CLEARANCE_WARN_HOURS,
        "overdue_labels": {1: "一次超期", 2: "二次超期", 3: "三次超期"},
        "sla_note": f"第一次清尾从下达起算，不超过 {CLEARANCE_DEFAULT_DAYS} 天；剩余≤{CLEARANCE_WARN_HOURS} 小时告警",
    }


@router.get("/items")
def items(
    status: str = Query("open"),
    overdue_min: int | None = Query(None),
    station: str = Query(""),
    owner: str = Query(""),
    q: str = Query(""),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    return list_items(
        db,
        status=status,
        overdue_min=overdue_min,
        station=station,
        owner=owner,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/items/{item_id}")
def item_detail(
    item_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    try:
        return get_item(db, item_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/items/{item_id}/reschedule")
def item_reschedule(
    item_id: int,
    body: RescheduleIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    try:
        due = _parse_due(body.due_at)
        row = reschedule_item(
            db,
            item_id,
            due_at=due,
            owner_user=body.owner_user,
            note=body.note,
            set_by=_op(principal),
        )
        db.commit()
        return get_item(db, int(row.id))
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/refresh")
def refresh(
    body: RefreshIn | None = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    body = body or RefreshIn()
    try:
        out = refresh_clearance(
            db,
            purchase_no=body.purchase_no,
            so_id=body.so_id,
        )
        overdue = process_overdues(db)
        db.commit()
        return {**out, **overdue}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/tick")
def tick(
    purchase_no: str = Query(""),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    try:
        return tick_clearance(db, purchase_no=purchase_no)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/archive")
def archive(
    q: str = Query(""),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_planner(principal)
    return list_archive(db, q=q, limit=limit, offset=offset)
