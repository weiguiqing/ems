"""历史可解析记录回填 line_key。

对有 laser_batch_id 或能命中打印号段、且能唯一对齐销售行的记录回填；
对不上的留空并汇总报表，不强行归单。

用法（仓库 backend 目录）:
  python -m scripts.backfill_line_key
  python -m scripts.backfill_line_key --limit 5000 --dry-run
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("backfill_line_key")

TABLES = (
    ("process_scan_records", "ProcessScanRecord"),
    ("board_repair_tickets", "BoardRepairTicket"),
    ("aoi_board_results", "AoiBoardResult"),
    ("ict_board_results", "IctBoardResult"),
    ("ate_board_results", "AteBoardResult"),
    ("pre_oven_aoi_board_results", "PreOvenAoiBoardResult"),
    ("post_oven_aoi_board_results", "PostOvenAoiBoardResult"),
)


def _model(name: str):
    import models as m

    return getattr(m, name)


def backfill_one(db, model, *, limit: int, dry_run: bool) -> dict:
    from order_barcode_lookup import resolve_barcode_to_sales_line
    from sqlalchemy import or_

    q = db.query(model).filter(
        or_(model.line_key.is_(None), model.line_key == ""),
    )
    # 优先有挂单线索的
    if hasattr(model, "laser_batch_id"):
        q = q.filter(
            or_(
                model.laser_batch_id.isnot(None),
                model.purchase_no.isnot(None),
                model.purchase_no != "",
            )
        )
    rows = q.order_by(model.id.desc()).limit(max(1, int(limit or 2000))).all()
    filled = 0
    unresolved = 0
    samples: list[str] = []
    for row in rows:
        code = (getattr(row, "barcode", None) or "").strip()
        if not code:
            unresolved += 1
            continue
        hit = resolve_barcode_to_sales_line(db, code)
        lk = (hit.get("line_key") or "").strip() if hit.get("ok") else ""
        if not lk:
            unresolved += 1
            if len(samples) < 20:
                samples.append(f"{code}: {hit.get('message') or 'no line'}")
            continue
        if not dry_run:
            row.line_key = lk
            pn = (hit.get("purchase_no") or "").strip()
            if pn and not (getattr(row, "purchase_no", None) or "").strip():
                row.purchase_no = pn
            bid = hit.get("laser_batch_id")
            if bid and not getattr(row, "laser_batch_id", None):
                try:
                    row.laser_batch_id = int(bid)
                except (TypeError, ValueError):
                    pass
        filled += 1
    if filled and not dry_run:
        db.flush()
    return {
        "scanned": len(rows),
        "filled": filled,
        "unresolved": unresolved,
        "samples": samples,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="回填 line_key")
    parser.add_argument("--limit", type=int, default=5000, help="每表扫描上限")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--table", default="", help="只跑指定表名")
    args = parser.parse_args()

    from database import SessionLocal

    db = SessionLocal()
    report: dict[str, dict] = {}
    try:
        for tbl, cls_name in TABLES:
            if args.table and args.table != tbl:
                continue
            model = _model(cls_name)
            if not hasattr(model, "line_key"):
                logger.warning("%s 无 line_key 列，跳过", tbl)
                continue
            stats = backfill_one(db, model, limit=args.limit, dry_run=args.dry_run)
            report[tbl] = stats
            logger.info(
                "%s scanned=%s filled=%s unresolved=%s",
                tbl,
                stats["scanned"],
                stats["filled"],
                stats["unresolved"],
            )
            for s in stats.get("samples") or []:
                logger.info("  unresolved sample: %s", s)
        if not args.dry_run:
            db.commit()
            logger.info("已提交")
        else:
            db.rollback()
            logger.info("dry-run，已回滚")
    except Exception:
        db.rollback()
        logger.exception("回填失败")
        return 1
    finally:
        db.close()

    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
