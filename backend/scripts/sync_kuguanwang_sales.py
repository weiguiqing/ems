"""同步库管王销售订单到 EMS。

用法:
  python scripts/sync_kuguanwang_sales.py
  python scripts/sync_kuguanwang_sales.py --max-pages 5
  python scripts/sync_kuguanwang_sales.py --start-page 10 --keep-retrying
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
from kuguanwang_sales_sync import (
    backfill_bom_customers_from_sales,
    backfill_customer_po,
    backfill_goods_category,
    backfill_so_customer_codes,
    rebind_unbound_sales_lines,
    sync_sales_orders,
)
from models import ErpSalesOrder

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("sync_kgw_sales")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=0, help="0=全部")
    ap.add_argument("--start-page", type=int, default=1)
    ap.add_argument("--page-size", type=int, default=50)
    ap.add_argument(
        "--min-doc-date",
        default="",
        help="仅同步开单日≥该日（YYYY-MM-DD）；空则读 srm_config.kuguanwang_sales.min_doc_date",
    )
    ap.add_argument("--no-details", action="store_true", help="只同步单头，不拉明细")
    ap.add_argument("--keep-retrying", action="store_true")
    ap.add_argument("--po-only", action="store_true", help="只回填客户订单号")
    ap.add_argument("--category-only", action="store_true", help="只回填货品类别(catalogName)")
    ap.add_argument("--tax-only", action="store_true", help="只回填税率")
    args = ap.parse_args()

    min_doc_date = (args.min_doc_date or "").strip()[:10]
    if not min_doc_date:
        try:
            from config import load_config

            min_doc_date = ((load_config().get("kuguanwang_sales") or {}).get("min_doc_date") or "").strip()[:10]
        except Exception:
            min_doc_date = ""

    client = KuguanwangClient(timeout=90)
    print(f"Token loaded: {bool(client.token)} len={len(client.token)}")
    attempt = 0
    while True:
        attempt += 1
        db = SessionLocal()
        try:
            if args.po_only:
                result = backfill_customer_po(db, client, page_size=args.page_size, max_pages=args.max_pages)
                db.commit()
                print(json.dumps(result, ensure_ascii=False, indent=2))
                break
            if args.category_only:
                result = backfill_goods_category(db, client, max_orders=args.max_pages * args.page_size if args.max_pages else 0)
                db.commit()
                print(json.dumps(result, ensure_ascii=False, indent=2))
                break
            if args.tax_only:
                from kuguanwang_sales_sync import backfill_tax_rates_from_kgw

                result = backfill_tax_rates_from_kgw(db, client)
                db.commit()
                print(json.dumps(result, ensure_ascii=False, indent=2))
                break
            start = args.start_page
            if args.keep_retrying:
                n = db.query(ErpSalesOrder).filter(ErpSalesOrder.order_kind == "kgw_import").count()
                # 按页估算断点（每页 page_size）
                start = max(1, n // max(1, args.page_size))
                logger.info("续传 attempt=%s kgw_orders=%s start_page=%s", attempt, n, start)
            result = sync_sales_orders(
                db,
                client,
                page_size=args.page_size,
                max_pages=args.max_pages,
                start_page=start,
                with_details=not args.no_details,
                min_doc_date=min_doc_date,
            )
            bf = backfill_bom_customers_from_sales(db)
            cc = backfill_so_customer_codes(db)
            rb = rebind_unbound_sales_lines(db, min_doc_date=min_doc_date)
            db.commit()
            result["bom_backfill"] = bf
            result["customer_code_backfill"] = cc
            result["rebind"] = rb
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
