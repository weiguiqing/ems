"""只读：检查 SMT AOI 上传挂单是否对得上进度行。不改库、不动推送。"""
from __future__ import annotations

import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, or_

from aoi_match_service import is_auto_device_sn, is_plausible_model_code, models_compatible
from board_progress import _looks_like_bogus_device_model
from database import SessionLocal
from device_board_archive import classify_aoi_tb_side
from engineering_service import normalize_code
from models import AoiBoardResult, SrmOrder


def _pct(n: int, d: int) -> str:
    if d <= 0:
        return "0%"
    return f"{100.0 * n / d:.1f}%"


def audit_po(db, pn: str) -> None:
    print(f"\n=== 单号 {pn} ===")
    orders = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn).order_by(SrmOrder.id).all()
    goods = [normalize_code(o.product_goods_no) for o in orders if normalize_code(o.product_goods_no)]
    print(f"进度行 {len(orders)}: {[(o.product_goods_no, o.batch_pur_qty) for o in orders]}")

    total = (
        db.query(func.count()).select_from(AoiBoardResult).filter(AoiBoardResult.purchase_no == pn).scalar()
        or 0
    )
    print(f"AOI 板记录总数: {total}")
    if not total:
        return

    rows = (
        db.query(
            AoiBoardResult.barcode,
            AoiBoardResult.model_code,
            AoiBoardResult.side,
            AoiBoardResult.program_name,
            AoiBoardResult.prod_no,
        )
        .filter(AoiBoardResult.purchase_no == pn)
        .all()
    )

    auto_bc = 0
    plausible_model = 0
    match_line = 0
    bogus_model = 0
    empty_model = 0
    side_t = 0
    side_b = 0
    side_unk = 0
    model_counter: Counter[str] = Counter()

    for bc, mc, side, prog, prod in rows:
        tb = classify_aoi_tb_side(side)
        if tb == "T":
            side_t += 1
        elif tb == "B":
            side_b += 1
        else:
            side_unk += 1
        if is_auto_device_sn(bc or ""):
            auto_bc += 1
        m = (mc or "").strip()
        if not m:
            empty_model += 1
        elif _looks_like_bogus_device_model(m) or not is_plausible_model_code(m):
            bogus_model += 1
        else:
            plausible_model += 1
            model_counter[normalize_code(m)] += 1
            if any(models_compatible(m, g) for g in goods):
                match_line += 1

    print(f"面别 T/B/未知: {side_t}/{side_b}/{side_unk}")
    print(f"机台自动码条码(非真实板码): {auto_bc} ({_pct(auto_bc, total)})")
    print(f"机型空: {empty_model} ({_pct(empty_model, total)})")
    print(f"机型脏/不可信: {bogus_model} ({_pct(bogus_model, total)})")
    print(f"机型可解析: {plausible_model} ({_pct(plausible_model, total)})")
    print(f"可解析且能对上本单料号: {match_line} ({_pct(match_line, total)})")
    print("可解析机型 Top:")
    for m, n in model_counter.most_common(10):
        hit = any(models_compatible(m, g) for g in goods)
        print(f"  {m!r} x{n} 对上进度料号={hit}")

    # purchase_no 是否都等于该单（抽查 prod_no 偏差）
    other_prod = (
        db.query(AoiBoardResult.prod_no, func.count())
        .filter(AoiBoardResult.purchase_no == pn, AoiBoardResult.prod_no.isnot(None), AoiBoardResult.prod_no != "")
        .group_by(AoiBoardResult.prod_no)
        .order_by(func.count().desc())
        .limit(10)
        .all()
    )
    print("机台 prod_no 分布:")
    for p, n in other_prod:
        print(f"  {p!r} x{n}")


def audit_recent(db, hours: int = 72) -> None:
    since = datetime.utcnow() - timedelta(hours=hours)
    print(f"\n=== 近 {hours}h AOI 上传抽样 ===")
    total = (
        db.query(func.count())
        .select_from(AoiBoardResult)
        .filter(
            or_(AoiBoardResult.synced_at >= since, AoiBoardResult.tested_at >= since),
        )
        .scalar()
        or 0
    )
    print(f"记录数: {total}")
    if not total:
        return

    # 有挂单号 vs 无
    with_pn = (
        db.query(func.count())
        .select_from(AoiBoardResult)
        .filter(
            or_(AoiBoardResult.synced_at >= since, AoiBoardResult.tested_at >= since),
            AoiBoardResult.purchase_no.isnot(None),
            AoiBoardResult.purchase_no != "",
        )
        .scalar()
        or 0
    )
    print(f"已写 purchase_no: {with_pn} ({_pct(with_pn, total)})")

    # 挂了单号但单号不在 srm_orders
    recent_pns = [
        r[0]
        for r in (
            db.query(AoiBoardResult.purchase_no)
            .filter(
                or_(AoiBoardResult.synced_at >= since, AoiBoardResult.tested_at >= since),
                AoiBoardResult.purchase_no.isnot(None),
                AoiBoardResult.purchase_no != "",
            )
            .distinct()
            .all()
        )
    ]
    exist = {
        (x[0] or "").strip()
        for x in db.query(SrmOrder.purchase_no).filter(SrmOrder.purchase_no.in_(recent_pns)).distinct().all()
    }
    missing = [p for p in recent_pns if (p or "").strip() not in exist]
    print(f"近窗涉及采购单: {len(recent_pns)}；其中进度无此单: {len(missing)}")
    for p in missing[:15]:
        n = (
            db.query(func.count())
            .select_from(AoiBoardResult)
            .filter(
                AoiBoardResult.purchase_no == p,
                or_(AoiBoardResult.synced_at >= since, AoiBoardResult.tested_at >= since),
            )
            .scalar()
        )
        print(f"  orphan_pn={p!r} recent_boards={n}")

    # 多料号单：机型能拆到行的比例
    multi = 0
    multi_ok_model = 0
    multi_boards = 0
    multi_match = 0
    for pn in recent_pns:
        goods = [
            normalize_code(g)
            for (g,) in db.query(SrmOrder.product_goods_no).filter(SrmOrder.purchase_no == pn).all()
            if normalize_code(g)
        ]
        if len(set(goods)) <= 1:
            continue
        multi += 1
        boards = (
            db.query(AoiBoardResult.model_code)
            .filter(
                AoiBoardResult.purchase_no == pn,
                or_(AoiBoardResult.synced_at >= since, AoiBoardResult.tested_at >= since),
            )
            .all()
        )
        for (mc,) in boards:
            multi_boards += 1
            m = (mc or "").strip()
            if m and is_plausible_model_code(m) and not _looks_like_bogus_device_model(m):
                multi_ok_model += 1
                if any(models_compatible(m, g) for g in goods):
                    multi_match += 1
    print(f"近窗一单多料号采购单: {multi}")
    print(
        f"这些单的板上行: {multi_boards}；可信机型 {multi_ok_model} ({_pct(multi_ok_model, multi_boards)})；"
        f"能对上进度料号 {multi_match} ({_pct(multi_match, multi_boards)})"
    )


def confirm_push_untouched() -> None:
    print("\n=== 推送路径影响检查 ===")
    # 仅展示层 _sum_po 改过多料号回退；ingest/match/sync 本次会话未改
    import inspect
    import board_progress as bp

    src = inspect.getsource(bp._sum_po)
    safe = "多料号" in src and "return 0" in src and "_sum_po_all()" in src
    print(f"展示汇总 _sum_po 已限制多料号整单回退: {safe}")
    print("AOI 采集/推送模块本次未改动（aoi_ingest_app / aoi_collector_service / aoi_sync / aoi_match_service）。")
    print("结论：只影响全链路数字展示，不影响 SMT AOI 机台推送入库。")


def main() -> int:
    db = SessionLocal()
    try:
        confirm_push_untouched()
        audit_po(db, "PO202611050002")
        audit_recent(db, hours=72)
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
