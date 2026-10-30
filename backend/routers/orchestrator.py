"""订单主智能体 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from agent_orchestrator_service import list_handoffs, list_orchestrator_board, sync_ownership_handoff
from database import get_db
from pmc_agent_service import agent_run
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/orchestrator",
    tags=["orchestrator"],
    dependencies=[Depends(require_system_auth)],
)


@router.get("/board")
def api_orchestrator_board(
    q: str = Query(""),
    owner: str = Query("", description="按责任筛选：sales/pmc/production/warehouse/finance(人工)/human"),
    limit: int = Query(40, ge=1, le=100),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return list_orchestrator_board(db, q=q, owner=owner, limit=limit)


@router.get("/handoffs")
def api_handoffs(
    so_id: int = Query(0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return list_handoffs(db, so_id=so_id, limit=limit)


@router.post("/orders/{so_id}/sync")
def api_sync_ownership(
    so_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """刷新本单责任岗并写入 handoff。"""
    try:
        return sync_ownership_handoff(
            db,
            so_id,
            from_agent="orchestrator",
            user=getattr(principal, "username", None) or "orchestrator",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/orders/{so_id}/dispatch-pmc")
def api_dispatch_pmc(
    so_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """主智能体把计划主链交给 PMC 连续推进，结束后写 handoff。"""
    try:
        return agent_run(
            db,
            so_id,
            user=getattr(principal, "username", None) or "orchestrator",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
