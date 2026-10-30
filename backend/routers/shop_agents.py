"""生产 / 仓管智能体 API（M2）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from production_agent_service import list_production_board, production_act
from purchase_agent_service import list_purchase_board
from quality_agent_service import list_quality_board
from system_auth import AuthPrincipal, require_system_auth
from warehouse_agent_service import list_warehouse_board

router = APIRouter(
    prefix="/api/shop-agents",
    tags=["shop-agents"],
    dependencies=[Depends(require_system_auth)],
)


class ProdActBody(BaseModel):
    action: str = Field(..., description="release_mo | create_issue_draft")


@router.get("/production/board")
def api_production_board(
    q: str = Query(""),
    limit: int = Query(40, ge=1, le=100),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return list_production_board(db, q=q, limit=limit)


@router.post("/production/mos/{mo_id}/act")
def api_production_act(
    mo_id: int,
    body: ProdActBody,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return production_act(
            db,
            mo_id,
            action=body.action,
            user=getattr(principal, "username", None) or "production-agent",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/purchase/board")
def api_purchase_board(
    q: str = Query(""),
    limit: int = Query(40, ge=1, le=100),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return list_purchase_board(db, q=q, limit=limit)


@router.get("/quality/board")
def api_quality_board(
    q: str = Query(""),
    limit: int = Query(40, ge=1, le=100),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return list_quality_board(db, q=q, limit=limit)


@router.get("/warehouse/board")
def api_warehouse_board(
    q: str = Query(""),
    limit: int = Query(40, ge=1, le=100),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return list_warehouse_board(db, q=q, limit=limit)
