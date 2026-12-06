"""按 resolve_smt_purchase 重算 SMT-AOI / 打印挂单（仅改能唯一确定的）。"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)

from aoi_match_service import (  # noqa: E402
    is_plausible_model_code,
    purchase_has_model,
    refine_purchase_with_model,
    resolve_smt_purchase,
    same_po_family,
)
from database import SessionLocal  # noqa: E402
from laser_service import rematch_aoi_to_laser  # noqa: E402
from models import AoiBoardResult, BarcodeBindRange, BarcodePrintRecord, LaserBatch  # noqa: E402


def _fix_print_and_binds(db, limit=30000):
    fixed_p = fixed_b = fixed_l = 0
    for row in (
        db.query(BarcodePrintRecord)
        .filter(BarcodePrintRecord.purchase_no.isnot(None), BarcodePrintRecord.purchase_no != "")
        .order_by(BarcodePrintRecord.id.desc())
        .limit(limit)
        .all()
    ):
        pn = (row.purchase_no or "").strip()
        mc = (row.pcba_code or "").strip()
        if not pn or not mc or not is_plausible_model_code(mc):
            continue
        if purchase_has_model(db, pn, mc):
            continue
        new_pn = refine_purchase_with_model(db, pn, mc)
        if new_pn and new_pn != pn and same_po_family(pn, new_pn) and purchase_has_model(db, new_pn, mc):
            row.purchase_no = new_pn
            if (row.order_no or "").strip() == pn or not (row.order_no or "").strip():
                row.order_no = new_pn
            fixed_p += 1

    for row in (
        db.query(BarcodeBindRange)
        .filter(BarcodeBindRange.purchase_no.isnot(None), BarcodeBindRange.purchase_no != "")
        .order_by(BarcodeBindRange.id.desc())
        .limit(limit)
        .all()
    ):
        pn = (row.purchase_no or "").strip()
        mc = (row.pcba_code or "").strip()
        if not pn or not mc or not is_plausible_model_code(mc):
            continue
        if purchase_has_model(db, pn, mc):
            continue
        new_pn = refine_purchase_with_model(db, pn, mc)
        if new_pn and new_pn != pn and same_po_family(pn, new_pn) and purchase_has_model(db, new_pn, mc):
            row.purchase_no = new_pn
            if (row.order_no or "").strip() == pn or not (row.order_no or "").strip():
                row.order_no = new_pn
            fixed_b += 1

    for row in (
        db.query(LaserBatch)
        .filter(LaserBatch.purchase_no.isnot(None), LaserBatch.purchase_no != "")
        .order_by(LaserBatch.id.desc())
        .limit(limit)
        .all()
    ):
        pn = (row.purchase_no or "").strip()
        mc = (row.model_code or "").strip()
        if not pn or not mc or not is_plausible_model_code(mc):
            continue
        if purchase_has_model(db, pn, mc):
            continue
        new_pn = refine_purchase_with_model(db, pn, mc)
        if new_pn and new_pn != pn and same_po_family(pn, new_pn) and purchase_has_model(db, new_pn, mc):
            row.purchase_no = new_pn
            fixed_l += 1
    return fixed_p, fixed_b, fixed_l


def _fix_aoi_sample(db, limit=8000):
    """对最近 AOI 直接走唯一入口；仅在结果非空且变化时写入。"""
    fixed = 0
    rows = db.query(AoiBoardResult).order_by(AoiBoardResult.id.desc()).limit(limit).all()
    for row in rows:
        bc = (row.barcode or "").strip()
        if not bc:
            continue
        hit = resolve_smt_purchase(
            db,
            barcode=bc,
            model_code=(row.model_code or "") or "",
            program_name=str(row.program_name or ""),
            device_pn=(getattr(row, "prod_no", None) or "") or "",
            raw_pn=(getattr(row, "prod_no", None) or "") or "",
        )
        if not hit.purchase_no:
            continue
        cur = (row.purchase_no or "").strip()
        if hit.purchase_no == cur:
            continue
        # 已有单且新结论跨族：跳过（避免历史单被洗）
        if cur and not same_po_family(cur, hit.purchase_no) and hit.source != "print":
            continue
        row.purchase_no = hit.purchase_no
        if hit.laser_batch_id:
            row.laser_batch_id = hit.laser_batch_id
        fixed += 1
    return fixed


def main():
    db = SessionLocal()
    try:
        p, b, l = _fix_print_and_binds(db)
        aoi = _fix_aoi_sample(db)
        rematch_stats = {"fixed": 0}
        total_rematch = 0
        for _ in range(5):
            rematch_stats = rematch_aoi_to_laser(db, limit=10000)
            fixed = int(rematch_stats.get("fixed") or 0)
            total_rematch += fixed
            if fixed <= 0:
                break
        db.commit()
        print(
            {
                "print": p,
                "binds": b,
                "laser": l,
                "aoi_sample": aoi,
                "rematch_fixed_total": total_rematch,
                "rematch_last": rematch_stats,
            }
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
