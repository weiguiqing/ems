"""从库管王同步主数据到 EMS。

用法（backend + venv）:
  python scripts/sync_kuguanwang_master.py
  python scripts/sync_kuguanwang_master.py --no-boms
  python scripts/sync_kuguanwang_master.py --goods-max-pages 2 --bom-max-pages 1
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

import time

from database import SessionLocal
from kuguanwang_client import KuguanwangClient
from kuguanwang_master_sync import sync_all_master
from models import ErpStockProduct

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("sync_kuguanwang")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-customers", action="store_true")
    ap.add_argument("--no-warehouses", action="store_true")
    ap.add_argument("--no-employees", action="store_true")
    ap.add_argument("--no-goods", action="store_true")
    ap.add_argument("--no-boms", action="store_true")
    ap.add_argument("--no-bom-details", action="store_true", help="只同步 BOM 头，不拉明细")
    ap.add_argument("--goods-only", action="store_true", help="只续传货品（跳过客户/仓库/员工/BOM）")
    ap.add_argument("--customers-only", action="store_true", help="只同步客户档案")
    ap.add_argument("--goods-max-pages", type=int, default=0, help="0=全部")
    ap.add_argument("--bom-max-pages", type=int, default=0, help="0=全部")
    ap.add_argument("--goods-start-page", type=int, default=1)
    ap.add_argument("--keep-retrying", action="store_true", help="网络失败后按当前库内数量断点重试直到完成")
    ap.add_argument("--goods-page-size", type=int, default=100)
    args = ap.parse_args()

    if args.goods_only:
        args.no_customers = args.no_warehouses = args.no_employees = args.no_boms = True
        args.no_goods = False
        args.keep_retrying = True
    if args.customers_only:
        args.no_warehouses = args.no_employees = args.no_goods = args.no_boms = True
        args.no_customers = False
        args.keep_retrying = False

    client = KuguanwangClient(timeout=90)
    print(f"Token loaded: {bool(client.token)} len={len(client.token)}")
    page_size = max(20, int(args.goods_page_size or 100))
    attempt = 0
    while True:
        attempt += 1
        db = SessionLocal()
        try:
            start_page = args.goods_start_page
            if args.keep_retrying and not args.no_goods:
                n = db.query(ErpStockProduct).count()
                # 往回一页，避免断在页中丢失
                start_page = max(1, n // page_size)
                logger.info("续传 attempt=%s products=%s start_page=%s", attempt, n, start_page)
            result = sync_all_master(
                db,
                client,
                include_customers=not args.no_customers,
                include_warehouses=not args.no_warehouses,
                include_employees=not args.no_employees,
                include_goods=not args.no_goods,
                include_boms=not args.no_boms,
                goods_max_pages=args.goods_max_pages,
                bom_max_pages=args.bom_max_pages,
                bom_with_details=not args.no_bom_details,
                goods_start_page=start_page,
                goods_page_size=page_size,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            break
        except Exception as e:
            logger.exception("同步失败 attempt=%s: %s", attempt, e)
            if not args.keep_retrying:
                raise
            wait = min(120, 10 * attempt)
            logger.info("等待 %ss 后断点重试…", wait)
            time.sleep(wait)
            # 后续轮次只续货品，避免反复拉客户等
            args.no_customers = args.no_warehouses = args.no_employees = True
        finally:
            db.close()


if __name__ == "__main__":
    main()
