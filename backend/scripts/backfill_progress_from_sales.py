"""把销售订单 / 加工单回填到生产进度板，并补齐工单号。

用法:
  python scripts/backfill_progress_from_sales.py
  python scripts/backfill_progress_from_sales.py --only-with-mo
  python scripts/backfill_progress_from_sales.py --fill-workorders-only
  python scripts/backfill_progress_from_sales.py --limit 500
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database import SessionLocal
from progress_bridge_service import (
    backfill_progress_from_mos,
    backfill_progress_from_sales,
    fill_missing_workorder_nos,
    workorder_coverage_report,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("backfill_progress")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only-with-mo", action="store_true", help="只回填已有对应加工单的销售行")
    ap.add_argument("--fill-workorders-only", action="store_true", help="只补空工单号，不重建进度行")
    ap.add_argument("--limit", type=int, default=0, help="最多写入条数，0=不限")
    ap.add_argument("--commit-every", type=int, default=500)
    args = ap.parse_args()

    db = SessionLocal()
    try:
        before = workorder_coverage_report(db)
        logger.info("回填前覆盖率 %s", before)
        out: dict = {"before": before}
        if not args.fill_workorders_only:
            so_result = backfill_progress_from_sales(
                db,
                only_with_mo=args.only_with_mo,
                commit_every=args.commit_every,
                limit=args.limit,
            )
            db.commit()
            mo_result = backfill_progress_from_mos(
                db, only_linked=True, commit_every=args.commit_every, limit=args.limit
            )
            db.commit()
            out["sales"] = so_result
            out["mos"] = mo_result
        filled = fill_missing_workorder_nos(
            db, only_incomplete=True, commit_every=max(args.commit_every, 1000), limit=args.limit
        )
        db.commit()
        after = workorder_coverage_report(db)
        out["fill_workorders"] = filled
        out["after"] = after
        print(json.dumps(out, ensure_ascii=False, indent=2))
        logger.info("完成 linkable覆盖 %s%% → %s%%", before.get("linkable_coverage_pct"), after.get("linkable_coverage_pct"))
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
