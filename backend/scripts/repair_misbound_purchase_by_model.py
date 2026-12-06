"""纠正「打印/批次/AOI 挂到父单，但料号只在子单」的错挂。

例：315401764 打在 PO80-261029001，实际 SRM 行在 PO80-261029001-2。
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)

from database import SessionLocal  # noqa: E402
from models import (  # noqa: E402
    AoiBoardResult,
    AteBoardResult,
    BarcodeBindRange,
    BarcodePrintRecord,
    IctBoardResult,
    LaserBatch,
    PostOvenAoiBoardResult,
    PreOvenAoiBoardResult,
    ProcessScanRecord,
)
from aoi_match_service import (  # noqa: E402
    is_plausible_model_code,
    purchase_has_model,
    refine_purchase_with_model,
    same_po_family,
)


def _fix_rows(db, model, *, model_attr="model_code", pn_attr="purchase_no", limit=50000):
    fixed = 0
    if not hasattr(model, model_attr) or not hasattr(model, pn_attr):
        return 0
    q = db.query(model).filter(getattr(model, pn_attr).isnot(None), getattr(model, pn_attr) != "")
    for row in q.order_by(model.id.desc()).limit(limit):
        pn = (getattr(row, pn_attr) or "").strip()
        mc = (getattr(row, model_attr, None) or "").strip()
        if not pn or not mc or not is_plausible_model_code(mc):
            continue
        if purchase_has_model(db, pn, mc):
            continue
        new_pn = refine_purchase_with_model(db, pn, mc)
        if (
            new_pn
            and new_pn != pn
            and same_po_family(pn, new_pn)
            and purchase_has_model(db, new_pn, mc)
        ):
            setattr(row, pn_attr, new_pn)
            fixed += 1
    return fixed


def _fix_print(db, limit=20000):
    fixed = 0
    rows = (
        db.query(BarcodePrintRecord)
        .filter(BarcodePrintRecord.purchase_no.isnot(None), BarcodePrintRecord.purchase_no != "")
        .order_by(BarcodePrintRecord.id.desc())
        .limit(limit)
        .all()
    )
    for row in rows:
        pn = (row.purchase_no or "").strip()
        mc = (row.pcba_code or "").strip()
        if not pn or not mc or not is_plausible_model_code(mc):
            continue
        if purchase_has_model(db, pn, mc):
            continue
        new_pn = refine_purchase_with_model(db, pn, mc)
        if (
            new_pn
            and new_pn != pn
            and same_po_family(pn, new_pn)
            and purchase_has_model(db, new_pn, mc)
        ):
            row.purchase_no = new_pn
            if (row.order_no or "").strip() == pn or not (row.order_no or "").strip():
                row.order_no = new_pn
            fixed += 1
    return fixed


def _fix_binds(db, limit=50000):
    fixed = 0
    rows = (
        db.query(BarcodeBindRange)
        .filter(BarcodeBindRange.purchase_no.isnot(None), BarcodeBindRange.purchase_no != "")
        .order_by(BarcodeBindRange.id.desc())
        .limit(limit)
        .all()
    )
    for row in rows:
        pn = (row.purchase_no or "").strip()
        mc = (row.pcba_code or row.model_code or "").strip()
        # model_code 可能是品名，优先 pcba
        pcba = (row.pcba_code or "").strip()
        use = pcba if pcba and is_plausible_model_code(pcba) else mc
        if not pn or not use or not is_plausible_model_code(use):
            continue
        if purchase_has_model(db, pn, use):
            continue
        new_pn = refine_purchase_with_model(db, pn, use)
        if (
            new_pn
            and new_pn != pn
            and same_po_family(pn, new_pn)
            and purchase_has_model(db, new_pn, use)
        ):
            row.purchase_no = new_pn
            if (row.order_no or "").strip() == pn or not (row.order_no or "").strip():
                row.order_no = new_pn
            fixed += 1
    return fixed


def main():
    db = SessionLocal()
    try:
        stats = {
            "print": _fix_print(db),
            "binds": _fix_binds(db),
            "laser": _fix_rows(db, LaserBatch),
            "aoi": _fix_rows(db, AoiBoardResult),
            "pre_oven": _fix_rows(db, PreOvenAoiBoardResult),
            "post_oven": _fix_rows(db, PostOvenAoiBoardResult),
            "ict": _fix_rows(db, IctBoardResult),
            "ate": _fix_rows(db, AteBoardResult, model_attr="part_no"),
            "process_scan": _fix_rows(db, ProcessScanRecord),
        }
        db.commit()
        print("repair_ok", stats)
        total = sum(stats.values())
        print("fixed_total", total)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
