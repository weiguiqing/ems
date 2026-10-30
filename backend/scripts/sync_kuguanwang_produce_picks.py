"""同步库管王生产领料到 EMS。

用法:
  python scripts/sync_kuguanwang_produce_picks.py --max-pages 2
  python scripts/sync_kuguanwang_produce_picks.py --keep-retrying --page-size 50
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database import SessionLocal
from kuguanwang_client import KuguanwangClient
from kuguanwang_produce_sync import KGW_BY, sync_produce_picks
from models import ProdMaterialDoc

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("sync_kgw_produce_picks")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=0, help="0=全部（约 5.2 万单）")
    ap.add_argument("--start-page", type=int, default=1)
    ap.add_argument("--page-size", type=int, default=50)
    ap.add_argument("--no-details", action="store_true")
    ap.add_argument("--keep-retrying", action="store_true")
    args = ap.parse_args()

    client = KuguanwangClient(timeout=90)
    print(f"Token loaded: {bool(client.token)} len={len(client.token)}")
    attempt = 0
    while True:
        attempt += 1
        db = SessionLocal()
        try:
            start = args.start_page
            if args.keep_retrying:
                n = (
                    db.query(ProdMaterialDoc)
                    .filter(ProdMaterialDoc.created_by == KGW_BY, ProdMaterialDoc.kind == "issue")
                    .count()
                )
                start = max(args.start_page, n // max(1, args.page_size))
                logger.info("续传 attempt=%s picks=%s start_page=%s", attempt, n, start)
            result = sync_produce_picks(
                db,
                client,
                page_size=args.page_size,
                max_pages=args.max_pages,
                start_page=start,
                with_details=not args.no_details,
            )
            db.commit()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            break
        except Exception as e:
            logger.exception("同步失败 attempt=%s: %s", attempt, e)
            db.rollback()
            if not args.keep_retrying:
                raise
            wait = min(120, 10 * attempt)
            logger.info("等待 %ss 后重试…", wait)
            time.sleep(wait)
        finally:
            db.close()
            client.close()


if __name__ == "__main__":
    main()
