"""装箱标签打印队列：按本机工位号分流，各电脑只打自己的任务。"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()
_QUEUE_PATH = Path(__file__).resolve().parent / "data" / "box_label_print_queue.json"
_MAX_KEEP = 200


def _ensure() -> None:
    _QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not _QUEUE_PATH.exists():
        _QUEUE_PATH.write_text("[]", encoding="utf-8")


def _read() -> list[dict[str, Any]]:
    _ensure()
    try:
        data = json.loads(_QUEUE_PATH.read_text(encoding="utf-8") or "[]")
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write(rows: list[dict[str, Any]]) -> None:
    _ensure()
    _QUEUE_PATH.write_text(json.dumps(rows[-_MAX_KEEP:], ensure_ascii=False, indent=2), encoding="utf-8")


def _norm_station(station_id: str | None) -> str:
    """统一工位号：只要登录账号。兼容误填「姓名 (账号)」→ 取括号内账号。"""
    import re

    s = (station_id or "").strip()
    if not s:
        return ""
    m = re.search(r"\(([^()]*)\)\s*$", s)
    if m and m.group(1).strip():
        s = m.group(1).strip()
    return s[:64]


def enqueue_box_label_print(
    box_no: str,
    reason: str = "seal",
    station_id: str = "",
) -> dict[str, Any]:
    no = (box_no or "").strip()
    if not no:
        raise ValueError("缺少箱号")
    sid = _norm_station(station_id)
    now = time.time()
    with _LOCK:
        rows = _read()
        # 同一箱 pending 不重复入队；若带来工位号则补写/覆盖，避免后端无工位入队后串台
        for r in rows:
            if r.get("box_no") == no and r.get("status") == "pending":
                if sid and _norm_station(r.get("station_id")) != sid:
                    r["station_id"] = sid
                    r["updated_at"] = now
                    _write(rows)
                return r
        job = {
            "id": uuid.uuid4().hex[:12],
            "box_no": no,
            "reason": (reason or "seal").strip() or "seal",
            "station_id": sid,
            "status": "pending",
            "created_at": now,
            "updated_at": now,
        }
        rows.append(job)
        _write(rows)
        return job


def list_pending(limit: int = 20, station_id: str | None = None) -> list[dict[str, Any]]:
    """按工位过滤。

    - 传入 station_id：只返回该工位任务（各电脑互不抢）
    - 不传：仅返回未标工位的旧任务（兼容单机旧助手）；已标工位的不混入
    """
    lim = max(1, min(100, int(limit or 20)))
    want = _norm_station(station_id)
    with _LOCK:
        rows = [r for r in _read() if r.get("status") == "pending"]
        if want:
            rows = [r for r in rows if _norm_station(r.get("station_id")) == want]
        else:
            rows = [r for r in rows if not _norm_station(r.get("station_id"))]
        rows.sort(key=lambda x: float(x.get("created_at") or 0))
        return rows[:lim]


def cancel_pending_box(box_no: str, *, detail: str = "cancelled") -> dict[str, Any]:
    """取消某箱号全部待打任务（本机已静默打出时用，避免助手再打一遍）。"""
    no = (box_no or "").strip()
    if not no:
        return {"cancelled": 0}
    now = time.time()
    note = (detail or "cancelled")[:500]
    with _LOCK:
        rows = _read()
        n = 0
        for r in rows:
            if r.get("box_no") == no and r.get("status") == "pending":
                r["status"] = "cancelled"
                r["detail"] = note
                r["updated_at"] = now
                n += 1
        if n:
            _write(rows)
        return {"cancelled": n, "box_no": no}


def pending_for_box(box_no: str, station_id: str = "") -> dict[str, Any] | None:
    """查某箱是否仍待打（可选按工位）。"""
    no = (box_no or "").strip()
    if not no:
        return None
    want = _norm_station(station_id)
    with _LOCK:
        for r in _read():
            if r.get("box_no") != no or r.get("status") != "pending":
                continue
            if want and _norm_station(r.get("station_id")) != want:
                continue
            return r
        return None


def clear_pending(*, detail: str = "cleared", station_id: str | None = None) -> dict[str, Any]:
    """作废待打任务。传入 station_id 时只清本工位。"""
    now = time.time()
    note = (detail or "cleared")[:500]
    want = _norm_station(station_id)
    with _LOCK:
        rows = _read()
        n = 0
        for r in rows:
            if r.get("status") != "pending":
                continue
            if want and _norm_station(r.get("station_id")) != want:
                continue
            if not want and _norm_station(r.get("station_id")):
                # 不传工位时只清无工位旧任务，避免误清其它电脑
                continue
            r["status"] = "cancelled"
            r["detail"] = note
            r["updated_at"] = now
            n += 1
        if n:
            _write(rows)
        pending = len([r for r in rows if r.get("status") == "pending"])
        if want:
            pending = len(
                [
                    r
                    for r in rows
                    if r.get("status") == "pending" and _norm_station(r.get("station_id")) == want
                ]
            )
        return {"cleared": n, "pending": pending}


def ack_job(job_id: str, *, ok: bool = True, detail: str = "") -> dict[str, Any]:
    jid = (job_id or "").strip()
    if not jid:
        raise ValueError("缺少任务 id")
    with _LOCK:
        rows = _read()
        hit = None
        for r in rows:
            if str(r.get("id")) == jid:
                r["status"] = "done" if ok else "error"
                r["detail"] = (detail or "")[:500]
                r["updated_at"] = time.time()
                hit = r
                break
        if not hit:
            raise ValueError("任务不存在")
        _write(rows)
        return hit
