"""ATE 机台直推接口：不依赖共享盘，用 gate key 鉴权。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ate_sync import ingest_ate_machine_push
from config import load_config
from database import get_db

router = APIRouter(prefix="/api/ate-machine", tags=["ate-machine"])


def _require_ate_gate(x_ate_gate_key: Optional[str] = Header(None, alias="X-ATE-Gate-Key")) -> str:
    cfg = (load_config().get("ate") or {})
    expected = (cfg.get("gate_api_key") or "").strip()
    if not expected or expected in ("CHANGE_ME", "CHANGE_ME_ATE_GATE_KEY"):
        raise HTTPException(status_code=503, detail="ATE gate_api_key 未配置")
    got = (x_ate_gate_key or "").strip()
    if not got or got != expected:
        raise HTTPException(status_code=401, detail="gate key 无效")
    return got


@router.get("/ping")
def ping(_: str = Depends(_require_ate_gate)):
    return {"ok": True, "service": "ate-machine"}


@router.post("/push")
async def push_ate_file(
    file: UploadFile = File(...),
    machine_id: str = Form(...),
    rel_path: str = Form(""),
    file_mtime: Optional[float] = Form(None),
    db: Session = Depends(get_db),
    _: str = Depends(_require_ate_gate),
):
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="空文件")
    name = (file.filename or rel_path or "ate.bin").strip()
    lower = name.lower()
    if not (lower.endswith(".txt") or lower.endswith(".xlsx") or lower.endswith(".xlsm")):
        raise HTTPException(status_code=400, detail="仅支持 txt/xlsx/xlsm")
    try:
        result = ingest_ate_machine_push(
            db,
            raw,
            filename=name,
            machine_id=machine_id,
            rel_path=rel_path or name,
            file_mtime=file_mtime,
        )
        db.commit()
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"入库失败: {e}") from e
