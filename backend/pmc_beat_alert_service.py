"""指挥台节拍 → 仓库软提醒：今日有计划且仍待审/待发时推顶栏待办。

不自动审核、不自动过账；仅提醒仓库按节拍优先处理。
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from models import ProdMaterialDoc, User
from pmc_beat_service import build_pmc_beat_index
from sys_todo_service import push_todos

BIZ_PMC_BEAT_WH = "pmc_beat_wh"

# 接收提醒的角色（仓库为主，PMC/管理员抄送）
_ALERT_ROLES = frozenset({"warehouse", "pmc", "admin", "planner"})


def _today() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d")


def warehouse_alert_usernames(db: Session) -> list[str]:
    rows = (
        db.query(User)
        .filter(User.is_active.is_(True), User.role.in_(list(_ALERT_ROLES)))
        .all()
    )
    out: list[str] = []
    seen: set[str] = set()
    for u in rows:
        name = (u.username or "").strip()
        key = name.lower()
        if not name or key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out


def summarize_today_beat_open_work(db: Session, *, day: str = "") -> dict[str, Any]:
    """今日指挥台有计划，且发料单仍在待审/待发/已发出待入线边。"""
    day = (day or _today())[:10]
    index = build_pmc_beat_index(db, day=day)
    today_rows = [x for x in index["items"] if float(x.get("plan_today") or 0) > 1e-9]
    mo_ids = [int(x["mo_id"]) for x in today_rows if int(x.get("mo_id") or 0) > 0]
    mo_nos = {(x.get("mo_no") or "").strip().upper() for x in today_rows if (x.get("mo_no") or "").strip()}

    open_by_mo: dict[int, list[dict[str, Any]]] = {}
    if mo_ids:
        docs = (
            db.query(ProdMaterialDoc)
            .filter(
                ProdMaterialDoc.mo_id.in_(mo_ids),
                ProdMaterialDoc.status.in_(("draft", "l1_ok", "audited", "received")),
                ProdMaterialDoc.kind.in_(("issue", "supplement")),
            )
            .order_by(ProdMaterialDoc.id.desc())
            .limit(800)
            .all()
        )
        for d in docs:
            mid = int(d.mo_id or 0)
            if mid <= 0:
                continue
            open_by_mo.setdefault(mid, []).append(
                {
                    "doc_id": int(d.id),
                    "doc_no": (d.doc_no or "").strip(),
                    "status": (d.status or "").strip(),
                    "mount_group": (getattr(d, "mount_group", None) or "").strip(),
                }
            )

    items: list[dict[str, Any]] = []
    open_doc_total = 0
    for x in today_rows:
        mid = int(x.get("mo_id") or 0)
        docs = open_by_mo.get(mid) or []
        if not docs:
            continue
        open_doc_total += len(docs)
        items.append(
            {
                "beat_rank": int(x["beat_rank"]),
                "beat_label": x["beat_label"],
                "plan_today": float(x["plan_today"] or 0),
                "line_no": x.get("line_no") or "",
                "mo_id": mid or None,
                "mo_no": x.get("mo_no") or "",
                "so_id": int(x["so_id"]) if x.get("so_id") else None,
                "external_po_no": x.get("external_po_no") or "",
                "material_code": x.get("material_code") or "",
                "open_docs": docs,
                "open_doc_count": len(docs),
            }
        )

    return {
        "day": day,
        "today_planned_count": len(today_rows),
        "today_open_mo_count": len(items),
        "open_doc_count": open_doc_total,
        "items": items,
        "mo_nos_sample": sorted(mo_nos)[:20],
        "path_issue": "/warehouse/material",
        "path_progress": "/warehouse/material-progress?beat=today",
    }


def push_today_beat_warehouse_alerts(
    db: Session,
    *,
    day: str = "",
    operator: str = "",
    force: bool = False,
) -> dict[str, Any]:
    """推送/刷新仓库顶栏待办（同内容未读则跳过，避免刷屏）。"""
    summary = summarize_today_beat_open_work(db, day=day)
    day = summary["day"]
    n_mo = int(summary["today_open_mo_count"] or 0)
    n_doc = int(summary["open_doc_count"] or 0)
    if n_mo <= 0 or n_doc <= 0:
        return {
            "day": day,
            "pushed": 0,
            "skipped": "no_open_work",
            "summary": summary,
        }

    users = warehouse_alert_usernames(db)
    if not users:
        return {
            "day": day,
            "pushed": 0,
            "skipped": "no_recipients",
            "summary": summary,
        }

    sig_src = "|".join(
        f"{it.get('mo_no')}:{it.get('open_doc_count')}" for it in summary["items"]
    )
    sig = hashlib.md5(sig_src.encode("utf-8")).hexdigest()[:12]
    biz_id = f"{day}:{sig}"

    tops = summary["items"][:5]
    lines = [
        f"#{int(it['beat_rank']) + 1} {it.get('mo_no') or '—'} · 待发{it['open_doc_count']}张 · 今日计划{it['plan_today']:g}"
        for it in tops
    ]
    title = f"指挥台今日优先：{n_mo} 单待发/待调拨"
    summary_text = "；".join(lines)
    if n_mo > 5:
        summary_text += f" 等共 {n_mo} 单 / {n_doc} 张发料单"
    summary_text += "。请按节拍优先处理（不自动过账）。"

    created = push_todos(
        db,
        biz_type=BIZ_PMC_BEAT_WH,
        biz_id=biz_id if not force else f"{biz_id}:{int(datetime.utcnow().timestamp())}",
        to_users=users,
        title=title,
        summary=summary_text[:512],
        path="/warehouse/material-progress?beat=today",
        from_user=operator or "pmc-beat",
    )
    return {
        "day": day,
        "pushed": len(created),
        "recipients": users,
        "biz_id": biz_id,
        "summary": summary,
    }
