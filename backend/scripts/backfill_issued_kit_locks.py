"""已领料在产未锁 → 补记已锁+齐套（不占库）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from database import SessionLocal
from mc_kitting_lock import backfill_issued_as_locked_ready


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit-so", type=int, default=5000)
    args = ap.parse_args()
    db = SessionLocal()
    try:
        out = backfill_issued_as_locked_ready(
            db,
            limit_so=args.limit_so,
            dry_run=bool(args.dry_run),
        )
        if not args.dry_run:
            db.commit()
        print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
