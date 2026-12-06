# -*- coding: utf-8 -*-
"""CLI：AOI 挂单检测 / 纠偏（打印权威、机台工单回填、程序名面别）。

用法：
  python scripts/aoi_order_integrity.py --days 30
  python scripts/aoi_order_integrity.py --days 30 --fix
  python scripts/aoi_order_integrity.py --days 30 --fix --yes
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from database import SessionLocal
from aoi_order_integrity import audit_aoi_order_integrity, fix_aoi_order_integrity

OUT_DIR = ROOT / "data" / "audit"


def main() -> int:
    ap = argparse.ArgumentParser(description="AOI order integrity audit/fix")
    ap.add_argument("--days", type=int, default=30, help="回看天数，0=全库")
    ap.add_argument("--limit", type=int, default=50000)
    ap.add_argument("--fix", action="store_true", help="执行纠偏（默认仅检测）")
    ap.add_argument("--yes", action="store_true", help="纠偏时跳过确认")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    days = None if int(args.days or 0) <= 0 else int(args.days)

    db = SessionLocal()
    try:
        if args.fix:
            if not args.yes:
                dry = fix_aoi_order_integrity(
                    db, days=days, limit=args.limit, dry_run=True
                )
                print(
                    f"DRY planned_rows={dry['planned_rows']} "
                    f"by_kind={dry.get('by_kind')}"
                )
                print("Re-run with --fix --yes to apply.")
                out = OUT_DIR / f"aoi_integrity_dry_{ts}.json"
                out.write_text(
                    json.dumps(dry, ensure_ascii=False, indent=2, default=str),
                    encoding="utf-8",
                )
                print(f"JSON: {out}")
                return 0
            result = fix_aoi_order_integrity(
                db, days=days, limit=args.limit, dry_run=False
            )
            print(
                f"FIXED side={result.get('side_fixed')} "
                f"print={result.get('print_fixed')} "
                f"prod={result.get('prod_fixed')} "
                f"by_kind={result.get('by_kind')}"
            )
            out = OUT_DIR / f"aoi_integrity_fix_{ts}.json"
        else:
            result = audit_aoi_order_integrity(db, days=days, limit=args.limit)
            print(
                f"AUDIT scanned={result['scanned']} issues={result['issue_count']} "
                f"auto={result['auto_count']} print_hit={result['print_hit_count']} "
                f"by_kind={result['by_kind']}"
            )
            for kind, n in sorted((result.get("by_kind") or {}).items()):
                print(f"  {kind}: {n}")
            out = OUT_DIR / f"aoi_integrity_audit_{ts}.json"
        out.write_text(
            json.dumps(result, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        print(f"JSON: {out}")
        return 0
    finally:
        try:
            db.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
