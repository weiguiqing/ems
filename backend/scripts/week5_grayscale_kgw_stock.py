#!/usr/bin/env python3
"""第 5 周灰度：库管王库存限页同步 + SyncLog / 文件日志。

用法（backend 目录）:
  .venv\\Scripts\\python.exe scripts/week5_grayscale_kgw_stock.py
  .venv\\Scripts\\python.exe scripts/week5_grayscale_kgw_stock.py --max-pages 3
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import SessionLocal  # noqa: E402
from kuguanwang_client import KuguanwangClient  # noqa: E402
from kuguanwang_stock_sync import sync_stock_qty  # noqa: E402
from models import SyncLog  # noqa: E402

LOG_DIR = ROOT.parent / "_docs" / "logs"
LOG_FILE = LOG_DIR / "week5-kgw-stock-grayscale.log"
CUSTOMER_ID = "kgw_stock_grayscale"


def _append_file(line: str) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(line.rstrip() + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=2)
    ap.add_argument("--page-size", type=int, default=200)
    ap.add_argument("--start-page", type=int, default=1)
    args = ap.parse_args()

    started = datetime.utcnow()
    db = SessionLocal()
    log = SyncLog(
        started_at=started,
        status="running",
        message="week5 grayscale kgw stock",
        customer_id=CUSTOMER_ID,
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    client = KuguanwangClient(timeout=90)
    try:
        result = sync_stock_qty(
            db,
            client,
            page_size=args.page_size,
            max_pages=args.max_pages,
            start_page=args.start_page,
            only_nonzero=True,
        )
        db.commit()
        msg = json.dumps(result, ensure_ascii=False)
        log.status = "success"
        log.message = msg[:2000]
        log.orders_synced = int(result.get("upserted") or result.get("updated") or 0)
        log.finished_at = datetime.utcnow()
        db.commit()
        line = f"{datetime.now().isoformat()} SUCCESS log_id={log.id} {msg}"
        print(line)
        _append_file(line)
        return 0
    except Exception as e:
        db.rollback()
        # re-attach log row after rollback
        log = db.get(SyncLog, log.id) or log
        log.status = "failed"
        log.message = str(e)[:2000]
        log.finished_at = datetime.utcnow()
        db.commit()
        line = f"{datetime.now().isoformat()} FAILED log_id={log.id} {e}"
        print(line)
        _append_file(line)
        return 1
    finally:
        client.close()
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
