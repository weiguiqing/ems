"""业务对象智能 API：待办台 / 订单报警 / 加工单催办。"""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from intelligence_service import (
    evaluate_production_order,
    evaluate_production_orders_batch,
    evaluate_sales_order,
    evaluate_sales_orders_batch,
    list_smart_todos,
    mo_shortage_detail,
)
from intelligence_kpi import build_kpi_weekly
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/intelligence",
    tags=["intelligence"],
    dependencies=[Depends(require_system_auth)],
)

class SoIntelBatchIn(BaseModel):
    ids: List[int] = Field(default_factory=list, max_length=100)


class MoIntelBatchIn(BaseModel):
    ids: List[int] = Field(default_factory=list, max_length=40)


@router.get("/todos")
def api_todos(
    limit: int = Query(20, ge=1, le=100),
    light: bool = Query(True, description="首页轻量：缩小扫描、跳过齐套重算"),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    return list_smart_todos(db, limit=limit, light=light)


@router.post("/sales-orders/batch")
def api_so_intel_batch(
    body: SoIntelBatchIn,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    ids = [int(x) for x in (body.ids or []) if x][:100]
    return {"items": evaluate_sales_orders_batch(db, ids)}


@router.post("/production-orders/batch")
def api_mo_intel_batch(
    body: MoIntelBatchIn,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    ids = [int(x) for x in (body.ids or []) if x][:40]
    return {"items": evaluate_production_orders_batch(db, ids, include_station=False, max_n=40)}


@router.get("/production-orders/{mo_id}/shortage")
def api_mo_shortage(
    mo_id: int,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return mo_shortage_detail(db, mo_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/kpi-weekly")
def api_kpi_weekly(
    persist: bool = Query(False, description="是否写入 _docs/ai_phase1 周报文件"),
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    """周报推送：返回本周指标快照；persist=1 时同时落盘 md/json。"""
    return build_kpi_weekly(db, persist=bool(persist))


@router.get("/sales-orders/{so_id}")
def api_so_intel(
    so_id: int,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return evaluate_sales_order(db, so_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/production-orders/{mo_id}")
def api_mo_intel(
    mo_id: int,
    db: Session = Depends(get_db),
    _: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return evaluate_production_order(db, mo_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
