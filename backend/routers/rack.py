"""智能料架打通：探测服务、单储位点灯、灯珠测试。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from rack_client import light_cell, probe_rack, rack_settings, rack_test
from system_auth import AuthPrincipal, require_admin

router = APIRouter(prefix="/api/rack", tags=["rack"], dependencies=[Depends(require_admin)])


class LightIn(BaseModel):
    cell_id: str = Field(..., min_length=1, max_length=32)
    led_color: int = Field(2, ge=0, le=7)
    is_blink: bool = False
    turn_on_time: int = Field(5, ge=0, le=3600)


class TestIn(BaseModel):
    id: str = Field(..., min_length=1, max_length=32)
    test_mode: int = 1


@router.get("/status")
def api_rack_status(_: AuthPrincipal = Depends(require_admin)):
    settings = rack_settings()
    probed = probe_rack()
    return {**probed, "user_id": settings["user_id"], "client_id": settings["client_id"]}


@router.post("/light")
def api_rack_light(body: LightIn, principal: AuthPrincipal = Depends(require_admin)):
    try:
        return light_cell(
            cell_id=body.cell_id,
            led_color=body.led_color,
            is_blink=body.is_blink,
            turn_on_time=body.turn_on_time,
            user=principal.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/test")
def api_rack_test(body: TestIn, _: AuthPrincipal = Depends(require_admin)):
    try:
        return rack_test(rack_or_cell_id=body.id, test_mode=body.test_mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
