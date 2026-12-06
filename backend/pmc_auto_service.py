"""生产指挥台自动处理：排序 → 锁料 → 下达（欠料可通知 MC）。"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import PmcAutoEvent, PmcScheduleTask
from pmc_command_service import ensure_so_line_locked, release_task
from shop_supplement_service import get_setting, set_setting

logger = logging.getLogger(__name__)

SETTING_KEY = "pmc_auto_processor"
OPERATOR = "系统自动"

PRIORITY_LABELS = {
    "due_date": "交期优先",
    "sort_order": "现有顺序",
    "kit_ready_first": "齐套优先再欠料",
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "enabled": False,
    # 欠料单默认不自动下达，须人工在指挥台确认（可勾选「欠料也可下」放开）
    "allow_shortage_release": False,
    "priority": "due_date",
    "tick_minutes": 3,
    "max_per_tick": 20,
    "stages": ["smt", "dip"],
    "resort_lines": True,
}


def _now() -> datetime:
    return datetime.utcnow()


def _dump(data: Any) -> str:
    try:
        return json.dumps(data, ensure_ascii=False, default=str)
    except Exception:
        return "{}"


def normalize_settings(raw: Any) -> dict[str, Any]:
    base = dict(DEFAULT_SETTINGS)
    if isinstance(raw, dict):
        base.update({k: v for k, v in raw.items() if k in DEFAULT_SETTINGS or k in ("updated_at", "updated_by")})
    pri = str(base.get("priority") or "due_date").strip()
    if pri not in PRIORITY_LABELS:
        pri = "due_date"
    base["priority"] = pri
    base["enabled"] = bool(base.get("enabled"))
    base["allow_shortage_release"] = bool(base.get("allow_shortage_release", False))
    base["resort_lines"] = bool(base.get("resort_lines", True))
    try:
        base["tick_minutes"] = max(1, min(60, int(base.get("tick_minutes") or 3)))
    except Exception:
        base["tick_minutes"] = 3
    try:
        base["max_per_tick"] = max(1, min(100, int(base.get("max_per_tick") or 20)))
    except Exception:
        base["max_per_tick"] = 20
    stages = base.get("stages") or ["smt", "dip"]
    if not isinstance(stages, list):
        stages = ["smt", "dip"]
    base["stages"] = [str(s).strip().lower() for s in stages if str(s).strip()]
    if not base["stages"]:
        base["stages"] = ["smt", "dip"]
    base["priority_label"] = PRIORITY_LABELS.get(pri, pri)
    return base


def get_auto_settings(db: Session) -> dict[str, Any]:
    return normalize_settings(get_setting(db, SETTING_KEY, DEFAULT_SETTINGS))


def save_auto_settings(db: Session, patch: dict[str, Any], *, user: str = "") -> dict[str, Any]:
    cur = get_auto_settings(db)
    for k in DEFAULT_SETTINGS:
        if k in patch:
            cur[k] = patch[k]
    cur = normalize_settings(cur)
    cur["updated_at"] = _now().isoformat(sep=" ", timespec="seconds")
    cur["updated_by"] = (user or "")[:64]
    set_setting(db, SETTING_KEY, {k: cur[k] for k in list(DEFAULT_SETTINGS) + ["updated_at", "updated_by"]}, user=user)
    return cur


def _add_event(
    db: Session,
    *,
    tick_id: str,
    action: str,
    status: str,
    message: str,
    task: Optional[PmcScheduleTask] = None,
    mo_no: str = "",
    detail: Any = None,
) -> PmcAutoEvent:
    row = PmcAutoEvent(
        status=status,
        action=action,
        tick_id=tick_id,
        task_id=int(task.id) if task else None,
        so_id=int(task.so_id) if task and task.so_id else None,
        so_line_id=int(task.so_line_id) if task and task.so_line_id else None,
        mo_no=(mo_no or (task.mo_no if task else "") or "")[:64],
        stage=(task.stage if task else "") or "",
        line_no=(task.line_no if task else "") or "",
        message=(message or "")[:512],
        detail_json=_dump(detail) if detail is not None else "",
        created_at=_now(),
    )
    db.add(row)
    db.flush()
    return row


def _event_dict(row: PmcAutoEvent) -> dict[str, Any]:
    return {
        "id": row.id,
        "status": row.status,
        "action": row.action,
        "tick_id": row.tick_id,
        "task_id": row.task_id,
        "so_id": row.so_id,
        "so_line_id": row.so_line_id,
        "mo_no": row.mo_no or "",
        "stage": row.stage or "",
        "line_no": row.line_no or "",
        "message": row.message or "",
        "detail_json": row.detail_json or "",
        "resolved_by": row.resolved_by or "",
        "resolved_at": row.resolved_at.isoformat(sep=" ", timespec="seconds") if row.resolved_at else "",
        "created_at": row.created_at.isoformat(sep=" ", timespec="seconds") if row.created_at else "",
    }


def list_auto_events(
    db: Session,
    *,
    status: str = "",
    limit: int = 100,
) -> dict[str, Any]:
    q = db.query(PmcAutoEvent)
    st = (status or "").strip().lower()
    if st == "exception":
        q = q.filter(PmcAutoEvent.status == "error")
    elif st == "open_exception":
        q = q.filter(PmcAutoEvent.status == "error")
    elif st in ("ok", "skip", "error", "resolved"):
        q = q.filter(PmcAutoEvent.status == st)
    lim = max(1, min(500, int(limit or 100)))
    rows = q.order_by(PmcAutoEvent.id.desc()).limit(lim).all()
    return {"items": [_event_dict(r) for r in rows], "total": len(rows)}


def resolve_exception(db: Session, event_id: int, *, operator: str = "", note: str = "") -> dict[str, Any]:
    row = db.query(PmcAutoEvent).filter(PmcAutoEvent.id == int(event_id)).first()
    if not row:
        raise ValueError("记录不存在")
    if row.status != "error":
        raise ValueError("仅异常记录可标记已处理")
    row.status = "resolved"
    row.resolved_by = (operator or "")[:64]
    row.resolved_at = _now()
    if note:
        row.message = f"{row.message}｜已处理：{note}"[:512]
    db.flush()
    return _event_dict(row)


def _due_key(due: str) -> str:
    d = (due or "").strip()[:10]
    return d if len(d) >= 10 else "9999-99-99"


def _is_shortage_lock(lock_info: dict | None) -> bool:
    lock = lock_info or {}
    if lock.get("partial"):
        return True
    st = str(lock.get("mc_kit_status") or "").strip().lower()
    if st in ("partial", "shortage", "short"):
        return True
    if int(lock.get("shortage_count") or lock.get("short_count") or 0) > 0:
        return True
    return False


def _blocked_task_ids(db: Session) -> set[int]:
    """未处理异常的任务本轮跳过，避免死循环狂刷。"""
    rows = (
        db.query(PmcAutoEvent.task_id)
        .filter(PmcAutoEvent.status == "error", PmcAutoEvent.task_id.isnot(None))
        .all()
    )
    return {int(r[0]) for r in rows if r[0]}


def _candidates(db: Session, stages: list[str]) -> list[PmcScheduleTask]:
    return (
        db.query(PmcScheduleTask)
        .filter(
            PmcScheduleTask.status == "scheduled",
            PmcScheduleTask.stage.in_(stages),
            PmcScheduleTask.line_no != "",
        )
        .all()
    )


def _sort_tasks(rows: list[PmcScheduleTask], priority: str) -> list[PmcScheduleTask]:
    if priority == "sort_order":
        return sorted(
            rows,
            key=lambda r: (
                (r.stage or ""),
                (r.line_no or ""),
                int(r.sort_order or 0),
                int(r.id or 0),
            ),
        )
    if priority == "kit_ready_first":
        # material_status: ready 优先，再交期
        rank = {"ready": 0, "partial": 1, "shortage": 2, "unbound": 3, "unknown": 4}
        return sorted(
            rows,
            key=lambda r: (
                (r.stage or ""),
                (r.line_no or ""),
                rank.get(str(r.material_status or "unknown"), 9),
                _due_key(r.due_date or ""),
                int(r.sort_order or 0),
                int(r.id or 0),
            ),
        )
    # due_date 默认
    return sorted(
        rows,
        key=lambda r: (
            (r.stage or ""),
            (r.line_no or ""),
            _due_key(r.due_date or ""),
            int(r.sort_order or 0),
            int(r.id or 0),
        ),
    )


def _resort_line_orders(db: Session, rows: list[PmcScheduleTask], tick_id: str) -> int:
    """按当前排序结果重写同线体 sort_order，保证占库顺序一致。"""
    changed = 0
    by_line: dict[tuple[str, str], list[PmcScheduleTask]] = {}
    for r in rows:
        key = ((r.stage or ""), (r.line_no or "").strip())
        by_line.setdefault(key, []).append(r)
    for group in by_line.values():
        for i, r in enumerate(group, start=1):
            if int(r.sort_order or 0) != i:
                r.sort_order = i
                r.updated_at = _now()
                r.updated_by = OPERATOR
                changed += 1
    if changed:
        _add_event(
            db,
            tick_id=tick_id,
            action="sort",
            status="ok",
            message=f"已按策略重排 {changed} 条任务顺序",
            detail={"changed": changed},
        )
    return changed


def run_auto_tick(
    db: Session,
    *,
    force: bool = False,
    operator: str = OPERATOR,
) -> dict[str, Any]:
    """执行一轮自动处理。force=True 时忽略 enabled（手动跑一轮）。"""
    settings = get_auto_settings(db)
    tick_id = str(uuid.uuid4())
    if not settings.get("enabled") and not force:
        return {
            "tick_id": tick_id,
            "skipped": True,
            "reason": "auto_disabled",
            "settings": settings,
            "released": 0,
            "skipped_n": 0,
            "errors": 0,
        }

    op = (operator or OPERATOR)[:64]
    stages = settings["stages"]
    priority = settings["priority"]
    allow_shortage = bool(settings["allow_shortage_release"])
    max_n = int(settings["max_per_tick"])

    blocked = _blocked_task_ids(db)
    rows = _candidates(db, stages)
    ordered = _sort_tasks(rows, priority)
    if settings.get("resort_lines"):
        _resort_line_orders(db, ordered, tick_id)
    # 排序与后续逐条提交隔离，避免单条 rollback 冲掉整轮重排
    db.commit()

    released = 0
    skipped_n = 0
    errors = 0
    processed = 0

    for task in ordered:
        if processed >= max_n:
            break
        if task.id in blocked:
            _add_event(
                db,
                tick_id=tick_id,
                action="skip_hold",
                status="skip",
                message="存在未处理异常，跳过直至人工标记已处理",
                task=task,
            )
            skipped_n += 1
            processed += 1
            continue
        if not task.so_id or not task.so_line_id:
            _add_event(
                db,
                tick_id=tick_id,
                action="error",
                status="error",
                message="缺少销售订单行，无法自动下达",
                task=task,
            )
            errors += 1
            processed += 1
            continue

        try:
            # 先锁料，按占库优先级占用；不允许欠料下达时在此拦截
            lock_info = ensure_so_line_locked(
                db,
                so_id=int(task.so_id),
                so_line_id=int(task.so_line_id),
                operator=op,
            )
            short = _is_shortage_lock(lock_info)
            if short and not allow_shortage:
                _add_event(
                    db,
                    tick_id=tick_id,
                    action="skip_shortage",
                    status="skip",
                    message="欠料且策略不允许欠料下达，已锁料占库，跳过下达",
                    task=task,
                    detail={"lock_no": lock_info.get("lock_no"), "shortage_count": lock_info.get("shortage_count")},
                )
                skipped_n += 1
                processed += 1
                db.commit()
                continue

            result = release_task(db, int(task.id), op)
            mo_no = str(result.get("mo_no") or "")
            notice = result.get("mc_notice")
            if result.get("kit_partial") or notice:
                msg = "欠料已下达，已通知 MC（未建备料/加工单）" if notice else "欠料已下达（未建备料/加工单）"
            else:
                msg = f"已下达 {mo_no}" if mo_no else "已下达"
            _add_event(
                db,
                tick_id=tick_id,
                action="release",
                status="ok",
                message=msg,
                task=task,
                mo_no=mo_no,
                detail={
                    "lock_no": (result.get("lock") or {}).get("lock_no"),
                    "kit_partial": result.get("kit_partial"),
                    "mc_notice_id": (notice or {}).get("id") if isinstance(notice, dict) else None,
                },
            )
            released += 1
            processed += 1
            db.commit()
        except ValueError as exc:
            db.rollback()
            msg = str(exc) or "业务校验失败"
            red = any(k in msg for k in ("特采", "抢料", "冲突", "关账", "强行"))
            fresh = db.query(PmcScheduleTask).filter(PmcScheduleTask.id == int(task.id)).first()
            _add_event(
                db,
                tick_id=tick_id,
                action="error",
                status="error",
                message=("红线拦截：" if red else "") + msg,
                task=fresh,
                detail={"red_line": red, "task_id": int(task.id)},
            )
            errors += 1
            processed += 1
            db.commit()
        except Exception as exc:
            logger.exception("pmc auto release task=%s", task.id)
            db.rollback()
            fresh = db.query(PmcScheduleTask).filter(PmcScheduleTask.id == int(task.id)).first()
            _add_event(
                db,
                tick_id=tick_id,
                action="error",
                status="error",
                message=f"系统异常：{exc}"[:512],
                task=fresh,
                detail={"task_id": int(task.id)},
            )
            errors += 1
            processed += 1
            db.commit()

    _add_event(
        db,
        tick_id=tick_id,
        action="tick",
        status="ok",
        message=f"本轮完成：下达{released} / 跳过{skipped_n} / 异常{errors}",
        detail={
            "released": released,
            "skipped": skipped_n,
            "errors": errors,
            "candidates": len(ordered),
            "priority": priority,
            "force": force,
        },
    )
    db.commit()
    return {
        "tick_id": tick_id,
        "skipped": False,
        "settings": settings,
        "candidates": len(ordered),
        "released": released,
        "skipped_n": skipped_n,
        "errors": errors,
        "processed": processed,
    }


def scheduled_pmc_auto_tick() -> None:
    """供 sync worker 调用。"""
    from database import SessionLocal

    db = SessionLocal()
    try:
        settings = get_auto_settings(db)
        if not settings.get("enabled"):
            return
        result = run_auto_tick(db, force=False, operator=OPERATOR)
        if not result.get("skipped"):
            logger.info(
                "PMC自动处理 tick=%s released=%s skip=%s err=%s",
                result.get("tick_id"),
                result.get("released"),
                result.get("skipped_n"),
                result.get("errors"),
            )
    except Exception:
        logger.exception("PMC自动处理失败")
        try:
            db.rollback()
        except Exception:
            pass
    finally:
        db.close()
