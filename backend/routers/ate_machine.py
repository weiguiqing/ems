"""ATE 机台直推接口：不依赖共享盘，用 gate key 鉴权。"""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ate_sync import ingest_ate_machine_push
from config import load_config
from database import get_db

logger = logging.getLogger(__name__)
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
    if not (
        lower.endswith(".txt")
        or lower.endswith(".csv")
        or lower.endswith(".xlsx")
        or lower.endswith(".xlsm")
        or lower.endswith(".xls")
    ):
        raise HTTPException(status_code=400, detail="仅支持 txt/csv/xlsx/xlsm/xls")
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
    except IntegrityError as e:
        # 并发双推同条码：回滚后按更新路径再试一次，避免机台看到 500 狂重试
        db.rollback()
        logger.warning(
            "ATE push unique conflict machine=%s file=%s: %s",
            machine_id,
            name,
            e,
        )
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
        except Exception as e2:
            db.rollback()
            logger.exception(
                "ATE push retry after IntegrityError failed machine=%s file=%s",
                machine_id,
                name,
            )
            raise HTTPException(status_code=500, detail=f"入库失败: {e2}") from e2
    except Exception as e:
        db.rollback()
        msg = str(e)
        # 解析类错误按坏文件处理，避免机台刷屏看到「服务暂时不可用」
        low = msg.lower()
        if any(
            x in low
            for x in (
                "unsupported format",
                "corrupt file",
                "expected bof",
                "no valid workbook",
                "not a zip",
                "xlrd",
                "openpyxl",
            )
        ):
            raise HTTPException(status_code=400, detail=f"无法解析报告: {msg}") from e
        logger.exception("ATE push ingest failed machine=%s file=%s", machine_id, name)
        raise HTTPException(status_code=500, detail=f"入库失败: {msg}") from e
