"""PMC 智能体 API：确认后订单看板 + 代执行下一步。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from pmc_agent_service import agent_act, agent_run, list_pmc_board
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/pmc-agent",
    tags=["pmc-agent"],
    dependencies=[Depends(require_system_auth)],
)


class ActBody(BaseModel):
    step: str = Field("", description="空则执行当前建议的可执行下一步")


@router.get("/board")
def api_pmc_board(
    q: str = Query(""),
    status: str = Query(""),
    limit: int = Query(40, ge=1, le=100),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return list_pmc_board(db, q=q, status=status, limit=limit)


@router.post("/orders/{so_id}/act")
def api_pmc_act(
    so_id: int,
    body: ActBody | None = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return agent_act(
            db,
            so_id,
            user=(getattr(principal, "username", None) or "pmc-agent"),
            step=(body.step if body else "") or "",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/orders/{so_id}/run")
def api_pmc_run(
    so_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """连续推进到人工卡点。"""
    try:
        return agent_run(
            db,
            so_id,
            user=(getattr(principal, "username", None) or "pmc-agent"),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
