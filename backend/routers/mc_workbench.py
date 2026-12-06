"""MC 工作台 API：欠料通知列表 / 明细 / 跟进 / 关闭。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from mc_workbench_service import (
    CLOSE_REASONS,
    get_notice_detail,
    list_notices,
    update_notice,
    workbench_kpi,
)
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(prefix="/api/mc-workbench", tags=["mc-workbench"], dependencies=[Depends(require_system_auth)])


def _require_mc(principal: AuthPrincipal) -> None:
    if principal.role in ("admin", "planner", "pmc", "purchasing", "warehouse"):
        return
    if principal.has_page(
        "plan-mc-workbench",
        "prd-kit",
        "plan-mc-kitting",
        "plan-pmc-schedule",
        "plan-pmc-pool",
        "prd-plan",
    ):
        return
    raise HTTPException(status_code=403, detail="无 MC 工作台权限")


def _op(principal: AuthPrincipal) -> str:
    return principal.display_name or principal.username or ""


class NoticePatchIn(BaseModel):
    status: str = Field(..., description="open / following / closed")
    note: str = ""
    close_reason: str = ""


@router.get("/meta")
def meta(principal: AuthPrincipal = Depends(require_system_auth)):
    _require_mc(principal)
    return {"close_reasons": list(CLOSE_REASONS)}


@router.get("/kpi")
def kpi(db: Session = Depends(get_db), principal: AuthPrincipal = Depends(require_system_auth)):
    _require_mc(principal)
    return workbench_kpi(db)


@router.get("/notices")
def notices(
    status: str = Query(""),
    q: str = Query(""),
    overdue_only: bool = Query(False),
    warehouse_ready_only: bool = Query(False),
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_mc(principal)
    return list_notices(
        db,
        status=status,
        q=q,
        overdue_only=overdue_only,
        warehouse_ready_only=warehouse_ready_only,
        limit=limit,
    )


@router.get("/notices/{notice_id}")
def notice_detail(
    notice_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_mc(principal)
    try:
        return get_notice_detail(db, notice_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.patch("/notices/{notice_id}")
def patch_notice(
    notice_id: int,
    body: NoticePatchIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    _require_mc(principal)
    try:
        row = update_notice(
            db,
            notice_id,
            status=body.status,
            note=body.note or "",
            close_reason=body.close_reason or "",
            operator=_op(principal),
        )
        db.commit()
        return row
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception:
        db.rollback()
        raise
