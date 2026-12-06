"""工程作业指导书 API"""
from __future__ import annotations

from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from system_auth import AuthPrincipal, require_system_auth
from work_instruction_service import (
    ai_fill_step_texts,
    create_doc,
    delete_doc,
    delete_step,
    export_doc_xlsx,
    generate_draft_steps,
    get_doc,
    list_docs,
    save_step_image,
    save_video,
    update_doc,
    upsert_step,
)

router = APIRouter(
    prefix="/api/engineering/work-instructions",
    tags=["work-instructions"],
    dependencies=[Depends(require_system_auth)],
)


class DocIn(BaseModel):
    title: str = ""
    customer_code: str = ""
    model_name: str = ""
    process_name: str = ""
    remark: str = ""
    status: Optional[str] = None


class StepIn(BaseModel):
    id: Optional[int] = None
    step_no: Optional[int] = None
    start_sec: Optional[float] = None
    end_sec: Optional[float] = None
    step_label: str = ""
    step_desc: str = ""
    key_action: str = ""
    remark: str = ""


class GenerateIn(BaseModel):
    step_count: int = Field(6, ge=2, le=40)


@router.get("")
@router.get("/")
def api_list(
    q: str = "",
    customer_code: str = "",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return list_docs(db, q=q, customer_code=customer_code, page=page, page_size=page_size)


@router.post("")
@router.post("/")
def api_create(
    body: DocIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return create_doc(db, body.model_dump(), operator=principal.username or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/{doc_id}")
def api_get(doc_id: int, db: Session = Depends(get_db)):
    item = get_doc(db, doc_id)
    if not item:
        raise HTTPException(status_code=404, detail="指导书不存在")
    return item


@router.put("/{doc_id}")
def api_update(
    doc_id: int,
    body: DocIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return update_doc(db, doc_id, body.model_dump(exclude_unset=True), operator=principal.username or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/{doc_id}")
def api_delete(
    doc_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        delete_doc(db, doc_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True}


@router.post("/{doc_id}/video")
async def api_upload_video(
    doc_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    data = await file.read()
    try:
        return save_video(
            db,
            doc_id,
            filename=file.filename or "video.mp4",
            data=data,
            operator=principal.username or "",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/{doc_id}/generate")
def api_generate(
    doc_id: int,
    body: GenerateIn | None = None,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    n = body.step_count if body else 6
    try:
        return generate_draft_steps(db, doc_id, step_count=n, operator=principal.username or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/{doc_id}/ai-fill")
def api_ai_fill(
    doc_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    """根据关键帧自动填写步骤标签/说明。"""
    try:
        return ai_fill_step_texts(db, doc_id, operator=principal.username or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.post("/{doc_id}/steps")
def api_upsert_step(
    doc_id: int,
    body: StepIn,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return upsert_step(db, doc_id, body.model_dump(), operator=principal.username or "")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/{doc_id}/steps/{step_id}")
def api_delete_step(
    doc_id: int,
    step_id: int,
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    try:
        return delete_step(db, doc_id, step_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/{doc_id}/steps/{step_id}/image")
async def api_step_image(
    doc_id: int,
    step_id: int,
    side: str = Form("start"),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    principal: AuthPrincipal = Depends(require_system_auth),
):
    data = await file.read()
    try:
        return save_step_image(
            db,
            doc_id,
            step_id,
            side=side,
            filename=file.filename or "img.jpg",
            data=data,
            operator=principal.username or "",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/{doc_id}/export")
def api_export(doc_id: int, db: Session = Depends(get_db)):
    try:
        raw = export_doc_xlsx(db, doc_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    item = get_doc(db, doc_id) or {}
    fname = f"{(item.get('title') or '作业指导书')[:40]}.xlsx"
    return Response(
        content=raw,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"},
    )
