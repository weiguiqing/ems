"""清理 ATE 入库条码前导撇号并重新挂单（不影响扫码进程）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from database import SessionLocal  # noqa: E402
from models import AteBoardResult  # noqa: E402
from ate_sync import rematch_ate_to_orders  # noqa: E402
from barcode_print_service import normalize_barcode  # noqa: E402


def _clean(raw: str) -> str:
    return normalize_barcode(raw)


def main() -> None:
    db = SessionLocal()
    cleaned = 0
    merged = 0
    try:
        rows = (
            db.query(AteBoardResult)
            .filter(AteBoardResult.barcode.like("'%"))
            .order_by(AteBoardResult.id.desc())
            .limit(5000)
            .all()
        )
        print(f"dirty_rows={len(rows)}")
        for row in rows:
            old = row.barcode or ""
            new = _clean(old)
            if not new or new == old:
                # normalize uppercases; keep original case-insensitive equality
                if new.upper() == (old or "").lstrip("'\"`").strip().upper() and new:
                    # still need to drop marker even if case differs
                    pass
                else:
                    continue
            # prefer printable form without marker; keep original alnum case from stripped old
            stripped = old
            while stripped and stripped[0] in "'\"`\u2018\u2019\u201c\u201d":
                stripped = stripped[1:].lstrip()
            target = stripped or new
            other = (
                db.query(AteBoardResult)
                .filter(AteBoardResult.barcode == target, AteBoardResult.id != row.id)
                .first()
            )
            if other:
                if not (other.purchase_no or "").strip() and (row.purchase_no or "").strip():
                    other.purchase_no = row.purchase_no
                if not (other.part_no or "").strip() and (row.part_no or "").strip():
                    other.part_no = row.part_no
                if not (other.work_order_no or "").strip() and (row.work_order_no or "").strip():
                    other.work_order_no = row.work_order_no
                db.delete(row)
                merged += 1
            else:
                row.barcode = target[:64]
                cleaned += 1
        db.commit()
        print(f"cleaned={cleaned} merged={merged}")
        rematch = rematch_ate_to_orders(db, limit=5000)
        db.commit()
        print("rematch", rematch)

        # spot-check PCBA 201030001542
        n = (
            db.query(AteBoardResult)
            .filter(AteBoardResult.part_no == "201030001542")
            .count()
        )
        n_pn = (
            db.query(AteBoardResult)
            .filter(
                AteBoardResult.part_no == "201030001542",
                AteBoardResult.purchase_no.isnot(None),
                AteBoardResult.purchase_no != "",
            )
            .count()
        )
        left_dirty = (
            db.query(AteBoardResult).filter(AteBoardResult.barcode.like("'%")).count()
        )
        print(f"part_201030001542 total={n} with_purchase={n_pn} left_dirty={left_dirty}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
