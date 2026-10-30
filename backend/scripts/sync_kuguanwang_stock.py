"""同步库管王库存数量到 EMS（按仓名→客户货主）。

用法:
  python scripts/sync_kuguanwang_stock.py --max-pages 2
  python scripts/sync_kuguanwang_stock.py --keep-retrying
  python scripts/sync_kuguanwang_stock.py --include-zero
  python scripts/sync_kuguanwang_stock.py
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
from kuguanwang_stock_sync import sync_stock_qty

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("sync_kgw_stock")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=0, help="0=全部（约 10 万货品）")
    ap.add_argument("--start-page", type=int, default=1)
    ap.add_argument("--page-size", type=int, default=200)
    ap.add_argument("--include-zero", action="store_true", help="连零库存也写入")
    ap.add_argument("--keep-retrying", action="store_true")
    ap.add_argument(
        "--keep-legacy-kgw",
        action="store_true",
        help="保留旧 kgw 货主快照（默认全量同步时清零，避免齐套双计）",
    )
    args = ap.parse_args()

    client = KuguanwangClient(timeout=90)
    print(f"Token loaded: {bool(client.token)} len={len(client.token)}")
    attempt = 0
    while True:
        attempt += 1
        db = SessionLocal()
        try:
            result = sync_stock_qty(
                db,
                client,
                page_size=args.page_size,
                max_pages=args.max_pages,
                start_page=args.start_page,
                only_nonzero=not args.include_zero,
                clear_legacy_kgw=not args.keep_legacy_kgw,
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
