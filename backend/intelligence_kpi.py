"""AI 效果周报：供接口推送与脚本落盘共用。"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from intelligence_service import (
    ACTIVE_MO,
    ACTIVE_SO,
    evaluate_production_orders_batch,
    list_smart_todos,
    so_in_todo_window,
)
from models import ErpSalesOrder, ErpSalesOrderLine, ProductionOrder


def _parse_day(s: str) -> Optional[datetime]:
    t = (s or "").strip()[:10]
    if not t:
        return None
    try:
        return datetime.strptime(t, "%Y-%m-%d")
    except ValueError:
        return None


def build_kpi_weekly(db: Session, *, persist: bool = False) -> dict[str, Any]:
    now = datetime.utcnow()
    week_ago = now - timedelta(days=7)
    report: dict[str, Any] = {
        "generated_at": now.isoformat() + "Z",
        "window_days": 7,
        "metrics": {},
        "ok": True,
        "persisted_files": [],
    }

    todos = list_smart_todos(db, limit=100)
    items = todos.get("items") or []
    by_code = Counter(t.get("code") for t in items)
    by_level = Counter(t.get("level") for t in items)
    report["metrics"]["todo_total"] = int(todos.get("total") or len(items))
    report["metrics"]["todo_by_level"] = dict(by_level)
    report["metrics"]["todo_by_code"] = dict(by_code)

    overdue_days: list[float] = []
    sos = (
        db.query(ErpSalesOrder)
        .filter(ErpSalesOrder.status.in_(list(ACTIVE_SO)))
        .limit(300)
        .all()
    )
    for so in sos:
        d = _parse_day(str(so.delivery_date or ""))
        if not d or d.date() >= now.date():
            continue
        lines = db.query(ErpSalesOrderLine).filter(ErpSalesOrderLine.so_id == so.id).all()
        ordered = sum(float(ln.qty or 0) for ln in lines)
        shipped = sum(float(ln.shipped_qty or 0) for ln in lines)
        if ordered > 0 and shipped + 1e-6 < ordered and so_in_todo_window(so, lines):
            overdue_days.append((now.date() - d.date()).days)
    report["metrics"]["overdue_open_so_count"] = len(overdue_days)
    report["metrics"]["overdue_avg_days"] = (
        round(sum(overdue_days) / len(overdue_days), 1) if overdue_days else 0
    )

    mos = (
        db.query(ProductionOrder)
        .filter(ProductionOrder.status.in_(list(ACTIVE_MO)))
        .order_by(ProductionOrder.updated_at.desc())
        .limit(200)
        .all()
    )
    ids = [int(m.id) for m in mos]
    batch = evaluate_production_orders_batch(db, ids, include_station=False, max_n=200)
    stuck_c: Counter = Counter()
    kit_missing_n = 0
    kit_known = 0
    stock_short = 0
    station = 0
    rework = 0
    for row in batch.values():
        sm = row.get("summary") or {}
        if sm.get("ai_kit_ratio") is not None:
            kit_known += 1
        if int(sm.get("ai_kit_missing_count") or 0) > 0:
            kit_missing_n += 1
        stuck_c[str(sm.get("ai_stuck_code") or "")] += 1
        codes = {a.get("code") for a in (row.get("alerts") or [])}
        if "mo_stock_short" in codes:
            stock_short += 1
        if "mo_station" in codes:
            station += 1
        if "mo_rework_risk" in codes:
            rework += 1

    n = max(len(batch), 1)
    report["metrics"]["active_mo_sampled"] = len(batch)
    report["metrics"]["kit_ratio_visible_pct"] = round(100.0 * kit_known / n, 1)
    report["metrics"]["kit_missing_mo_count"] = kit_missing_n
    report["metrics"]["stock_short_alert_count"] = stock_short
    report["metrics"]["station_stuck_alert_count"] = station
    report["metrics"]["rework_risk_alert_count"] = rework
    report["metrics"]["stuck_code_dist"] = dict(stuck_c)
    report["metrics"]["mo_updated_last_7d"] = sum(
        1 for m in mos if m.updated_at and m.updated_at >= week_ago
    )
    report["targets_ref"] = {
        "overdue_discover_min": "工作时段 ≤15 分钟（需对照上线前人工发现时长）",
        "kit_visible_pct": "≥95%",
        "stock_short_vs_blank_issue": "领料失败/空手发料较上线前 ↓≥40%",
        "station_discover_min": "≤30 分钟（对照班后发现）",
        "rework_miss_pct": "漏报批次 ↓≥60%",
    }

    stamp = now.strftime("%Y%m%d")
    report["stamp"] = stamp
    report["markdown"] = _to_markdown(report, stamp)

    if persist:
        out_dir = Path(__file__).resolve().parents[1] / "_docs" / "ai_phase1"
        out_dir.mkdir(parents=True, exist_ok=True)
        raw = out_dir / f"kpi_weekly_{stamp}.json"
        md = out_dir / f"kpi_weekly_{stamp}.md"
        # 落盘不含超大 markdown 重复时可精简；保留完整 report
        dump = {k: v for k, v in report.items() if k != "markdown"}
        dump["markdown"] = report["markdown"]
        raw.write_text(json.dumps(dump, ensure_ascii=False, indent=2), encoding="utf-8")
        md.write_text(report["markdown"], encoding="utf-8")
        report["persisted_files"] = [str(raw), str(md)]

    return report


def _to_markdown(report: dict[str, Any], stamp: str) -> str:
    m = report.get("metrics") or {}
    return "\n".join(
        [
            f"# AI 效果周报 {stamp}",
            "",
            f"生成时间（UTC）：{report.get('generated_at')}",
            "",
            "| 指标 | 本周快照 |",
            "|---|---|",
            f"| 待办条数 | {m.get('todo_total')} |",
            f"| 待办紧急/关注 | {m.get('todo_by_level')} |",
            f"| 交期已过未闭环销售单 | {m.get('overdue_open_so_count')}（平均逾期 {m.get('overdue_avg_days')} 天） |",
            f"| 活跃加工单抽样 | {m.get('active_mo_sampled')} |",
            f"| 齐套率可见比例 | {m.get('kit_ratio_visible_pct')}% |",
            f"| 缺料项>0 的加工单 | {m.get('kit_missing_mo_count')} |",
            f"| 缺料告警数 | {m.get('stock_short_alert_count')} |",
            f"| 工序卡点告警数 | {m.get('station_stuck_alert_count')} |",
            f"| 返工风险告警数 | {m.get('rework_risk_alert_count')} |",
            f"| 卡点码分布 | {m.get('stuck_code_dist')} |",
            "",
            "对照目标见 JSON `targets_ref`；连续 4 周导出后与上线前基线对比。",
            "",
        ]
    )
