"""MC 工作台：欠料下达通知 · 缺料明细 · 履历 · 跟进关闭。"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import McShortageNotice, WarehouseMaterial

logger = logging.getLogger(__name__)

STATUS_LABELS = {
    "open": "待处理",
    "following": "跟进中",
    "closed": "已关闭",
}

CLOSE_REASONS = ("已到料重锁", "特采", "取消", "外协", "其它")
WAREHOUSE_READY_LABEL = "仓库已齐料"


def _today() -> str:
    return date.today().isoformat()


def _parse_json_list(raw: str | None) -> list:
    s = (raw or "").strip()
    if not s:
        return []
    try:
        data = json.loads(s)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _dump_json(data: list | dict) -> str:
    try:
        return json.dumps(data, ensure_ascii=False)
    except Exception:
        return "[]"


def is_overdue(due: str, status: str) -> bool:
    if (status or "") == "closed":
        return False
    d = (due or "").strip()[:10]
    if len(d) < 10:
        return False
    return d < _today()


def _summary_from_lock(lock_info: dict | None) -> tuple[int, str, list[dict]]:
    lock = lock_info or {}
    n = int(lock.get("shortage_count") or lock.get("short_count") or 0)
    shorts = lock.get("short_items") or []
    detail: list[dict] = []
    parts: list[str] = []
    if isinstance(shorts, list):
        for it in shorts:
            if not isinstance(it, dict):
                continue
            code = str(it.get("material_code") or it.get("code") or "").strip()
            name = str(it.get("material_name") or "").strip()
            need = it.get("need_qty")
            if need is None:
                need = it.get("required_qty")
            short = it.get("short_qty")
            if short is None:
                short = it.get("shortage_qty")
            locked = it.get("locked_qty")
            if locked is None:
                locked = it.get("available_qty")
            row = {
                "material_code": code,
                "material_name": name,
                "need_qty": float(need or 0),
                "available_qty": float(locked or 0),
                "shortage_qty": float(short or 0),
                "stock_location_label": str(it.get("stock_location_label") or ""),
                "process": str(it.get("process") or ""),
                "fg_code": str(it.get("fg_code") or ""),
            }
            if code or row["shortage_qty"] > 0:
                detail.append(row)
            if code:
                parts.append(f"{code}×{row['shortage_qty']}" if row["shortage_qty"] else code)
    if not n and detail:
        n = len([x for x in detail if float(x.get("shortage_qty") or 0) > 0]) or len(detail)
    if not parts and n > 0:
        parts.append(f"缺料 {n} 项")
    lab = str(lock.get("mc_kit_status_label") or "").strip()
    if lab and lab not in ("齐套", "够料"):
        parts.insert(0, lab)
    return n, "；".join(parts)[:500], detail[:80]


def _enrich_detail_from_kit(db: Session, so_id: int, so_line_id: int, detail: list[dict]) -> list[dict]:
    """用锁帐快照补全可用量/仓位（有则优先）。"""
    if not so_id or not so_line_id:
        return detail
    try:
        from mc_kitting_lock import locked_kit_view

        kit = locked_kit_view(db, int(so_id), so_line_ids=[int(so_line_id)])
    except Exception:
        return detail
    if not kit:
        return detail
    comps: list[dict] = []
    for it in kit.get("items") or []:
        if int(it.get("line_id") or 0) not in (0, int(so_line_id)):
            if int(it.get("line_id") or 0) != int(so_line_id):
                continue
        for c in it.get("components") or []:
            sq = float(c.get("shortage_qty") or 0)
            if sq <= 0:
                continue
            comps.append(
                {
                    "material_code": str(c.get("material_code") or "").strip(),
                    "material_name": str(c.get("material_name") or "").strip(),
                    "need_qty": float(c.get("required_qty") or 0),
                    "available_qty": float(c.get("available_qty") or 0),
                    "shortage_qty": sq,
                    "stock_location_label": str(c.get("stock_location_label") or ""),
                    "process": str(c.get("process") or ""),
                    "fg_code": str(it.get("material_code") or "").strip(),
                }
            )
    return comps[:80] if comps else detail


def is_shortage_release(lock_info: dict | None) -> bool:
    lock = lock_info or {}
    if lock.get("partial"):
        return True
    st = str(lock.get("mc_kit_status") or "").strip().lower()
    if st in ("partial", "shortage", "short"):
        return True
    if int(lock.get("shortage_count") or lock.get("short_count") or 0) > 0:
        return True
    return False


def _append_event(row: McShortageNotice, *, action: str, operator: str, note: str = "") -> None:
    events = _parse_json_list(getattr(row, "events_json", "") or "")
    events.append(
        {
            "at": datetime.utcnow().isoformat(sep=" ", timespec="seconds"),
            "by": operator or "",
            "action": action,
            "note": (note or "")[:256],
        }
    )
    row.events_json = _dump_json(events[-50:])


def is_warehouse_ready(row: McShortageNotice) -> bool:
    st = (row.kit_status or "").strip().lower()
    lab = (row.kit_status_label or "").strip()
    return st == "ready" or lab == WAREHOUSE_READY_LABEL


def _free_qty_by_code(db: Session, material_code: str) -> float:
    code = (material_code or "").strip()
    if not code:
        return 0.0
    rows = db.query(WarehouseMaterial).filter(WarehouseMaterial.material_code == code).all()
    total = 0.0
    for r in rows:
        total += max(0.0, float(r.qty or 0) - float(getattr(r, "locked_qty", 0) or 0))
    return round(total, 4)


def _recalc_notice_against_stock(db: Session, row: McShortageNotice) -> tuple[bool, int, str, list[dict]]:
    """对照当前可用库存重算欠料明细。返回 (已齐料, 仍缺项数, 摘要, 明细)。"""
    detail = _parse_json_list(getattr(row, "shortage_detail_json", "") or "")
    if not detail and row.so_id and row.so_line_id:
        detail = _enrich_detail_from_kit(db, int(row.so_id), int(row.so_line_id), [])
    if not detail:
        # 无明细时：有历史缺料数则用锁帐视图再试；仍无则保守认为未齐
        if int(row.shortage_count or 0) <= 0 and (row.kit_status or "") == "ready":
            return True, 0, WAREHOUSE_READY_LABEL, []
        return False, int(row.shortage_count or 0), row.shortage_summary or "", []

    still: list[dict] = []
    for it in detail:
        if not isinstance(it, dict):
            continue
        code = str(it.get("material_code") or "").strip()
        short_need = float(it.get("shortage_qty") or 0)
        if short_need <= 1e-9:
            continue
        free = _free_qty_by_code(db, code)
        remain = round(max(0.0, short_need - free), 4)
        row_d = {
            "material_code": code,
            "material_name": str(it.get("material_name") or "").strip(),
            "need_qty": float(it.get("need_qty") or 0),
            "available_qty": free,
            "shortage_qty": remain,
            "stock_location_label": str(it.get("stock_location_label") or ""),
            "process": str(it.get("process") or ""),
            "fg_code": str(it.get("fg_code") or ""),
        }
        if remain > 1e-9:
            still.append(row_d)
    if not still:
        return True, 0, WAREHOUSE_READY_LABEL, []
    parts = [f"{x['material_code']}×{x['shortage_qty']}" for x in still if x.get("material_code")]
    summary = "；".join(parts)[:500] if parts else f"缺料 {len(still)} 项"
    return False, len(still), summary, still[:80]


def refresh_mc_shortage_after_inbound(
    db: Session,
    *,
    material_codes: list[str] | None = None,
    operator: str = "入库",
) -> dict[str, Any]:
    """入库过账后：先重算受影响锁单齐套快照，再刷新未关闭欠料通知（不自动关单/不改占库）。"""
    codes = {(c or "").strip() for c in (material_codes or []) if (c or "").strip()}
    kit_refresh: dict[str, Any] = {"so_count": 0, "lock_updated": 0}
    try:
        from mc_kitting_lock import refresh_kit_locks_after_inbound

        kit_refresh = refresh_kit_locks_after_inbound(
            db, material_codes=list(codes), operator=operator or "入库"
        )
    except Exception as exc:
        # 与库存过账同事务：齐套写回失败则整单回滚，避免「库存已加、齐套仍欠料」
        raise ValueError(f"齐套重算失败：{exc}") from exc
    rows = (
        db.query(McShortageNotice)
        .filter(McShortageNotice.status.in_(("open", "following")))
        .order_by(McShortageNotice.id.desc())
        .limit(500)
        .all()
    )
    ready_n = 0
    partial_n = 0
    checked = 0
    for row in rows:
        detail = _parse_json_list(getattr(row, "shortage_detail_json", "") or "")
        if codes and detail:
            detail_codes = {str(x.get("material_code") or "").strip() for x in detail if isinstance(x, dict)}
            if detail_codes.isdisjoint(codes):
                continue
        elif codes and not detail:
            # 无明细时只要入库料号非空就尝试重算（少量通知可接受）
            pass
        checked += 1
        was_ready = is_warehouse_ready(row)
        old_short = int(row.shortage_count or 0)
        ok, short_n, summary, still = _recalc_notice_against_stock(db, row)
        now = datetime.utcnow()
        row.updated_at = now
        if ok:
            row.shortage_count = 0
            row.shortage_summary = WAREHOUSE_READY_LABEL
            row.shortage_detail_json = "[]"
            row.kit_status = "ready"
            row.kit_status_label = WAREHOUSE_READY_LABEL
            if not was_ready:
                _append_event(
                    row,
                    action="inbound_ready",
                    operator=operator,
                    note=WAREHOUSE_READY_LABEL,
                )
            ready_n += 1
        else:
            row.shortage_count = short_n
            row.shortage_summary = summary
            if still:
                row.shortage_detail_json = _dump_json(still)
            row.kit_status = "partial" if short_n else (row.kit_status or "partial")
            if row.kit_status_label == WAREHOUSE_READY_LABEL:
                row.kit_status_label = "部分齐"
            elif not (row.kit_status_label or "").strip():
                row.kit_status_label = "部分齐"
            if was_ready or short_n != old_short:
                _append_event(
                    row,
                    action="inbound_partial",
                    operator=operator,
                    note=summary or f"仍缺 {short_n} 项",
                )
            partial_n += 1
    if checked:
        db.flush()
    return {
        "checked": checked,
        "ready": ready_n,
        "partial": partial_n,
        "kit_so_count": int(kit_refresh.get("so_count") or 0),
        "kit_lock_updated": int(kit_refresh.get("lock_updated") or 0),
    }


def notify_shortage_on_release(
    db: Session,
    *,
    task: Any,
    mo_id: int | None,
    mo_no: str,
    plan_id: int | None,
    plan_no: str,
    lock_info: dict | None,
    operator: str,
) -> Optional[dict]:
    """欠料下达时写入/重开 MC 欠料通知。齐套下达不写。"""
    if not is_shortage_release(lock_info):
        return None
    so_line_id = int(getattr(task, "so_line_id", 0) or 0)
    mid = int(mo_id or 0) or None
    if not so_line_id:
        return None

    short_n, summary, detail = _summary_from_lock(lock_info)
    so_id = int(getattr(task, "so_id", 0) or 0)
    detail = _enrich_detail_from_kit(db, so_id, so_line_id, detail)

    now = datetime.utcnow()
    row: McShortageNotice | None = None
    if mid:
        row = (
            db.query(McShortageNotice)
            .filter(
                McShortageNotice.so_line_id == so_line_id,
                McShortageNotice.mo_id == mid,
            )
            .first()
        )
    if not row:
        row = (
            db.query(McShortageNotice)
            .filter(
                McShortageNotice.so_line_id == so_line_id,
                McShortageNotice.status.in_(("open", "following")),
            )
            .order_by(McShortageNotice.id.desc())
            .first()
        )

    lock = lock_info or {}
    payload = {
        "so_id": so_id or None,
        "so_line_id": so_line_id,
        "so_no": str(getattr(task, "so_no", "") or ""),
        "external_po_no": str(getattr(task, "external_po_no", "") or ""),
        "customer_code": str(getattr(task, "customer_code", "") or ""),
        "customer_name": str(getattr(task, "customer_name", "") or ""),
        "material_code": str(getattr(task, "material_code", "") or ""),
        "material_name": str(getattr(task, "material_name", "") or ""),
        "order_qty": float(getattr(task, "order_qty", 0) or 0),
        "due_date": str(getattr(task, "due_date", "") or ""),
        "mo_id": mid,
        "mo_no": str(mo_no or getattr(task, "mo_no", "") or ""),
        "plan_id": int(plan_id or 0) or None,
        "plan_no": str(plan_no or ""),
        "task_id": int(getattr(task, "id", 0) or 0) or None,
        "shortage_count": short_n,
        "shortage_summary": summary,
        "shortage_detail_json": _dump_json(detail),
        "kit_status": str(lock.get("mc_kit_status") or "partial"),
        "kit_status_label": str(lock.get("mc_kit_status_label") or "部分齐"),
        "lock_no": str(lock.get("lock_no") or ""),
        "released_by": operator or "",
        "released_at": now,
        "updated_at": now,
    }

    if row:
        for k, v in payload.items():
            setattr(row, k, v)
        reopened = row.status == "closed"
        if reopened:
            row.status = "open"
            row.closed_by = ""
            row.closed_at = None
            row.close_reason = ""
        _append_event(
            row,
            action="reopen_release" if reopened else "release",
            operator=operator,
            note=summary or f"欠料下达 {payload['mo_no']}",
        )
    else:
        row = McShortageNotice(status="open", created_at=now, events_json="[]", **payload)
        db.add(row)
        db.flush()
        _append_event(row, action="release", operator=operator, note=summary or f"欠料下达 {payload['mo_no']}")

    db.flush()
    return notice_to_dict(row)


def notice_to_dict(row: McShortageNotice) -> dict:
    st = (row.status or "open").strip() or "open"
    due = row.due_date or ""
    overdue = is_overdue(due, st)
    wh_ready = is_warehouse_ready(row)
    return {
        "id": row.id,
        "status": st,
        "status_label": STATUS_LABELS.get(st, st),
        "so_id": row.so_id,
        "so_line_id": row.so_line_id,
        "so_no": row.so_no or "",
        "external_po_no": row.external_po_no or "",
        "customer_code": row.customer_code or "",
        "customer_name": row.customer_name or "",
        "material_code": row.material_code or "",
        "material_name": row.material_name or "",
        "order_qty": float(row.order_qty or 0),
        "due_date": due,
        "overdue": overdue,
        "warehouse_ready": wh_ready,
        "mo_id": row.mo_id,
        "mo_no": row.mo_no or "",
        "plan_id": row.plan_id,
        "plan_no": row.plan_no or "",
        "task_id": row.task_id,
        "shortage_count": int(row.shortage_count or 0),
        "shortage_summary": row.shortage_summary or "",
        "shortage_lines": _parse_json_list(getattr(row, "shortage_detail_json", "") or ""),
        "events": _parse_json_list(getattr(row, "events_json", "") or ""),
        "kit_status": row.kit_status or "",
        "kit_status_label": row.kit_status_label or "",
        "lock_no": row.lock_no or "",
        "released_by": row.released_by or "",
        "released_at": row.released_at.isoformat(sep=" ", timespec="seconds") if row.released_at else "",
        "follow_by": row.follow_by or "",
        "follow_at": row.follow_at.isoformat(sep=" ", timespec="seconds") if row.follow_at else "",
        "follow_note": row.follow_note or "",
        "closed_by": row.closed_by or "",
        "closed_at": row.closed_at.isoformat(sep=" ", timespec="seconds") if row.closed_at else "",
        "close_reason": row.close_reason or "",
        "created_at": row.created_at.isoformat(sep=" ", timespec="seconds") if row.created_at else "",
        "updated_at": row.updated_at.isoformat(sep=" ", timespec="seconds") if row.updated_at else "",
    }


def list_notices(
    db: Session,
    *,
    status: str = "",
    q: str = "",
    overdue_only: bool = False,
    warehouse_ready_only: bool = False,
    limit: int = 200,
) -> dict:
    query = db.query(McShortageNotice)
    st = (status or "").strip().lower()
    if st in STATUS_LABELS:
        query = query.filter(McShortageNotice.status == st)
    elif st in ("openish", "active", "pending"):
        query = query.filter(McShortageNotice.status.in_(("open", "following")))
    elif st in ("kit_ready", "warehouse_ready", "ready"):
        query = query.filter(McShortageNotice.status.in_(("open", "following")))
        warehouse_ready_only = True
    kw = (q or "").strip()
    if kw:
        like = f"%{kw}%"
        query = query.filter(
            (McShortageNotice.so_no.ilike(like))
            | (McShortageNotice.external_po_no.ilike(like))
            | (McShortageNotice.mo_no.ilike(like))
            | (McShortageNotice.material_code.ilike(like))
            | (McShortageNotice.customer_code.ilike(like))
            | (McShortageNotice.customer_name.ilike(like))
            | (McShortageNotice.lock_no.ilike(like))
        )
    lim = max(1, min(500, int(limit or 200)))
    # 超期/已齐料筛选用稍大窗口再内存过滤
    fetch_lim = lim * 3 if (overdue_only or warehouse_ready_only) else lim
    rows = query.order_by(McShortageNotice.id.desc()).limit(fetch_lim).all()
    items = [notice_to_dict(r) for r in rows]
    if overdue_only:
        items = [x for x in items if x.get("overdue")]
    if warehouse_ready_only:
        items = [x for x in items if x.get("warehouse_ready")]
    return {"items": items[:lim], "total": len(items[:lim])}


def workbench_kpi(db: Session) -> dict:
    open_n = db.query(McShortageNotice).filter(McShortageNotice.status == "open").count()
    follow_n = db.query(McShortageNotice).filter(McShortageNotice.status == "following").count()
    closed_n = db.query(McShortageNotice).filter(McShortageNotice.status == "closed").count()
    active_rows = (
        db.query(McShortageNotice)
        .filter(McShortageNotice.status.in_(("open", "following")))
        .all()
    )
    overdue_n = sum(1 for r in active_rows if is_overdue(r.due_date or "", r.status or ""))
    ready_n = sum(1 for r in active_rows if is_warehouse_ready(r))
    return {
        "open_count": int(open_n),
        "following_count": int(follow_n),
        "closed_count": int(closed_n),
        "active_count": int(open_n + follow_n),
        "overdue_count": int(overdue_n),
        "warehouse_ready_count": int(ready_n),
    }


def get_notice_detail(db: Session, notice_id: int) -> dict:
    row = db.query(McShortageNotice).filter(McShortageNotice.id == int(notice_id)).first()
    if not row:
        raise ValueError("欠料通知不存在")
    data = notice_to_dict(row)
    lines = list(data.get("shortage_lines") or [])
    if (not lines) and row.so_id and row.so_line_id:
        lines = _enrich_detail_from_kit(db, int(row.so_id), int(row.so_line_id), [])
        if lines:
            row.shortage_detail_json = _dump_json(lines)
            row.shortage_count = len(lines) or int(row.shortage_count or 0)
            db.flush()
            data["shortage_lines"] = lines
            data["shortage_count"] = int(row.shortage_count or 0)
    return data


def update_notice(
    db: Session,
    notice_id: int,
    *,
    status: str,
    note: str = "",
    close_reason: str = "",
    operator: str = "",
) -> dict:
    row = db.query(McShortageNotice).filter(McShortageNotice.id == int(notice_id)).first()
    if not row:
        raise ValueError("欠料通知不存在")
    st = (status or "").strip().lower()
    if st not in STATUS_LABELS:
        raise ValueError("状态无效（open/following/closed）")
    now = datetime.utcnow()
    row.status = st
    row.updated_at = now
    note = (note or "").strip()
    reason = (close_reason or note or "").strip()

    if st == "following":
        row.follow_by = operator or row.follow_by
        row.follow_at = now
        if note:
            row.follow_note = note[:256]
        _append_event(row, action="follow", operator=operator, note=note or "跟进中")
    elif st == "closed":
        if not reason:
            raise ValueError("关闭须填写原因（已到料重锁/特采/取消/外协/其它）")
        row.closed_by = operator or ""
        row.closed_at = now
        row.close_reason = reason[:256]
        _append_event(row, action="close", operator=operator, note=reason)
    elif st == "open":
        row.closed_by = ""
        row.closed_at = None
        row.close_reason = ""
        _append_event(row, action="reopen", operator=operator, note=note or "重开")
    db.flush()
    return notice_to_dict(row)
