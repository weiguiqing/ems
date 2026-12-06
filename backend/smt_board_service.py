# -*- coding: utf-8 -*-
"""SMT 车间看板：当日六线产量 / NG / 良率 + 图表聚合。"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any, Optional

from sqlalchemy.orm import Session

from aoi_yield_export import (
    _final_fail,
    _normalize_line,
    _shift_of,
    parse_aoi_defect_tokens,
)
from models import AoiBoardResult, ProductionOrder
from mrs_master_service import canonicalize_line_no, list_prod_lines

# 看板固定 SMT1–6（对应 HZ/SMT-L01 … L06）
_BOARD_LINE_NOS = tuple(f"HZ/SMT-L{i:02d}" for i in range(1, 7))
_BOARD_SUFFIXES = {f"SMT-L{i:02d}": f"HZ/SMT-L{i:02d}" for i in range(1, 7)}
_YIELD_TARGET = 98.0


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min)
    end = start + timedelta(days=1)
    return start, end


def _suffix_of_line_no(line_no: str) -> str:
    raw = (line_no or "").strip()
    if "/" in raw:
        raw = raw.split("/")[-1]
    return raw.upper()


def _map_aoi_to_board_line(line_name: str = "", site_no: str = "") -> str:
    """AOI 自由文本 → 看板正式 line_no（仅 SMT-L01..L06）。"""
    suf = _normalize_line(line_name, site_no).upper()
    if not suf:
        return ""
    if suf in _BOARD_SUFFIXES:
        return _BOARD_SUFFIXES[suf]
    for i in range(1, 7):
        tags = (f"SMT-L{i:02d}", f"SMT{i}", f"SMT-{i}", f"SMT_{i}")
        if any(t in suf for t in tags) or suf in tags:
            return f"HZ/SMT-L{i:02d}"
    return ""


def _board_line_meta() -> list[dict[str, Any]]:
    master = {x["line_no"]: x for x in list_prod_lines(type_code="SMT", include_locked=True)}
    out: list[dict[str, Any]] = []
    for i, no in enumerate(_BOARD_LINE_NOS, start=1):
        row = master.get(no) or {}
        name = (row.get("line_name") or "").strip() or f"惠州SMT{i}线"
        out.append(
            {
                "line_no": no,
                "line_name": name,
                "display_name": f"SMT-{i}线",
                "index": i,
                "suffix": f"SMT-L{i:02d}",
            }
        )
    return out


def _mo_counts_by_line(db: Session) -> dict[str, int]:
    rows = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.status != "void")
        .all()
    )
    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        for col in ("work_line_smt", "work_line", "work_line_dip"):
            raw = (getattr(r, col, None) or "").strip()
            if not raw:
                continue
            canon = canonicalize_line_no(raw) or raw
            if canon in _BOARD_LINE_NOS:
                counts[canon] += 1
                break
            suf = _suffix_of_line_no(canon)
            mapped = _BOARD_SUFFIXES.get(suf)
            if mapped:
                counts[mapped] += 1
                break
    return dict(counts)


def _active_orders_by_line(db: Session) -> dict[str, list[dict[str, Any]]]:
    """每线最近在制加工单（最多 5 条），供中栏明细。"""
    rows = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.status != "void")
        .order_by(ProductionOrder.id.desc())
        .limit(800)
        .all()
    )
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        raw = (getattr(r, "work_line_smt", None) or getattr(r, "work_line", None) or "").strip()
        if not raw:
            continue
        canon = canonicalize_line_no(raw) or raw
        line = canon if canon in _BOARD_LINE_NOS else _BOARD_SUFFIXES.get(_suffix_of_line_no(canon), "")
        if not line or len(by[line]) >= 5:
            continue
        by[line].append(
            {
                "mo_no": (r.mo_no or "").strip(),
                "purchase_no": (getattr(r, "source_so_no", None) or "").strip(),
                "model_code": (r.material_code or "").strip(),
                "model_name": (r.material_name or "").strip(),
                "qty": float(r.qty or 0),
                "status": (r.status or "").strip(),
            }
        )
    return dict(by)


def _empty_line_bucket(meta: dict[str, Any], mo_count: int, orders: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        **meta,
        "output": 0,
        "ng": 0,
        "pass": 0,
        "yield_rate": None,
        "mo_count": int(mo_count),
        "status": "idle",
        "orders": list(orders),
        "top_model": "",
        "top_purchase_no": "",
        "plan": 0.0,
        "attain_rate": None,
    }


def _finalize_lines(
    line_meta: list[dict[str, Any]],
    buckets: dict[str, dict[str, Any]],
    line_ng_rank: Optional[Counter[str]] = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in line_meta:
        st = buckets[m["line_no"]]
        out_n = int(st["output"])
        ng_n = int(st["ng"])
        pass_n = int(st["pass"])
        rate = round((pass_n / out_n) * 100, 2) if out_n else None
        plan_qty = sum(float(o.get("qty") or 0) for o in st.get("orders") or [])
        attain = round((out_n / plan_qty) * 100, 2) if plan_qty > 0 else None
        status = "running" if out_n > 0 else ("assigned" if st["mo_count"] > 0 else "idle")
        alert = bool(rate is not None and rate < _YIELD_TARGET and out_n > 0)
        if alert and status == "running":
            status_label = "良率告警"
        else:
            status_label = {"running": "生产中", "assigned": "已排产", "idle": "空闲"}.get(
                status, status
            )
        row = {
            "line_no": st["line_no"],
            "line_name": st["line_name"],
            "display_name": st["display_name"],
            "index": st["index"],
            "output": out_n,
            "ng": ng_n,
            "pass": pass_n,
            "yield_rate": rate,
            "mo_count": st["mo_count"],
            "status": status,
            "status_label": status_label,
            "yield_alert": alert,
            "top_model": st["top_model"],
            "top_purchase_no": st["top_purchase_no"],
            "orders": st["orders"],
            "plan": round(plan_qty, 0),
            "attain_rate": attain,
        }
        out.append(row)
        if line_ng_rank is not None and ng_n > 0:
            line_ng_rank[st["display_name"]] += ng_n
    return out


def build_smt_board(
    db: Session,
    *,
    day: Optional[date] = None,
    shift: str = "all",
) -> dict[str, Any]:
    """
    shift: all | day | night
    """
    the_day = day or date.today()
    start, end = _day_bounds(the_day)
    shift_key = (shift or "all").strip().lower()
    if shift_key in ("白班", "day", "d"):
        shift_key = "day"
    elif shift_key in ("夜班", "晚班", "night", "n"):
        shift_key = "night"
    else:
        shift_key = "all"

    boards = (
        db.query(AoiBoardResult)
        .filter(AoiBoardResult.tested_at >= start, AoiBoardResult.tested_at < end)
        .order_by(AoiBoardResult.tested_at.asc())
        .all()
    )

    line_meta = _board_line_meta()
    mo_counts = _mo_counts_by_line(db)
    active_orders = _active_orders_by_line(db)

    def _new_stats() -> dict[str, dict[str, Any]]:
        return {
            m["line_no"]: _empty_line_bucket(
                m, mo_counts.get(m["line_no"], 0), active_orders.get(m["line_no"], [])
            )
            for m in line_meta
        }

    stats_all = _new_stats()
    stats_day = _new_stats()
    stats_night = _new_stats()

    model_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"output": 0, "ng": 0, "pass": 0})
    hour_stats: dict[int, dict[str, int]] = defaultdict(lambda: {"output": 0, "ng": 0})
    defect_counter: Counter[str] = Counter()
    unmapped = 0

    for row in boards:
        tested = row.tested_at
        if not tested:
            continue
        sh = _shift_of(tested)
        is_day = sh == "白班"
        is_night = sh == "晚班"

        # 图表随所选班次过滤
        include_charts = (
            shift_key == "all"
            or (shift_key == "day" and is_day)
            or (shift_key == "night" and is_night)
        )

        line_no = _map_aoi_to_board_line(row.line_name or "", row.site_no or "")
        is_ng = _final_fail(row.result)
        model = (row.model_code or "").strip() or (row.prod_no or "").strip() or "未识别机种"
        purchase = (row.purchase_no or "").strip() or (row.prod_no or "").strip()

        if include_charts:
            hour_stats[tested.hour]["output"] += 1
            if is_ng:
                hour_stats[tested.hour]["ng"] += 1
            model_stats[model]["output"] += 1
            if is_ng:
                model_stats[model]["ng"] += 1
            else:
                model_stats[model]["pass"] += 1
            if is_ng:
                remark = (getattr(row, "aoi_remark", None) or "") or (row.defect_summary or "")
                tokens = parse_aoi_defect_tokens(remark)
                if tokens:
                    for kind, _ref in tokens:
                        defect_counter[kind or "其它"] += 1
                else:
                    defect_counter["其它"] += 1

        if not line_no or line_no not in stats_all:
            if include_charts:
                unmapped += 1
            continue

        def _bump(bucket: dict[str, dict[str, Any]]) -> None:
            st = bucket[line_no]
            st["output"] += 1
            if is_ng:
                st["ng"] += 1
            else:
                st["pass"] += 1
            if purchase and not st["top_purchase_no"]:
                st["top_purchase_no"] = purchase
            if model and model != "未识别机种" and not st["top_model"]:
                st["top_model"] = model

        _bump(stats_all)
        if is_day:
            _bump(stats_day)
        elif is_night:
            _bump(stats_night)

    lines_all = _finalize_lines(line_meta, stats_all)
    lines_day = _finalize_lines(line_meta, stats_day)
    lines_night = _finalize_lines(line_meta, stats_night)
    if shift_key == "day":
        lines_out = lines_day
    elif shift_key == "night":
        lines_out = lines_night
    else:
        lines_out = lines_all
    ng_rank: Counter[str] = Counter()
    for x in lines_out:
        if int(x.get("ng") or 0) > 0:
            ng_rank[str(x["display_name"])] += int(x["ng"])

    total_out = sum(x["output"] for x in lines_out)
    total_ng = sum(x["ng"] for x in lines_out)
    total_pass = sum(x["pass"] for x in lines_out)
    total_mo = sum(x["mo_count"] for x in lines_out)
    yield_rate = round((total_pass / total_out) * 100, 2) if total_out else None
    running_lines = sum(1 for x in lines_out if x["status"] == "running")

    model_rows = sorted(model_stats.items(), key=lambda kv: (-kv[1]["ng"], -kv[1]["output"]))[:12]
    model_defect = [
        {
            "model": name,
            "output": v["output"],
            "pass": v["pass"],
            "ng": v["ng"],
            "yield_rate": round((v["pass"] / v["output"]) * 100, 2) if v["output"] else None,
        }
        for name, v in model_rows
    ]

    plan_vs_actual = [
        {
            "line": x["display_name"],
            "plan": x.get("plan") or 0,
            "actual": x["output"],
        }
        for x in lines_out
    ]

    if shift_key == "day":
        hours = list(range(8, 20))
    elif shift_key == "night":
        hours = list(range(20, 24)) + list(range(0, 8))
    else:
        hours = list(range(24))
    efficiency_trend = []
    for h in hours:
        v = hour_stats.get(h) or {"output": 0, "ng": 0}
        out_h = int(v["output"])
        ng_h = int(v["ng"])
        pass_h = max(out_h - ng_h, 0)
        efficiency_trend.append(
            {
                "hour": f"{h:02d}:00",
                "output": out_h,
                "ng": ng_h,
                "yield_rate": round((pass_h / out_h) * 100, 2) if out_h else None,
                "target": _YIELD_TARGET,
            }
        )

    defect_dist = [{"name": k, "value": int(v)} for k, v in defect_counter.most_common(12)]
    anomaly_rank = [
        {"rank": i + 1, "name": name, "ng": int(n), "label": f"{name} 本站不良 {n}"}
        for i, (name, n) in enumerate(ng_rank.most_common(10))
    ]

    return {
        "date": the_day.isoformat(),
        "shift": shift_key,
        "shift_label": {"all": "全天", "day": "白班", "night": "夜班"}.get(shift_key, "全天"),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "yield_target": _YIELD_TARGET,
        "kpi": {
            "output": total_out,
            "pass": total_pass,
            "ng": total_ng,
            "yield_rate": yield_rate,
            "active_orders": total_mo,
            "running_lines": running_lines,
            "day_output": sum(x["output"] for x in lines_day),
            "night_output": sum(x["output"] for x in lines_night),
            "unmapped_aoi": unmapped,
        },
        "lines": lines_out,
        "day_shift_lines": lines_day,
        "night_shift_lines": lines_night,
        "charts": {
            "model_defect": model_defect,
            "plan_vs_actual": plan_vs_actual,
            "efficiency_trend": efficiency_trend,
            "defect_dist": defect_dist,
            "anomaly_rank": anomaly_rank,
        },
    }
