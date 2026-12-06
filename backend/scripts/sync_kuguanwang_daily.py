"""库管王日链路：启用 BOM → 销售增量 → 未绑行回绑。

默认销售按本地已有库管王单的最大开单日增量；--min-doc-date 可强制指定起点（全量窗口）。

用法:
  python scripts/sync_kuguanwang_daily.py
  python scripts/sync_kuguanwang_daily.py --bom-max-pages 2
  python scripts/sync_kuguanwang_daily.py --skip-bom
  python scripts/sync_kuguanwang_daily.py --skip-sales
  python scripts/sync_kuguanwang_daily.py --min-doc-date 2026-11-23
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

from config import load_config
from database import SessionLocal
from kuguanwang_client import KuguanwangClient
from kuguanwang_master_sync import sync_boms
from kuguanwang_sales_sync import (
    backfill_bom_customers_from_sales,
    backfill_so_customer_codes,
    rebind_unbound_sales_lines,
    resolve_sales_sync_min_doc_date,
    sync_sales_orders,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("sync_kgw_daily")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-bom", action="store_true")
    ap.add_argument("--skip-sales", action="store_true")
    ap.add_argument("--bom-max-pages", type=int, default=None, help="覆盖配置；0=全部")
    ap.add_argument("--bom-page-size", type=int, default=None)
    ap.add_argument("--sales-page-size", type=int, default=None)
    ap.add_argument(
        "--min-doc-date",
        default="",
        help="强制销售起点 YYYY-MM-DD；不传则增量（本地 max(doc_date)，无单则用配置 bootstrap）",
    )
    ap.add_argument("--no-bom-details", action="store_true")
    ap.add_argument("--keep-retrying", action="store_true", help="断线/失败后自动重试（BOM 可幂等续跑）")
    args = ap.parse_args()

    cfg = load_config()
    bom_cfg = cfg.get("kuguanwang_bom") or {}
    sales_cfg = cfg.get("kuguanwang_sales") or {}
    bootstrap_min = (sales_cfg.get("min_doc_date") or "2026-11-23").strip()[:10]
    force_min = (args.min_doc_date or "").strip()[:10]

    do_bom = not args.skip_bom
    do_sales = not args.skip_sales

    import time

    attempt = 0
    while True:
        attempt += 1
        summary: dict = {"bootstrap_min": bootstrap_min, "attempt": attempt}
        client = KuguanwangClient(timeout=180)
        print(f"Token loaded: {bool(client.token)} len={len(client.token)} attempt={attempt}")
        db = SessionLocal()
        try:
            if do_bom:
                bom_ps = int(args.bom_page_size or bom_cfg.get("page_size") or 100)
                bom_mp = args.bom_max_pages if args.bom_max_pages is not None else int(bom_cfg.get("max_pages") or 0)
                with_details = not args.no_bom_details and bool(bom_cfg.get("with_details", True))
                logger.info("开始 BOM 同步 page_size=%s max_pages=%s details=%s", bom_ps, bom_mp, with_details)
                summary["boms"] = sync_boms(
                    db,
                    client,
                    page_size=max(20, bom_ps),
                    max_pages=bom_mp,
                    with_details=with_details,
                    commit_every=max(5, int(bom_cfg.get("commit_every") or 10)),
                )
                db.commit()
                logger.info("BOM 同步完成: %s", summary["boms"])

            sales_min = bootstrap_min
            if do_sales:
                if force_min:
                    floor = {
                        "min_doc_date": force_min,
                        "mode": "forced",
                        "local_max_doc_date": "",
                        "bootstrap_min": bootstrap_min,
                    }
                else:
                    floor = resolve_sales_sync_min_doc_date(
                        db,
                        bootstrap_min,
                        incremental=bool(sales_cfg.get("incremental", True)),
                    )
                sales_min = floor["min_doc_date"]
                summary["sales_floor"] = floor
                sales_ps = int(args.sales_page_size or sales_cfg.get("page_size") or 50)
                logger.info(
                    "开始销售同步 mode=%s min_doc_date=%s local_max=%s",
                    floor.get("mode"),
                    sales_min,
                    floor.get("local_max_doc_date") or "-",
                )
                sales_result = sync_sales_orders(
                    db,
                    client,
                    page_size=max(10, sales_ps),
                    with_details=bool(sales_cfg.get("with_details", True)),
                    min_doc_date=sales_min,
                )
                sales_result["bom_backfill"] = backfill_bom_customers_from_sales(db)
                sales_result["customer_code_backfill"] = backfill_so_customer_codes(db)
                sales_result["sync_mode"] = floor.get("mode")
                db.commit()
                summary["sales"] = sales_result
                logger.info("销售同步完成: %s", sales_result)

            # 回绑用首次起点，避免增量窗口漏掉「BOM 后到」的旧未绑行
            summary["rebind"] = rebind_unbound_sales_lines(db, min_doc_date=bootstrap_min)
            db.commit()
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            break
        except Exception:
            db.rollback()
            logger.exception("日链路失败 attempt=%s", attempt)
            if not args.keep_retrying:
                raise
            wait = min(180, 15 * attempt)
            logger.info("等待 %ss 后重试…", wait)
            time.sleep(wait)
        finally:
            db.close()
            client.close()


if __name__ == "__main__":
    main()
