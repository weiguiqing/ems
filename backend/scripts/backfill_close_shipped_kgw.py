"""把库管王导入且行已出齐的销售订单关账（status→closed）。

原则：
- 只处理 order_kind=kgw_import（或有 kgw_id）
- 必须全部明细行 shipped_qty >= qty（有行）
- 不生成出库/发货单据
- 默认 dry-run，加 --commit 才写库

用法:
  python scripts/backfill_close_shipped_kgw.py
  python scripts/backfill_close_shipped_kgw.py --commit
  python scripts/backfill_close_shipped_kgw.py --commit --limit 500
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from database import SessionLocal

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("backfill_close_shipped_kgw")


ELIGIBLE_SQL = """
SELECT so.id, so.so_no, so.status, so.status_name,
       COALESCE(SUM(ln.qty), 0) AS qty,
       COALESCE(SUM(ln.shipped_qty), 0) AS shipped
FROM erp_sales_orders so
JOIN erp_sales_order_lines ln ON ln.so_id = so.id
WHERE so.status NOT IN ('closed', 'void', 'done')
  AND (so.order_kind = 'kgw_import' OR so.kgw_id IS NOT NULL)
GROUP BY so.id
HAVING COALESCE(SUM(ln.qty), 0) > 0
   AND COALESCE(SUM(ln.shipped_qty), 0) + 1e-6 >= COALESCE(SUM(ln.qty), 0)
ORDER BY so.id
"""


def _commit_with_retry(db, retries: int) -> None:
    for attempt in range(max(retries, 1)):
        try:
            db.commit()
            return
        except OperationalError:
            db.rollback()
            time.sleep(0.5 * (attempt + 1))
    db.commit()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit", action="store_true", help="真正写库；默认只预览")
    ap.add_argument("--limit", type=int, default=0, help="最多处理条数，0=不限")
    ap.add_argument("--batch-size", type=int, default=100)
    ap.add_argument("--sample", type=int, default=10)
    ap.add_argument("--retries", type=int, default=10)
    args = ap.parse_args()

    db = SessionLocal()
    closed = 0
    errors = 0
    samples: list[dict] = []

    try:
        db.execute(text("PRAGMA busy_timeout = 120000"))
        rows = db.execute(text(ELIGIBLE_SQL)).mappings().all()
        if args.limit and args.limit > 0:
            rows = rows[: args.limit]
        eligible = len(rows)
        logger.info("eligible_fully_shipped=%s dry_run=%s", eligible, not args.commit)
        for r in rows[: args.sample]:
            samples.append(
                {
                    "id": r["id"],
                    "so_no": r["so_no"],
                    "status": r["status"],
                    "status_name": r["status_name"],
                    "qty": float(r["qty"] or 0),
                    "shipped": float(r["shipped"] or 0),
                }
            )

        if not args.commit:
            out = {
                "dry_run": True,
                "eligible_fully_shipped": eligible,
                "closed": 0,
                "errors": 0,
                "samples": samples,
            }
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return

        now = datetime.utcnow().isoformat(sep=" ", timespec="microseconds")
        ids = [int(r["id"]) for r in rows]
        batch = max(args.batch_size, 1)
        for i in range(0, len(ids), batch):
            chunk = ids[i : i + batch]
            placeholders = ",".join(str(x) for x in chunk)
            sql = text(
                f"UPDATE erp_sales_orders "
                f"SET status='closed', status_name=:sn, updated_at=:ts "
                f"WHERE id IN ({placeholders}) AND status NOT IN ('closed','void')"
            )
            ok = False
            for attempt in range(max(args.retries, 1)):
                try:
                    res = db.execute(sql, {"sn": "已关闭", "ts": now})
                    _commit_with_retry(db, args.retries)
                    closed += int(res.rowcount or 0)
                    ok = True
                    break
                except OperationalError as exc:
                    db.rollback()
                    logger.warning("batch lock retry %s: %s", attempt + 1, exc)
                    time.sleep(0.6 * (attempt + 1))
            if not ok:
                errors += len(chunk)
                logger.error("batch failed ids=%s..%s", chunk[0], chunk[-1])
            else:
                logger.info("closed=%s / %s", closed, eligible)

        out = {
            "dry_run": False,
            "eligible_fully_shipped": eligible,
            "closed": closed,
            "errors": errors,
            "samples": samples,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        logger.info("完成 %s", {k: out[k] for k in out if k != "samples"})
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
