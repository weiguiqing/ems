#!/usr/bin/env python
"""AI 效果周报 CLI（落盘到 _docs/ai_phase1）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import SessionLocal
from intelligence_kpi import build_kpi_weekly


def main() -> int:
    db = SessionLocal()
    try:
        report = build_kpi_weekly(db, persist=True)
    finally:
        db.close()
    print(json.dumps({k: report[k] for k in ("generated_at", "metrics", "persisted_files", "ok")}, ensure_ascii=False, indent=2))
    for p in report.get("persisted_files") or []:
        print(f"Wrote {p}")
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
