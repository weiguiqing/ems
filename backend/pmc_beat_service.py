"""生产指挥台节拍：日计划 + 线体顺序（含加急）为唯一优先级源。

仓库发料计划 / 物料进度、生产任务均跟此节拍，不另立紧急度。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from models import PmcScheduleTask
from pmc_command_service import parse_day_qty


def _today() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d")


def _norm(s: Any) -> str:
    return (str(s or "")).strip()


def build_pmc_beat_index(db: Session, *, day: str = "") -> dict[str, Any]:
    """构建节拍索引。

    返回:
      day, items(排序后的节拍行),
      by_mo_id / by_mo_no / by_so_id / by_purchase → beat 信息
    """
    day = (day or _today())[:10]
    rows = (
        db.query(PmcScheduleTask)
        .filter(
            PmcScheduleTask.status.in_(("scheduled", "released", "running", "hold", "done")),
            PmcScheduleTask.line_no != "",
        )
        .all()
    )

    # 同一加工单/订单可能挂 SMT+DIP：取「更靠前」的那条做仓库节拍
    # key → candidate dict
    candidates: dict[str, dict[str, Any]] = {}

    def _consider(bucket: str, key: str, cand: dict[str, Any]) -> None:
        if not key:
            return
        full = f"{bucket}:{key}"
        prev = candidates.get(full)
        if prev is None:
            candidates[full] = cand
            return
        # 已排 > 未排；今日有计划优先；sort_order 更小优先
        prev_key = (
            0 if prev["planned"] else 1,
            0 if prev["plan_today"] > 1e-9 else 1,
            int(prev["sort_order"]),
            int(prev["task_id"]),
        )
        new_key = (
            0 if cand["planned"] else 1,
            0 if cand["plan_today"] > 1e-9 else 1,
            int(cand["sort_order"]),
            int(cand["task_id"]),
        )
        if new_key < prev_key:
            candidates[full] = cand

    for t in rows:
        day_qty = parse_day_qty(t.day_qty_json)
        plan_sum = round(sum(day_qty.values()), 4)
        plan_today = float(day_qty.get(day) or 0)
        cand = {
            "task_id": int(t.id),
            "stage": (t.stage or "").strip().lower(),
            "line_no": _norm(t.line_no),
            "line_name": _norm(t.line_name),
            "sort_order": int(t.sort_order or 0),
            "planned": plan_sum > 1e-9,
            "day_qty_sum": plan_sum,
            "plan_today": plan_today,
            "mo_id": int(t.mo_id) if t.mo_id else 0,
            "mo_no": _norm(t.mo_no),
            "so_id": int(t.so_id) if t.so_id else 0,
            "so_no": _norm(t.so_no),
            "external_po_no": _norm(t.external_po_no),
            "material_code": _norm(t.material_code),
        }
        if cand["mo_id"]:
            _consider("mo_id", str(cand["mo_id"]), cand)
        if cand["mo_no"]:
            _consider("mo_no", cand["mo_no"].upper(), cand)
        if cand["so_id"]:
            _consider("so_id", str(cand["so_id"]), cand)
        for pn in (cand["external_po_no"], cand["so_no"]):
            if pn:
                _consider("purchase", pn.upper(), cand)

    # 去重成全局有序列表（按 mo 优先，否则 so）
    uniq: dict[str, dict[str, Any]] = {}
    for _k, c in candidates.items():
        uid = ""
        if c["mo_id"]:
            uid = f"mo:{c['mo_id']}"
        elif c["mo_no"]:
            uid = f"mo_no:{c['mo_no'].upper()}"
        elif c["so_id"]:
            uid = f"so:{c['so_id']}"
        else:
            uid = f"task:{c['task_id']}"
        prev = uniq.get(uid)
        if prev is None:
            uniq[uid] = dict(c)
            continue
        prev_key = (
            0 if prev["planned"] else 1,
            0 if prev["plan_today"] > 1e-9 else 1,
            int(prev["sort_order"]),
            int(prev["task_id"]),
        )
        new_key = (
            0 if c["planned"] else 1,
            0 if c["plan_today"] > 1e-9 else 1,
            int(c["sort_order"]),
            int(c["task_id"]),
        )
        if new_key < prev_key:
            uniq[uid] = dict(c)

    ordered = sorted(
        uniq.values(),
        key=lambda x: (
            0 if x["planned"] else 1,
            0 if float(x["plan_today"] or 0) > 1e-9 else 1,
            str(x.get("line_no") or ""),
            int(x.get("sort_order") or 0),
            int(x.get("task_id") or 0),
        ),
    )
    for i, row in enumerate(ordered):
        row["beat_rank"] = i
        row["beat_label"] = _beat_label(row)

    by_mo_id: dict[int, dict[str, Any]] = {}
    by_mo_no: dict[str, dict[str, Any]] = {}
    by_so_id: dict[int, dict[str, Any]] = {}
    by_purchase: dict[str, dict[str, Any]] = {}
    for row in ordered:
        if row["mo_id"]:
            by_mo_id[int(row["mo_id"])] = row
        if row["mo_no"]:
            by_mo_no[row["mo_no"].upper()] = row
        if row["so_id"]:
            by_so_id[int(row["so_id"])] = row
        for pn in (row["external_po_no"], row["so_no"]):
            if pn:
                by_purchase[pn.upper()] = row

    return {
        "day": day,
        "items": ordered,
        "by_mo_id": by_mo_id,
        "by_mo_no": by_mo_no,
        "by_so_id": by_so_id,
        "by_purchase": by_purchase,
    }


def _beat_label(row: dict[str, Any]) -> str:
    if float(row.get("plan_today") or 0) > 1e-9:
        return "今日优先"
    if row.get("planned"):
        return "已排计划"
    return "未排计划"


def lookup_beat(
    index: dict[str, Any],
    *,
    mo_id: int = 0,
    mo_no: str = "",
    so_id: int = 0,
    purchase_no: str = "",
) -> Optional[dict[str, Any]]:
    mid = int(mo_id or 0)
    if mid and mid in (index.get("by_mo_id") or {}):
        return index["by_mo_id"][mid]
    mno = _norm(mo_no).upper()
    if mno and mno in (index.get("by_mo_no") or {}):
        return index["by_mo_no"][mno]
    sid = int(so_id or 0)
    if sid and sid in (index.get("by_so_id") or {}):
        return index["by_so_id"][sid]
    pn = _norm(purchase_no).upper()
    if pn and pn in (index.get("by_purchase") or {}):
        return index["by_purchase"][pn]
    return None


def attach_pmc_beat(
    db: Session,
    items: list[dict[str, Any]],
    *,
    day: str = "",
    mo_id_key: str = "mo_id",
    mo_no_key: str = "mo_no",
    so_id_key: str = "so_id",
    purchase_keys: tuple[str, ...] = ("purchase_no", "external_po_no", "source_so_no", "so_no"),
) -> dict[str, Any]:
    """给列表行打上 pmc_beat_* 字段。返回 index 供调用方复用。"""
    index = build_pmc_beat_index(db, day=day)
    for it in items:
        pn = ""
        for k in purchase_keys:
            pn = _norm(it.get(k))
            if pn:
                break
        hit = lookup_beat(
            index,
            mo_id=int(it.get(mo_id_key) or 0),
            mo_no=_norm(it.get(mo_no_key)),
            so_id=int(it.get(so_id_key) or 0),
            purchase_no=pn,
        )
        if hit:
            it["pmc_beat_rank"] = int(hit["beat_rank"])
            it["pmc_beat_label"] = hit["beat_label"]
            it["pmc_beat_planned"] = bool(hit["planned"])
            it["pmc_beat_plan_today"] = float(hit["plan_today"] or 0)
            it["pmc_beat_line_no"] = hit.get("line_no") or ""
            it["pmc_beat_sort_order"] = int(hit.get("sort_order") or 0)
        else:
            it["pmc_beat_rank"] = 10_000_000
            it["pmc_beat_label"] = "未上指挥台"
            it["pmc_beat_planned"] = False
            it["pmc_beat_plan_today"] = 0.0
            it["pmc_beat_line_no"] = ""
            it["pmc_beat_sort_order"] = 10_000_000
    return index


def sort_items_by_pmc_beat(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """按节拍排序（需先 attach）。未上指挥台的沉底。"""
    return sorted(
        items,
        key=lambda x: (
            0 if x.get("pmc_beat_planned") else 1,
            0 if float(x.get("pmc_beat_plan_today") or 0) > 1e-9 else 1,
            int(x.get("pmc_beat_rank") if x.get("pmc_beat_rank") is not None else 10_000_000),
            str(x.get("pmc_beat_line_no") or ""),
            int(x.get("pmc_beat_sort_order") if x.get("pmc_beat_sort_order") is not None else 10_000_000),
            -int(x.get("id") or 0),
        ),
    )


def beat_sort_key_for_order(
    index: dict[str, Any],
    *,
    mo_id: int = 0,
    mo_no: str = "",
    so_id: int = 0,
    purchase_no: str = "",
    released_at: Any = None,
    order_id: int = 0,
) -> tuple:
    hit = lookup_beat(index, mo_id=mo_id, mo_no=mo_no, so_id=so_id, purchase_no=purchase_no)
    if not hit:
        return (1, 1, 10_000_000, "", 10_000_000, 1 if released_at is None else 0, released_at or datetime.min, -int(order_id or 0))
    return (
        0 if hit["planned"] else 1,
        0 if float(hit["plan_today"] or 0) > 1e-9 else 1,
        int(hit["beat_rank"]),
        str(hit.get("line_no") or ""),
        int(hit.get("sort_order") or 0),
        0,
        released_at or datetime.min,
        -int(order_id or 0),
    )
