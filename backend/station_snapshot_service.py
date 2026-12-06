"""订单进度工序列数量快照：列表首屏只读，事件回写（不挡扫码）。"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy.orm import Session

from models import OrderProgressStationSnapshot, SrmOrder

logger = logging.getLogger(__name__)

_debounce_lock = threading.Lock()
_debounce_at: dict[str, float] = {}
_DEBOUNCE_SEC = 5.0

STATION_QTY_FIELDS = (
    "aoi_test_qty",
    "aoi_t_qty",
    "aoi_b_qty",
    "prep_qty",
    "plugin_qty",
    "pre_oven_aoi_qty",
    "post_oven_aoi_qty",
    "post_solder_qty",
    "ict_test_qty",
    "burn_qty",
    "ate_test_qty",
    "coating_load_qty",
    "coating_qty",
    "qa_qty",
    "packing_qty",
    "assy_qty",
    "assy_fct_qty",
    "assy_aging_qty",
)


def _empty_qty() -> dict[str, int]:
    return {k: 0 for k in STATION_QTY_FIELDS}


def qty_dict_from_maps(
    order: SrmOrder,
    *,
    aoi_map: dict,
    aoi_t_map: dict,
    aoi_b_map: dict,
    pre_oven_map: dict,
    post_oven_map: dict,
    ict_map: dict,
    ate_map: dict,
    assy_fct_map: dict,
    assy_aging_map: dict,
    process_map: dict,
    process_extra: dict,
    siblings_by_po: dict[str, set[str]],
    ict_by_line: dict[str, int],
    process_by_line: dict[str, dict[str, int]] | None = None,
    aoi_by_line: dict[str, dict[str, int]] | None = None,
    lines_per_pm: dict[tuple[str, str], int] | None = None,
    prep_done_map: dict | None = None,
) -> dict[str, int]:
    """与 orders._serialize_orders 工序列口径对齐。"""
    from board_progress import _sum_po
    from engineering_service import normalize_code

    out = _empty_qty()
    pn_key = (order.purchase_no or "").strip()
    model_norm = normalize_code(order.product_goods_no)
    line_key = (pn_key, model_norm)
    lk = (order.line_key or "").strip()
    multi_same = int((lines_per_pm or {}).get((pn_key, model_norm), 0) or 0) > 1
    if lk and process_by_line and lk in process_by_line:
        ps = process_by_line.get(lk) or {}
    elif multi_same:
        ps = {}
    else:
        ps = process_map.get(line_key) or {}
    pe = process_extra.get(line_key) or {}
    sib = siblings_by_po.get(pn_key) or ({model_norm} if model_norm else set())
    aoi_line_map = aoi_by_line or {}

    if multi_same and lk and (lk in aoi_line_map or (process_by_line and lk in process_by_line)):
        aoi_line = aoi_line_map.get(lk) or {}
        mt = int(aoi_line.get("T") or 0)
        mb = int(aoi_line.get("B") or 0)
        ht = int(ps.get("smt_t") or 0)
        hb = int(ps.get("smt_b") or 0)
        out["aoi_t_qty"] = mt + max(0, ht - mt)
        out["aoi_b_qty"] = mb + max(0, hb - mb)
        mall = int(aoi_line.get("all") or 0) or (mt + mb)
        hs = int(ps.get("smt") or 0) + ht + hb
        out["aoi_test_qty"] = mall + max(0, hs - mall)
    elif multi_same:
        out["aoi_t_qty"] = int(ps.get("smt_t") or 0)
        out["aoi_b_qty"] = int(ps.get("smt_b") or 0)
        out["aoi_test_qty"] = (
            int(ps.get("smt") or 0) + int(ps.get("smt_t") or 0) + int(ps.get("smt_b") or 0)
        )
    else:
        out["aoi_test_qty"] = int(
            _sum_po(aoi_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
        ) + int(pe.get("smt") or 0) + int(pe.get("smt_t") or 0) + int(pe.get("smt_b") or 0)
        out["aoi_t_qty"] = int(
            _sum_po(aoi_t_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
        ) + int(pe.get("smt_t") or 0)
        out["aoi_b_qty"] = int(
            _sum_po(aoi_b_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
        ) + int(pe.get("smt_b") or 0)
    out["pre_oven_aoi_qty"] = int(
        _sum_po(pre_oven_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
    ) + int(pe.get("pre_oven") or 0)
    out["post_oven_aoi_qty"] = int(
        _sum_po(post_oven_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
    ) + int(pe.get("post_oven") or 0)

    if lk and lk in ict_by_line:
        out["ict_test_qty"] = int(ict_by_line.get(lk) or 0) + int(pe.get("ict") or 0)
    elif multi_same:
        out["ict_test_qty"] = int(pe.get("ict") or 0)
    else:
        out["ict_test_qty"] = int(
            _sum_po(ict_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
        ) + int(pe.get("ict") or 0)

    if multi_same and lk and process_by_line and lk in process_by_line:
        out["ate_test_qty"] = int((process_by_line.get(lk) or {}).get("ate") or 0)
    elif multi_same:
        out["ate_test_qty"] = int(pe.get("ate") or 0)
    else:
        out["ate_test_qty"] = int(
            _sum_po(ate_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
        ) + int(pe.get("ate") or 0)
    out["plugin_qty"] = int(ps.get("plugin") or 0)
    out["post_solder_qty"] = int(ps.get("post_solder") or 0)
    out["coating_load_qty"] = int(ps.get("coating_load") or 0)
    out["coating_qty"] = int(ps.get("coating") or 0)
    out["qa_qty"] = int(ps.get("qa") or 0)
    out["packing_qty"] = int(ps.get("packing") or 0)
    out["burn_qty"] = int(ps.get("burn") or 0)
    out["assy_qty"] = int(ps.get("assy") or 0)
    out["assy_fct_qty"] = int(
        _sum_po(assy_fct_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
    ) + int(pe.get("assy_fct") or 0)
    out["assy_aging_qty"] = int(
        _sum_po(assy_aging_map, pn_key, model_norm, po_fallback=True, sibling_models=sib) or 0
    ) + int(ps.get("assy_aging") or 0)

    scan_prep = int(ps.get("prep") or 0)
    prep_done = bool((prep_done_map or {}).get(line_key) or (prep_done_map or {}).get((pn_key, "")))
    if prep_done:
        out["prep_qty"] = int(round(float(order.batch_pur_qty or 0))) or max(scan_prep, 1)
    else:
        out["prep_qty"] = 0
    return out


def compute_qty_by_line_keys(
    db: Session, orders: list[SrmOrder]
) -> dict[str, dict[str, int]]:
    """对给定进度行现算工序列数量（PO 范围聚合）。"""
    from board_progress import load_device_count_maps
    from engineering_service import normalize_code

    if not orders:
        return {}
    purchase_nos = sorted(
        {(o.purchase_no or "").strip() for o in orders if (o.purchase_no or "").strip()}
    )
    if not purchase_nos:
        return {}

    siblings_by_po: dict[str, set[str]] = {}
    for pn, mg in (
        db.query(SrmOrder.purchase_no, SrmOrder.product_goods_no)
        .filter(SrmOrder.purchase_no.in_(purchase_nos))
        .all()
    ):
        p = (pn or "").strip()
        m = normalize_code(mg)
        if not p:
            continue
        siblings_by_po.setdefault(p, set())
        if m:
            siblings_by_po[p].add(m)

    count_maps = load_device_count_maps(db, purchase_nos)
    aoi_map = count_maps.get("aoi") or {}
    aoi_t_map = count_maps.get("aoi_t") or {}
    aoi_b_map = count_maps.get("aoi_b") or {}
    pre_oven_map = count_maps.get("pre_oven") or {}
    post_oven_map = count_maps.get("post_oven") or {}
    ict_map = count_maps.get("ict") or {}
    ate_map = count_maps.get("ate") or {}
    assy_fct_map = count_maps.get("assy_fct") or {}
    assy_aging_map = count_maps.get("assy_aging") or {}
    process_map = count_maps.get("process") or {}
    process_extra = count_maps.get("process_extra") or {}
    prep_done_map = count_maps.get("prep_done") or {}

    ict_by_line: dict[str, int] = {}
    process_by_line: dict[str, dict[str, int]] = {}
    aoi_by_line: dict[str, dict[str, int]] = {}
    try:
        from device_board_archive import (
            aoi_counts_by_print_range_for_lines,
            ict_counts_by_print_range_for_lines,
            process_counts_by_print_range_for_lines,
        )

        ict_by_line = ict_counts_by_print_range_for_lines(db, orders) or {}
        process_by_line = process_counts_by_print_range_for_lines(db, orders) or {}
        aoi_by_line = aoi_counts_by_print_range_for_lines(db, orders) or {}
    except Exception:
        ict_by_line = {}
        process_by_line = {}
        aoi_by_line = {}

    lines_per_pm: dict[tuple[str, str], int] = {}
    for o in orders:
        p = (o.purchase_no or "").strip()
        m = normalize_code(o.product_goods_no)
        if p and m:
            lines_per_pm[(p, m)] = int(lines_per_pm.get((p, m), 0) or 0) + 1

    out: dict[str, dict[str, int]] = {}
    for order in orders:
        lk = (order.line_key or "").strip()
        if not lk:
            continue
        out[lk] = qty_dict_from_maps(
            order,
            aoi_map=aoi_map,
            aoi_t_map=aoi_t_map,
            aoi_b_map=aoi_b_map,
            pre_oven_map=pre_oven_map,
            post_oven_map=post_oven_map,
            ict_map=ict_map,
            ate_map=ate_map,
            assy_fct_map=assy_fct_map,
            assy_aging_map=assy_aging_map,
            process_map=process_map,
            process_extra=process_extra,
            siblings_by_po=siblings_by_po,
            ict_by_line=ict_by_line,
            process_by_line=process_by_line,
            aoi_by_line=aoi_by_line,
            lines_per_pm=lines_per_pm,
            prep_done_map=prep_done_map,
        )
    return out


def upsert_snap_row(
    db: Session,
    *,
    line_key: str,
    purchase_no: str,
    model_code: str,
    qty: dict[str, int],
) -> OrderProgressStationSnapshot:
    lk = (line_key or "").strip()
    row = (
        db.query(OrderProgressStationSnapshot)
        .filter(OrderProgressStationSnapshot.line_key == lk)
        .first()
    )
    if row is None:
        row = OrderProgressStationSnapshot(line_key=lk)
        db.add(row)
    row.purchase_no = (purchase_no or "")[:64]
    row.model_code = (model_code or "")[:128]
    for k in STATION_QTY_FIELDS:
        setattr(row, k, int(qty.get(k) or 0))
    row.updated_at = datetime.utcnow()
    return row


def refresh_station_snaps_for_orders(db: Session, orders: list[SrmOrder]) -> int:
    """现算并写回快照（不 commit）。返回更新行数。"""
    qty_map = compute_qty_by_line_keys(db, orders)
    n = 0
    for order in orders:
        lk = (order.line_key or "").strip()
        if not lk or lk not in qty_map:
            continue
        upsert_snap_row(
            db,
            line_key=lk,
            purchase_no=(order.purchase_no or "").strip(),
            model_code=(order.product_goods_no or "").strip(),
            qty=qty_map[lk],
        )
        n += 1
    return n


def refresh_station_snaps_for_purchase(
    db: Session,
    purchase_no: str,
    *,
    model_code: str = "",
    debounce: bool = False,
) -> int:
    pn = (purchase_no or "").strip()
    if not pn:
        return 0
    if debounce:
        key = f"{pn}|{(model_code or '').strip()}"
        now = time.monotonic()
        with _debounce_lock:
            last = _debounce_at.get(key, 0.0)
            if now - last < _DEBOUNCE_SEC:
                return 0
            _debounce_at[key] = now

    from engineering_service import normalize_code

    mk = normalize_code(model_code)
    q = db.query(SrmOrder).filter(SrmOrder.purchase_no == pn)
    if mk:
        # 精确料号优先；没有命中再整单刷（兼容机型码空）
        rows = q.filter(SrmOrder.product_goods_no == mk).all()
        if not rows:
            rows = q.all()
    else:
        rows = q.limit(40).all()
    return refresh_station_snaps_for_orders(db, rows)


def load_snaps_by_line_keys(
    db: Session, line_keys: Iterable[str]
) -> dict[str, OrderProgressStationSnapshot]:
    keys = [k for k in {(x or "").strip() for x in line_keys} if k]
    if not keys:
        return {}
    rows = (
        db.query(OrderProgressStationSnapshot)
        .filter(OrderProgressStationSnapshot.line_key.in_(keys))
        .all()
    )
    return {r.line_key: r for r in rows if (r.line_key or "").strip()}


def apply_snap_to_payload(payload: Any, snap: OrderProgressStationSnapshot | None) -> bool:
    if snap is None:
        return False
    for k in STATION_QTY_FIELDS:
        try:
            setattr(payload, k, int(getattr(snap, k, 0) or 0))
        except Exception:
            pass
    return True


def backfill_station_snapshots(
    db: Session,
    *,
    limit: int = 500,
    only_incomplete: bool = True,
) -> dict[str, int]:
    """历史未完成进度行回填工序快照。"""
    q = db.query(SrmOrder)
    if only_incomplete:
        q = q.filter(SrmOrder.is_completed.is_(False))
    q = q.filter(SrmOrder.workorder_no.isnot(None), SrmOrder.workorder_no != "")
    orders = q.order_by(SrmOrder.id.desc()).limit(max(1, int(limit or 500))).all()
    if not orders:
        return {"scanned": 0, "filled": 0}

    # 按采购单分批，避免一次 maps 过大
    by_pn: dict[str, list[SrmOrder]] = {}
    for o in orders:
        pn = (o.purchase_no or "").strip()
        if not pn:
            continue
        by_pn.setdefault(pn, []).append(o)

    filled = 0
    for pn, rows in by_pn.items():
        try:
            filled += refresh_station_snaps_for_orders(db, rows)
        except Exception:
            logger.exception("backfill station snap failed pn=%s", pn)
    return {"scanned": len(orders), "filled": filled, "purchase_groups": len(by_pn)}


def safe_touch_station_snap(
    db: Session,
    *,
    purchase_no: str = "",
    model_code: str = "",
    debounce: bool = False,
) -> None:
    """事件钩子：失败不影响扫码/推送主流程。"""
    try:
        refresh_station_snaps_for_purchase(
            db, purchase_no, model_code=model_code, debounce=debounce
        )
    except Exception:
        logger.exception(
            "safe_touch_station_snap failed pn=%s model=%s", purchase_no, model_code
        )
