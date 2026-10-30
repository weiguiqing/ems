#!/usr/bin/env python
"""第一期 AI 增量：字段/批量/待办 API 自检（只读，不写库）。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import SessionLocal
from intelligence_service import evaluate_production_orders_batch, list_smart_todos
from models import ProductionOrder


def main() -> int:
    report: dict = {"ok": True, "checks": [], "samples": {}}
    db = SessionLocal()
    try:
        mos = (
            db.query(ProductionOrder)
            .filter(ProductionOrder.status.in_(["draft", "released", "issuing", "in_process", "qa"]))
            .order_by(ProductionOrder.updated_at.desc())
            .limit(20)
            .all()
        )
        ids = [int(m.id) for m in mos]
        t0 = time.perf_counter()
        batch = evaluate_production_orders_batch(db, ids, include_station=False, max_n=20)
        ms = round((time.perf_counter() - t0) * 1000, 1)

        has_stuck = 0
        has_kit = 0
        stuck_codes: dict[str, int] = {}
        for mid, row in batch.items():
            sm = row.get("summary") or {}
            if "ai_stuck_code" not in sm or "ai_kit_ratio" not in sm or "ai_kit_missing_count" not in sm:
                report["ok"] = False
                report["checks"].append(
                    {"name": "summary_fields", "pass": False, "detail": f"mo={mid} missing fields"}
                )
                break
            code = str(sm.get("ai_stuck_code") or "")
            if code:
                has_stuck += 1
                stuck_codes[code] = stuck_codes.get(code, 0) + 1
            if sm.get("ai_kit_ratio") is not None:
                has_kit += 1
        else:
            report["checks"].append(
                {
                    "name": "summary_fields",
                    "pass": True,
                    "detail": f"n={len(batch)} stuck_nonempty={has_stuck} kit={has_kit}",
                }
            )

        report["checks"].append(
            {
                "name": "batch_latency_ms",
                "pass": ms < 8000,
                "detail": f"{ms}ms for {len(ids)} mos",
            }
        )
        if ms >= 8000:
            report["ok"] = False

        allowed = {"", "wait_pick", "no_scan", "wait_fg", "no_mo"}
        bad = [c for c in stuck_codes if c not in allowed]
        report["checks"].append(
            {
                "name": "stuck_code_enum",
                "pass": not bad,
                "detail": f"codes={stuck_codes} bad={bad}",
            }
        )
        if bad:
            report["ok"] = False

        t1 = time.perf_counter()
        todos = list_smart_todos(db, limit=40)
        todo_ms = round((time.perf_counter() - t1) * 1000, 1)
        items = todos.get("items") or []
        report["checks"].append(
            {
                "name": "smart_todos",
                "pass": isinstance(items, list) and "counts" in todos,
                "detail": f"total={todos.get('total')} counts={todos.get('counts')} {todo_ms}ms",
            }
        )
        if not (isinstance(items, list) and "counts" in todos):
            report["ok"] = False

        # 抽样 3 条
        sample_ids = list(batch.keys())[:3]
        report["samples"] = {k: batch[k].get("summary") for k in sample_ids}
        report["todo_sample"] = items[:3]
        report["batch_ms"] = ms
        report["todo_ms"] = todo_ms
    finally:
        db.close()

    out_dir = ROOT.parent / "_docs" / "ai_phase1"
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_path = out_dir / "test_raw_phase1.json"
    raw_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
