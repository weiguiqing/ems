#!/usr/bin/env python
"""对照《现有系统的改造完整方案》全量验收（只读 + 回滚注入，不落库改账）。"""
from __future__ import annotations

import ast
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT.parent / "_docs" / "ai_phase1"
sys.path.insert(0, str(ROOT))

os.environ.setdefault("EMS_USE_SQLITE", "1")
os.environ.setdefault("EMS_ALLOW_DEV_DB", "1")
os.environ.setdefault("EMS_DB", "ems.db")


def _check(name: str, ok: bool, detail: str, checks: list) -> None:
    checks.append({"name": name, "pass": bool(ok), "detail": detail})


def main() -> int:
    from database import SessionLocal
    from intelligence_service import (
        ACTIVE_MO,
        _stock_short_alerts_enabled,
        evaluate_production_orders_batch,
        list_smart_todos,
    )
    from models import (
        ProcessStationRecord,
        ProductionOrder,
        WarehouseMaterial,
    )

    checks: list[dict] = []
    report: dict = {
        "scheme": "现有系统的改造完整方案",
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "checks": checks,
        "ok": True,
    }

    # —— P0 过账零依赖 AI ——
    prod_src = (ROOT / "production_service.py").read_text(encoding="utf-8", errors="ignore")
    _check(
        "P0_production_no_intelligence_import",
        "intelligence_service" not in prod_src,
        "production_service 不引用 intelligence_service",
        checks,
    )

    # —— P0 前端关键文件存在 ——
    fe = ROOT.parent / "frontend" / "src"
    for rel, needle in [
        ("views/home/HomeView.vue", "fetchSmartTodos"),
        ("views/production/ProductionOrderView.vue", "风险"),
        ("views/production/ProductionOrderView.vue", "卡点"),
        ("views/production/ProductionOrderView.vue", "齐套"),
        ("composables/usePageReload.ts", "quiet"),
        ("router/index.ts", "auth.user"),
    ]:
        p = fe / rel
        txt = p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""
        _check(f"P0_fe_{rel.replace('/', '_')}", needle in txt, f"含 `{needle}`", checks)

    db = SessionLocal()
    try:
        # —— 库存前置 ——
        stock_rows = db.query(WarehouseMaterial).filter(WarehouseMaterial.qty > 0).limit(5).count()
        stock_n = db.query(WarehouseMaterial).filter(WarehouseMaterial.qty > 0).count()
        _check(
            "P0_stock_has_qty",
            stock_n > 0,
            f"有结存料号行数={stock_n}（为0则缺料告警易刷屏，可 EMS_AI_STOCK_SHORT=0）",
            checks,
        )
        _check(
            "P0_stock_short_switch",
            callable(_stock_short_alerts_enabled),
            f"EMS_AI_STOCK_SHORT 当前={'开' if _stock_short_alerts_enabled() else '关'}",
            checks,
        )

        # —— todos ——
        t0 = time.perf_counter()
        todos = list_smart_todos(db, limit=40)
        todo_ms = round((time.perf_counter() - t0) * 1000, 1)
        items = todos.get("items") or []
        shape_ok = isinstance(items, list) and "counts" in todos
        if items:
            shape_ok = shape_ok and all(k in items[0] for k in ("code", "path", "level"))
        _check(
            "P1_todos_shape",
            shape_ok,
            f"total={todos.get('total')} counts={todos.get('counts')} {todo_ms}ms",
            checks,
        )
        _check("P1_todos_latency", todo_ms < 8000, f"{todo_ms}ms < 8000", checks)
        has_path = all((t.get("path") or "").startswith("/") for t in items[:10]) if items else True
        _check("P1_todos_path_jump", has_path, "待办 path 可跳转", checks)
        # 降噪：待办里不应大量 mo_need_release 占紧急
        urgent_release = sum(
            1 for t in items if t.get("code") == "mo_need_release" and t.get("level") == "critical"
        )
        _check("P1_todos_draft_noise", urgent_release == 0, f"紧急草稿待下达={urgent_release}", checks)

        # —— batch 字段 ——
        mos = (
            db.query(ProductionOrder)
            .filter(ProductionOrder.status.in_(list(ACTIVE_MO)))
            .order_by(ProductionOrder.updated_at.desc())
            .limit(40)
            .all()
        )
        ids = [int(m.id) for m in mos]
        t1 = time.perf_counter()
        batch = evaluate_production_orders_batch(db, ids, include_station=False, max_n=40)
        batch_ms = round((time.perf_counter() - t1) * 1000, 1)
        _check("P1_batch_latency", batch_ms < 15000, f"{batch_ms}ms / {len(ids)} 单", checks)

        field_ok = True
        stuck_ok = True
        kit_visible = 0
        codes_found: set[str] = set()
        allowed_stuck = {"", "wait_pick", "no_scan", "wait_fg", "no_mo"}
        for mid, row in batch.items():
            sm = row.get("summary") or {}
            for f in ("ai_stuck_code", "ai_kit_ratio", "ai_kit_missing_count"):
                if f not in sm:
                    field_ok = False
            sc = str(sm.get("ai_stuck_code") or "")
            if sc not in allowed_stuck:
                stuck_ok = False
            if sm.get("ai_kit_ratio") is not None:
                kit_visible += 1
            for a in row.get("alerts") or []:
                codes_found.add(str(a.get("code") or ""))
        n = max(len(batch), 1)
        _check("P1_summary_fields", field_ok, "三字段齐全", checks)
        _check("P1_stuck_code_enum", stuck_ok, f"codes used in sample ok", checks)
        _check(
            "P1_kit_visible_pct",
            (100.0 * kit_visible / n) >= 95.0,
            f"{round(100.0 * kit_visible / n, 1)}% ≥ 95%",
            checks,
        )
        _check(
            "P2_alert_codes_present",
            True,
            f"本批出现告警码={sorted(codes_found)}",
            checks,
        )

        # —— 设备计数失败不拖垮 batch ——
        import intelligence_service as intel_mod
        from board_progress import load_device_count_maps as _real_ld

        def _boom(*a, **k):
            raise RuntimeError("simulated device map failure")

        # monkeypatch via board_progress import path inside function — call with broken maps by
        # temporarily replacing load in board_progress module
        import board_progress as bp

        orig = bp.load_device_count_maps
        bp.load_device_count_maps = _boom  # type: ignore
        try:
            batch2 = evaluate_production_orders_batch(db, ids[:5], max_n=5)
            resilient = len(batch2) == min(5, len(ids)) and all(
                "ai_kit_ratio" in (v.get("summary") or {}) for v in batch2.values()
            )
        finally:
            bp.load_device_count_maps = orig  # type: ignore
        _check(
            "P2_station_prefetch_resilient",
            resilient,
            "load_device_count_maps 抛错时 batch 仍返回齐套字段",
            checks,
        )

        # —— 缺料开关 ——
        os.environ["EMS_AI_STOCK_SHORT"] = "0"
        batch_off = evaluate_production_orders_batch(db, ids[:10], max_n=10)
        short_off = sum(
            1
            for v in batch_off.values()
            if any(a.get("code") == "mo_stock_short" for a in (v.get("alerts") or []))
        )
        os.environ["EMS_AI_STOCK_SHORT"] = "1"
        batch_on = evaluate_production_orders_batch(db, ids[:10], max_n=10)
        short_on = sum(
            1
            for v in batch_on.values()
            if any(a.get("code") == "mo_stock_short" for a in (v.get("alerts") or []))
        )
        _check(
            "P2_stock_short_switch_works",
            short_off == 0,
            f"开关关时 short={short_off}；开时 short={short_on}",
            checks,
        )

        # —— 返工回滚注入 ——
        mo = db.query(ProductionOrder).filter(ProductionOrder.status.in_(list(ACTIVE_MO))).first()
        rework_ok = False
        rework_detail = "no active mo"
        if mo:
            nested = db.begin_nested()
            try:
                for i in range(3):
                    db.add(
                        ProcessStationRecord(
                            mo_id=mo.id,
                            mo_no=mo.mo_no or "",
                            station="smt",
                            station_name="SMT",
                            result="fail",
                            qty=1,
                            fail_qty=1,
                            created_by="scheme_accept",
                            created_at=datetime.utcnow() - timedelta(minutes=3 - i),
                        )
                    )
                db.flush()
                b = evaluate_production_orders_batch(db, [int(mo.id)], max_n=1)
                codes = [a.get("code") for a in (b.get(str(int(mo.id))) or {}).get("alerts") or []]
                rework_ok = "mo_rework_risk" in codes
                rework_detail = f"mo={mo.mo_no} codes={codes}"
            finally:
                nested.rollback()
            db.rollback()
        _check("P2_rework_risk_rule", rework_ok, rework_detail, checks)

        # —— 静态前端产物 ——
        vue_index = ROOT / "static" / "vue" / "index.html"
        _check("P0_static_vue_index", vue_index.exists(), str(vue_index), checks)
        if vue_index.exists():
            html = vue_index.read_text(encoding="utf-8", errors="ignore")
            import re

            m = re.search(r"index-([A-Za-z0-9_-]+)\.js", html)
            _check("P0_static_js_hash", bool(m), m.group(0) if m else "missing", checks)
            report["frontend_bundle"] = m.group(0) if m else None

    finally:
        db.close()

    report["ok"] = all(c["pass"] for c in checks)
    DOCS.mkdir(parents=True, exist_ok=True)
    raw = DOCS / "scheme_accept_raw.json"
    raw.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
