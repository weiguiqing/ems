"""工程标准工时 API"""
from __future__ import annotations

from typing import Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from std_work_hour_service import (
    delete_std_work_hour,
    export_std_work_hours_xlsx,
    get_std_work_hour,
    list_std_work_hours,
    lookup_for_pmc,
    save_image,
    sync_from_share,
    upsert_manual,
)
from system_auth import AuthPrincipal, require_system_auth

router = APIRouter(
    prefix="/api/engineering/std-work-hours",
    tags=["std-work-hours"],
    dependencies=[Depends(require_system_auth)],
)


class StdWorkHourIn(BaseModel):
    id: Optional[int] = None
    customer_code: str = Field(..., min_length=1)
    model_name: str = Field(..., min_length=1)
    plugin_heads: Optional[float] = None
    qc_heads: Optional[float] = None
    oven_heads: Optional[float] = None
    std_seconds: Optional[float] = None
    post_solder_heads: Optional[float] = None
    upc_per_hour: Optional[float] = None
    total_heads: Optional[float] = None
    line_body: str = ""
    solder_paste_g: Optional[float] = None
    remark: str = ""
    source_file: str = "manual"


@router.get("")
@router.get("/")
def api_list(
    q: str = "",
    customer_code: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return list_std_work_hours(db, q=q, customer_code=customer_code, page=page, page_size=page_size)


@router.get("/lookup")
def api_lookup(
    material_code: str = Query(..., min_length=1),
    customer_code: str = "",
    db: Session = Depends(get_db),
):
    """PMC 排线：机型 → 标产/人数。"""
    return lookup_for_pmc(db, material_code=material_code, customer_code=customer_code)


@router.get("/export")
def api_export(
    q: str = "",
    customer_code: str = "",
    db: Session = Depends(get_db),
):
    raw = export_std_work_hours_xlsx(db, q=q, customer_code=customer_code)
    fname = "标准工时.xlsx"
    return Response(
        content=raw,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"},
    )


@router.get("/{row_id}")
def api_get(row_id: int, db: Session = Depends(get_db)):
    item = get_std_work_hour(db, row_id)
    if not item:
        raise HTTPException(status_code=404, detail="记录不存在")
    return item


@router.post("")
@router.post("/")
def api_upsert(
    body: StdWorkHourIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return upsert_manual(db, payload=body.model_dump(), operator=principal.username or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/{row_id}")
def api_delete(
    row_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        delete_std_work_hour(db, row_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True}


@router.post("/{row_id}/image")
async def api_upload_image(
    row_id: int,
    side: str = Form("t"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    data = await file.read()
    try:
        return save_image(
            db,
            row_id=row_id,
            side=side,
            filename=file.filename or "img.png",
            data=data,
            operator=principal.username or "",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/sync")
def api_sync(
    force_all: bool = False,
    customers: str = "",
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return sync_from_share(
            db,
            force_all=force_all,
            only_customers=customers,
            operator=principal.username or "",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
