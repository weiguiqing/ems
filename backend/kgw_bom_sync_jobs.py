"""库管王 BOM 手动同步：后台任务 + 文件状态（多 worker 可查进度）。"""
from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_JOBS_DIR = Path(__file__).resolve().parent / "runtime" / "kgw_bom_sync_jobs"
_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _job_path(job_id: str) -> Path:
    safe = "".join(c for c in (job_id or "") if c.isalnum() or c in "-_")[:64]
    return _JOBS_DIR / f"{safe}.json"


def _write(job_id: str, payload: dict[str, Any]) -> None:
    _JOBS_DIR.mkdir(parents=True, exist_ok=True)
    path = _job_path(job_id)
    tmp = path.with_suffix(".tmp")
    data = dict(payload)
    data["job_id"] = job_id
    data["updated_at"] = _now()
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def get_job(job_id: str) -> dict[str, Any] | None:
    path = _job_path(job_id)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def find_running_job() -> dict[str, Any] | None:
    if not _JOBS_DIR.is_dir():
        return None
    newest: dict[str, Any] | None = None
    for p in _JOBS_DIR.glob("*.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if (data.get("status") or "") != "running":
            continue
        if newest is None or str(data.get("updated_at") or "") > str(newest.get("updated_at") or ""):
            newest = data
    return newest


def start_bom_sync_job(*, with_details: bool = True, max_pages: int = 0) -> dict[str, Any]:
    """启动后台同步；若已有 running 任务则直接返回该任务。"""
    with _LOCK:
        running = find_running_job()
        if running:
            return running
        job_id = uuid.uuid4().hex[:16]
        seed = {
            "status": "running",
            "message": "BOM 同步已启动，请稍候…",
            "with_details": bool(with_details),
            "max_pages": int(max_pages or 0),
            "started_at": _now(),
            "boms": None,
            "backfill": None,
            "error": "",
        }
        _write(job_id, seed)
        th = threading.Thread(
            target=_run_job,
            kwargs={"job_id": job_id, "with_details": bool(with_details), "max_pages": int(max_pages or 0)},
            name=f"kgw-bom-sync-{job_id}",
            daemon=True,
        )
        th.start()
        return get_job(job_id) or {**seed, "job_id": job_id}


def _run_job(*, job_id: str, with_details: bool, max_pages: int) -> None:
    from database import SessionLocal
    from kuguanwang_client import KuguanwangClient
    from kuguanwang_master_sync import sync_boms
    from kuguanwang_sales_sync import backfill_bom_customers_from_sales

    db = SessionLocal()
    try:
        client = KuguanwangClient(timeout=90)
        if not client.token:
            raise ValueError("缺少库管王 Token：请配置 KUGUANWANG_TOKEN 或 data/kuguanwang_token.txt")
        _write(
            job_id,
            {
                "status": "running",
                "message": "正在从库管王拉取 BOM…",
                "with_details": with_details,
                "max_pages": max_pages,
                "started_at": (get_job(job_id) or {}).get("started_at") or _now(),
            },
        )
        boms = sync_boms(db, client, max_pages=max_pages, with_details=with_details)
        db.commit()
        try:
            backfill = backfill_bom_customers_from_sales(db)
            db.commit()
        except Exception:
            db.rollback()
            backfill = {"skipped": 1}
        msg = (
            f"同步完成：拉取 {boms.get('fetched', 0)}，"
            f"新增 {boms.get('created', 0)}，更新 {boms.get('updated', 0)}，"
            f"明细行 {boms.get('detail_lines', 0)}"
        )
        _write(
            job_id,
            {
                "status": "done",
                "message": msg,
                "with_details": with_details,
                "max_pages": max_pages,
                "started_at": (get_job(job_id) or {}).get("started_at") or _now(),
                "finished_at": _now(),
                "ok": True,
                "boms": boms,
                "backfill": backfill,
                "error": "",
            },
        )
    except Exception as exc:
        logger.exception("kgw bom sync job %s failed", job_id)
        try:
            db.rollback()
        except Exception:
            pass
        _write(
            job_id,
            {
                "status": "failed",
                "message": str(exc) or "同步失败",
                "with_details": with_details,
                "max_pages": max_pages,
                "started_at": (get_job(job_id) or {}).get("started_at") or _now(),
                "finished_at": _now(),
                "ok": False,
                "boms": None,
                "backfill": None,
                "error": str(exc),
            },
        )
    finally:
        try:
            db.close()
        except Exception:
            pass
