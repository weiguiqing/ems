"""核对 PO202611050002 全链路 AOI-T 是否串行。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, or_

from board_progress import _looks_like_bogus_device_model, _sum_po
from database import SessionLocal
from engineering_service import normalize_code
from models import AoiBoardResult, SrmOrder


def main() -> None:
    pn = "PO202611050002"
    db = SessionLocal()
    try:
        orders = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn).order_by(SrmOrder.id).all()
        print("=== srm_orders ===", len(orders))
        sib = {normalize_code(o.product_goods_no) for o in orders if normalize_code(o.product_goods_no)}
        for o in orders:
            q = getattr(o, "batch_pur_qty", 0)
            print(
                f"  id={o.id} goods={o.product_goods_no!r} qty={q} "
                f"norm={normalize_code(o.product_goods_no)!r}"
            )
        print("siblings", sib)

        total = (
            db.query(func.count())
            .select_from(AoiBoardResult)
            .filter(AoiBoardResult.purchase_no == pn)
            .scalar()
        )
        print("=== aoi total boards ===", total)

        by_model = (
            db.query(AoiBoardResult.model_code, AoiBoardResult.side, func.count())
            .filter(AoiBoardResult.purchase_no == pn)
            .group_by(AoiBoardResult.model_code, AoiBoardResult.side)
            .all()
        )
        print("=== aoi by model/side ===")
        for mc, side, n in by_model:
            bogus = _looks_like_bogus_device_model(mc or "")
            print(f"  model={mc!r} side={side!r} n={n} bogus={bogus} norm={normalize_code(mc)!r}")

        from board_progress import load_device_count_maps

        maps = load_device_count_maps(db, [pn])
        aoi_t_map = maps.get("aoi_t") or {}
        aoi_b_map = maps.get("aoi_b") or {}
        print("=== aoi_t_map keys ===")
        for k, v in sorted(aoi_t_map.items(), key=lambda x: -x[1]):
            print(f"  {k} -> {v}")
        print("=== aoi_b_map keys ===")
        for k, v in sorted(aoi_b_map.items(), key=lambda x: -x[1]):
            print(f"  {k} -> {v}")

        print("=== _sum_po per order line (与全链路同逻辑) ===")
        for o in orders:
            mk = normalize_code(o.product_goods_no)
            nt = _sum_po(aoi_t_map, pn, mk, po_fallback=True, sibling_models=sib)
            nb = _sum_po(aoi_b_map, pn, mk, po_fallback=True, sibling_models=sib)
            print(f"  {o.product_goods_no}: aoi_t={nt} aoi_b={nb} (order_qty={o.batch_pur_qty})")

        # 条码打印登记区间是否按料号可拆
        try:
            from models import BarcodeBindRange

            binds = (
                db.query(BarcodeBindRange)
                .filter(
                    or_(
                        BarcodeBindRange.purchase_no == pn,
                        BarcodeBindRange.order_no == pn,
                    )
                )
                .all()
            )
            print("=== barcode bind ranges ===", len(binds))
            for b in binds[:20]:
                print(
                    f"  order={b.order_no} pcba={b.pcba_code!r} model={b.model_code!r} "
                    f"{b.seq_start_raw}~{b.seq_end_raw} [{b.seq_from}-{b.seq_to}]"
                )
        except Exception as e:
            print("bind ranges err", e)
    finally:
        db.close()


if __name__ == "__main__":
    main()
