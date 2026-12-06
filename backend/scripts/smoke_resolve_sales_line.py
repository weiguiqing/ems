"""冒烟：同单同料两行（不同批量）解析到不同 line_key。

优先找「本单打印号段数量」与「进度行数量」一一对应的干净样本。
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    from barcode_print_service import expand_bind_range_codes
    from database import SessionLocal
    from engineering_service import normalize_code
    from models import BarcodeBindRange, SrmOrder
    from order_barcode_lookup import resolve_barcode_to_sales_line

    db = SessionLocal()
    try:
        # 按采购单聚合打印号段
        ranges = (
            db.query(BarcodeBindRange)
            .filter(
                BarcodeBindRange.purchase_no.isnot(None),
                BarcodeBindRange.purchase_no != "",
                BarcodeBindRange.barcode_prefix != "",
                BarcodeBindRange.laser_batch_id.isnot(None),
            )
            .order_by(BarcodeBindRange.id.desc())
            .limit(20000)
            .all()
        )
        by_pn: dict[str, list] = defaultdict(list)
        for br in ranges:
            pn = (br.purchase_no or "").strip()
            if pn:
                by_pn[pn].append(br)

        checked = 0
        for pn, brs in by_pn.items():
            # 同料号下按号段数量分组
            by_model_qty: dict[tuple[str, float], list] = defaultdict(list)
            for br in brs:
                mk = normalize_code(br.pcba_code or br.model_code or "")
                if not mk:
                    continue
                try:
                    rq = float(max(0, int(br.seq_to or 0) - int(br.seq_from or 0) + 1))
                except Exception:
                    continue
                if rq <= 0:
                    continue
                by_model_qty[(mk, rq)].append(br)

            # 找同料、至少两个不同数量、每个数量恰好一段
            model_qtys: dict[str, dict[float, object]] = defaultdict(dict)
            for (mk, rq), lst in by_model_qty.items():
                if len(lst) == 1:
                    model_qtys[mk][rq] = lst[0]

            for mk, qmap in model_qtys.items():
                if len(qmap) < 2:
                    continue
                # 进度行也要同料、对应数量各一行
                lines = (
                    db.query(SrmOrder)
                    .filter(SrmOrder.purchase_no == pn)
                    .all()
                )
                lines = [
                    o
                    for o in lines
                    if normalize_code(o.product_goods_no or "") == mk
                    and (o.line_key or "").strip()
                ]
                line_by_qty = {
                    float(o.batch_pur_qty or 0): o
                    for o in lines
                    if float(o.batch_pur_qty or 0) > 0
                }
                # 数量唯一
                qty_counts: dict[float, int] = defaultdict(int)
                for o in lines:
                    qty_counts[float(o.batch_pur_qty or 0)] += 1
                common = [
                    q
                    for q in qmap
                    if q in line_by_qty and qty_counts.get(q, 0) == 1
                ]
                if len(common) < 2:
                    continue
                common = sorted(common)[:2]
                samples = []
                for q in common:
                    br = qmap[q]
                    o = line_by_qty[q]
                    codes = expand_bind_range_codes([br], model_code=mk, limit=2)
                    if not codes:
                        samples = []
                        break
                    samples.append(
                        (
                            (o.line_key or "").strip(),
                            q,
                            codes[0],
                            int(br.laser_batch_id or 0),
                        )
                    )
                if len(samples) != 2:
                    continue

                checked += 1
                print(f"ORDER {pn} MODEL {mk}")
                for q in common:
                    o = line_by_qty[q]
                    print(f"  line_key={o.line_key} qty={o.batch_pur_qty}")

                seen: set[str] = set()
                for expect_lk, expect_qty, code, bid in samples:
                    hit = resolve_barcode_to_sales_line(db, code)
                    got = (hit.get("line_key") or "").strip()
                    got_pn = (hit.get("purchase_no") or "").strip()
                    print(
                        f"  barcode={code} batch={bid} -> pn={got_pn} line_key={got} "
                        f"qty={hit.get('batch_pur_qty')} expect={expect_lk}/{expect_qty} "
                        f"resolved={hit.get('line_resolved')}"
                    )
                    if not hit.get("line_resolved"):
                        print("FAIL: 未能解析到销售行")
                        return 1
                    if got_pn != pn:
                        print(f"FAIL: 订单号漂移 {pn} -> {got_pn}")
                        return 1
                    if got != expect_lk:
                        print(f"FAIL: 期望 {expect_lk} 实际 {got}")
                        return 1
                    seen.add(got)
                if len(seen) < 2:
                    print("FAIL: 混行")
                    return 1
                print(f"OK: 同料多行按数量拆开 line_keys={sorted(seen)}")
                return 0

        print(f"SKIP: 无干净「号段数量↔进度数量」样本 checked_groups={checked}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
